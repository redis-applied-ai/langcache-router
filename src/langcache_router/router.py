"""
LangCache Router

A Redis-based routing system that provides LangCache client connections
based on the active blue-green deployment instance.
"""

import logging
import os
import time
from typing import Dict, Optional

import redis
from langcache import LangCache
from pydantic import BaseModel
from redis.cache import CacheConfig

logger = logging.getLogger(__name__)


class LangCacheConfig(BaseModel):
    """LangCache Client Config"""

    cache_url: str
    cache_id: str
    cache_api_key_env_var: str
    updated_at: str = None

    def __init__(self, **data):
        if "updated_at" not in data or data["updated_at"] is None:
            data["updated_at"] = str(int(time.time()))
        super().__init__(**data)


class LangCacheRouter:
    """
    Redis-based blue-green deployment router for LangCache services.

    This class manages routing between blue and green LangCache instances and
    provides LangCache client objects configured for the currently active service.
    """

    DEFAULT_INSTANCE_KEY = "langcache:active_instance"

    def __init__(self, redis_url: str, instance_key: Optional[str] = None):
        """
        Initialize the LangCache router.

        Args:
            redis_url: Redis connection URL (e.g., "redis://localhost:6379")
            instance_key: Redis key for storing active instance config (optional)
        """
        # Create Redis client with client-side caching
        self.redis_client = redis.from_url(
            redis_url,
            protocol=3,  # Required for client-side caching
            cache_config=CacheConfig(),
            decode_responses=True,
        )
        self.instance_key = instance_key or self.DEFAULT_INSTANCE_KEY

        # Single LangCache client cache with config tracking
        self._cached_client: Optional[LangCache] = None
        self._cached_config_signature: Optional[str] = None

    def set_active_instance(
        self, cache_url: str, cache_id: str, cache_api_key_env_var: str
    ) -> bool:
        """
        Set the active LangCache instance in Redis.

        Args:
            cache_url: LangCache server URL
            cache_id: LangCache cache ID
            cache_api_key_env_var: Environment variable name containing the LangCache API key

        Returns:
            True if successfully updated, False otherwise
        """
        try:
            config = LangCacheConfig(
                cache_url=cache_url,
                cache_id=cache_id,
                cache_api_key_env_var=cache_api_key_env_var,
            )

            # Store the active instance config in Redis and force invalidate the cache
            self.redis_client.set(self.instance_key, config.model_dump_json())
            cache = self.redis_client.get_cache()
            cache.delete_by_redis_keys([self.instance_key])

            logger.info(f"Set active LangCache instance to {cache_id}")
            logger.info(f"Cache URL: {cache_url}")
            logger.info(f"API key from env var: {cache_api_key_env_var}")
            return True

        except Exception as e:
            logger.error(f"Failed to set active instance: {e}")
            return False

    def get_active_config(self) -> LangCacheConfig:
        """
        Get the current active instance configuration.

        Returns:
            LangCacheConfig object containing active instance configuration

        Raises:
            ValueError: If no configuration found or configuration is invalid
            redis.RedisError: If Redis connection fails
        """
        try:
            config_json = self.redis_client.get(self.instance_key)

            if not config_json:
                raise ValueError(
                    f"No active LangCache instance found at key: {self.instance_key}"
                )

            # Parse the JSON back into a LangCacheConfig object
            config = LangCacheConfig.model_validate_json(config_json)

            logger.debug(f"Retrieved config for cache: {config.cache_id}")
            return config

        except Exception as e:
            logger.error(f"Failed to get active instance config: {e}")
            raise

    def _get_config_signature(self, config: LangCacheConfig) -> str:
        """
        Generate a unique signature for a configuration to detect changes.

        Args:
            config: LangCacheConfig object

        Returns:
            Unique string signature for the configuration
        """
        return f"{config.cache_url}|{config.cache_id}|{config.cache_api_key_env_var}|{config.updated_at}"

    def get_client(self) -> LangCache:
        """
        Get a LangCache client configured for the currently active instance.

        This method implements single-client caching with automatic invalidation
        when the active instance configuration changes.

        Returns:
            Configured LangCache client object

        Raises:
            ValueError: If no active configuration found or API key env var not set
            Exception: If LangCache client creation fails
        """
        config = self.get_active_config()
        current_signature = self._get_config_signature(config)

        # Check if we have a cached client and if the config has changed
        if (
            self._cached_client is not None
            and self._cached_config_signature == current_signature
        ):
            logger.debug(f"Returning cached LangCache client for {config.cache_id}")
            return self._cached_client

        try:
            # Get the API key from the environment variable
            api_key = os.getenv(config.cache_api_key_env_var)
            if not api_key:
                raise ValueError(
                    f"API key environment variable '{config.cache_api_key_env_var}' is not set"
                )

            # Invalidate old client if config changed
            if self._cached_client is not None:
                logger.info("Configuration changed, invalidating cached client")
                self._cached_client = None

            # Create new client
            self._cached_client = LangCache(
                server_url=config.cache_url, cache_id=config.cache_id, api_key=api_key
            )
            self._cached_config_signature = current_signature

            logger.info(f"Created new LangCache client for cache {config.cache_id}")
            return self._cached_client

        except Exception as e:
            logger.error(f"Failed to create LangCache client: {e}")
            # Clear cache on failure
            self._cached_client = None
            self._cached_config_signature = None
            raise

    def clear_client_cache(self) -> None:
        """
        Manually clear the cached LangCache client.

        This forces the next call to get_client() to create a new client instance.
        Useful for testing or when you want to ensure a fresh connection.
        """
        if self._cached_client is not None:
            logger.info("Manually clearing cached LangCache client")
            self._cached_client = None
            self._cached_config_signature = None
        else:
            logger.debug("No cached client to clear")

    def get_nonactive_config(self, blue_config: Dict[str, str], green_config: Dict[str, str]) -> Dict[str, str]:
        """
        Get the configuration for the non-active (inactive) deployment.
        
        This method determines which deployment is currently active and returns
        the configuration for the opposite (inactive) deployment.
        
        Args:
            blue_config: Blue deployment configuration dictionary with keys:
                        cache_url, cache_id, cache_api_key_env_var
            green_config: Green deployment configuration dictionary with keys:
                         cache_url, cache_id, cache_api_key_env_var
        
        Returns:
            Dictionary containing the inactive deployment configuration
            
        Raises:
            ValueError: If no active configuration found or configurations are invalid
            Exception: If unable to determine active deployment
        """
        try:
            active_config = self.get_active_config()
            active_cache_id = active_config.cache_id
            
            # Determine which deployment is inactive (opposite of active)
            if active_cache_id == blue_config["cache_id"]:
                logger.info(f"Active deployment: BLUE ({active_cache_id}) -> Returning GREEN config")
                return green_config
            elif active_cache_id == green_config["cache_id"]:
                logger.info(f"Active deployment: GREEN ({active_cache_id}) -> Returning BLUE config")
                return blue_config
            else:
                # If we can't match active deployment, default to green as inactive
                logger.warning(f"Cannot determine active deployment (cache_id: {active_cache_id}), defaulting to GREEN as inactive")
                return green_config
                
        except Exception as e:
            logger.error(f"Failed to get nonactive config: {e}")
            raise

    def get_status(self) -> Dict[str, any]:
        """
        Get current router status and active instance information.

        Returns:
            Dictionary with router status
        """
        try:
            config = self.get_active_config()

            return {
                "healthy": True,
                "cache_url": config.cache_url,
                "cache_id": config.cache_id,
                "cache_api_key_env_var": config.cache_api_key_env_var,
                "redis_key": self.instance_key,
                "updated_at": config.updated_at,
                "client_cached": self._cached_client is not None,
                "cached_config_signature": self._cached_config_signature,
            }
        except Exception as e:
            return {"healthy": False, "error": str(e), "redis_key": self.instance_key}
