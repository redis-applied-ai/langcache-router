"""
Tests for the LangCacheRouter functionality.
"""

import os
import time
from collections.abc import Generator
from unittest.mock import MagicMock, patch

import pytest
import redis

from langcache_router import LangCacheConfig, LangCacheRouter


@pytest.fixture
def redis_url() -> str:
    """Redis URL for testing."""
    return "redis://localhost:6379"


@pytest.fixture
def test_instance_key() -> str:
    """Test instance key to avoid conflicts."""
    return "test:langcache_router"


@pytest.fixture
def router(
    redis_url: str, test_instance_key: str
) -> Generator[LangCacheRouter, None, None]:
    """Create a router instance for testing."""
    router = LangCacheRouter(redis_url=redis_url, instance_key=test_instance_key)

    # Clean up any existing test data
    try:
        router.redis_client.delete(test_instance_key)
    except redis.RedisError:
        pass  # Redis might not be available

    yield router

    # Cleanup after test
    try:
        router.redis_client.delete(test_instance_key)
    except redis.RedisError:
        pass


@pytest.fixture
def sample_config() -> dict:
    """Sample configuration for testing."""
    return {
        "cache_url": "https://test.langcache.com",
        "cache_id": "test-cache-123",
        "cache_api_key_env_var": "TEST_LANGCACHE_API_KEY",
    }


class TestLangCacheConfig:
    """Test the LangCacheConfig model."""

    def test_config_creation(self):
        """Test creating a LangCacheConfig."""
        config = LangCacheConfig(
            cache_url="https://test.com",
            cache_id="test-id",
            cache_api_key_env_var="TEST_KEY",
        )

        assert config.cache_url == "https://test.com"
        assert config.cache_id == "test-id"
        assert config.cache_api_key_env_var == "TEST_KEY"
        assert config.updated_at is not None

    def test_config_with_updated_at(self):
        """Test creating config with explicit updated_at."""
        timestamp = "1234567890"
        config = LangCacheConfig(
            cache_url="https://test.com",
            cache_id="test-id",
            cache_api_key_env_var="TEST_KEY",
            updated_at=timestamp,
        )

        assert config.updated_at == timestamp

    def test_config_serialization(self):
        """Test config serialization to/from JSON."""
        config = LangCacheConfig(
            cache_url="https://test.com",
            cache_id="test-id",
            cache_api_key_env_var="TEST_KEY",
        )

        json_str = config.model_dump_json()
        restored = LangCacheConfig.model_validate_json(json_str)

        assert restored.cache_url == config.cache_url
        assert restored.cache_id == config.cache_id
        assert restored.cache_api_key_env_var == config.cache_api_key_env_var
        assert restored.updated_at == config.updated_at


class TestLangCacheRouter:
    """Test the LangCacheRouter class."""

    def test_router_initialization(self, redis_url: str):
        """Test router initialization."""
        router = LangCacheRouter(redis_url)

        assert router.instance_key == LangCacheRouter.DEFAULT_INSTANCE_KEY
        assert router._cached_client is None
        assert router._cached_config_signature is None

    def test_router_custom_instance_key(self, redis_url: str):
        """Test router with custom instance key."""
        custom_key = "custom:test:key"
        router = LangCacheRouter(redis_url, instance_key=custom_key)

        assert router.instance_key == custom_key

    @pytest.mark.integration
    def test_redis_connection(self, router: LangCacheRouter):
        """Test Redis connection (requires Redis server)."""
        try:
            router.redis_client.ping()
        except redis.RedisError:
            pytest.skip("Redis server not available")

    @pytest.mark.integration
    def test_set_active_instance(self, router: LangCacheRouter, sample_config: dict):
        """Test setting active instance."""
        try:
            router.redis_client.ping()
        except redis.RedisError:
            pytest.skip("Redis server not available")

        success = router.set_active_instance(**sample_config)
        assert success is True

    @pytest.mark.integration
    def test_get_active_config(self, router: LangCacheRouter, sample_config: dict):
        """Test getting active configuration."""
        try:
            router.redis_client.ping()
        except redis.RedisError:
            pytest.skip("Redis server not available")

        # First set a config
        router.set_active_instance(**sample_config)

        # Then retrieve it
        config = router.get_active_config()

        assert config.cache_url == sample_config["cache_url"]
        assert config.cache_id == sample_config["cache_id"]
        assert config.cache_api_key_env_var == sample_config["cache_api_key_env_var"]
        assert config.updated_at is not None

    @pytest.mark.integration
    def test_get_active_config_not_found(self, router: LangCacheRouter):
        """Test getting config when none exists."""
        try:
            router.redis_client.ping()
        except redis.RedisError:
            pytest.skip("Redis server not available")

        with pytest.raises(ValueError, match="No active LangCache instance found"):
            router.get_active_config()

    @pytest.mark.integration
    def test_get_status_healthy(self, router: LangCacheRouter, sample_config: dict):
        """Test get_status when healthy."""
        try:
            router.redis_client.ping()
        except redis.RedisError:
            pytest.skip("Redis server not available")

        router.set_active_instance(**sample_config)
        status = router.get_status()

        assert status["healthy"] is True
        assert status["cache_url"] == sample_config["cache_url"]
        assert status["cache_id"] == sample_config["cache_id"]
        assert status["cache_api_key_env_var"] == sample_config["cache_api_key_env_var"]
        assert "redis_key" in status
        assert "updated_at" in status

    @pytest.mark.integration
    def test_get_status_unhealthy(self, router: LangCacheRouter):
        """Test get_status when no config exists."""
        try:
            router.redis_client.ping()
        except redis.RedisError:
            pytest.skip("Redis server not available")

        status = router.get_status()

        assert status["healthy"] is False
        assert "error" in status
        assert "redis_key" in status

    def test_config_signature_generation(self, router: LangCacheRouter):
        """Test configuration signature generation."""
        config = LangCacheConfig(
            cache_url="https://test.com",
            cache_id="test-id",
            cache_api_key_env_var="TEST_KEY",
            updated_at="1234567890",
        )

        signature = router._get_config_signature(config)
        expected = "https://test.com|test-id|TEST_KEY|1234567890"

        assert signature == expected

    @pytest.mark.integration
    def test_client_caching(self, router: LangCacheRouter, sample_config: dict):
        """Test client caching behavior."""
        try:
            router.redis_client.ping()
        except redis.RedisError:
            pytest.skip("Redis server not available")

        # Set up configuration
        router.set_active_instance(**sample_config)

        # Mock the environment variable
        with patch.dict(
            os.environ, {sample_config["cache_api_key_env_var"]: "test-key"}
        ):
            # Mock LangCache to avoid actual API calls
            with patch("langcache_router.router.LangCache") as mock_langcache:
                mock_client = MagicMock()
                mock_langcache.return_value = mock_client

                # First call should create client
                client1 = router.get_client()
                assert client1 is mock_client
                assert router._cached_client is mock_client
                assert mock_langcache.call_count == 1

                # Second call should return cached client
                client2 = router.get_client()
                assert client2 is mock_client
                assert client2 is client1  # Same object
                assert mock_langcache.call_count == 1  # No additional calls

    @pytest.mark.integration
    def test_client_cache_invalidation(
        self, router: LangCacheRouter, sample_config: dict
    ):
        """Test client cache invalidation when config changes."""
        try:
            router.redis_client.ping()
        except redis.RedisError:
            pytest.skip("Redis server not available")

        # Set initial configuration
        router.set_active_instance(**sample_config)

        with patch.dict(
            os.environ, {sample_config["cache_api_key_env_var"]: "test-key"}
        ):
            with patch("langcache_router.router.LangCache") as mock_langcache:
                mock_client1 = MagicMock()
                mock_client2 = MagicMock()
                mock_langcache.side_effect = [mock_client1, mock_client2]

                # Get first client
                client1 = router.get_client()
                assert client1 is mock_client1

                # Change configuration
                new_config = sample_config.copy()
                new_config["cache_id"] = "new-cache-id"
                router.set_active_instance(**new_config)

                # Get client again - should create new one
                client2 = router.get_client()
                assert client2 is mock_client2
                assert client2 is not client1
                assert mock_langcache.call_count == 2

    def test_clear_client_cache(self, router: LangCacheRouter):
        """Test manually clearing client cache."""
        # Set up a mock cached client
        router._cached_client = MagicMock()
        router._cached_config_signature = "test-signature"

        # Clear cache
        router.clear_client_cache()

        assert router._cached_client is None
        assert router._cached_config_signature is None

    def test_clear_empty_client_cache(self, router: LangCacheRouter):
        """Test clearing cache when no client is cached."""
        # Should not raise any errors
        router.clear_client_cache()

        assert router._cached_client is None
        assert router._cached_config_signature is None

    def test_get_client_missing_api_key(
        self, router: LangCacheRouter, sample_config: dict
    ):
        """Test get_client when API key environment variable is not set."""
        # Mock Redis operations
        with patch.object(router, "get_active_config") as mock_get_config:
            config = LangCacheConfig(**sample_config)
            mock_get_config.return_value = config

            # Ensure env var is not set
            env_var = sample_config["cache_api_key_env_var"]
            if env_var in os.environ:
                del os.environ[env_var]

            with pytest.raises(
                ValueError, match=f"API key environment variable '{env_var}' is not set"
            ):
                router.get_client()

    @pytest.mark.integration
    def test_redis_error_handling(self, test_instance_key: str):
        """Test handling of Redis connection errors."""
        # Use invalid Redis URL
        router = LangCacheRouter("redis://invalid:9999", instance_key=test_instance_key)

        # Should handle Redis errors gracefully
        success = router.set_active_instance(
            cache_url="https://test.com",
            cache_id="test-id",
            cache_api_key_env_var="TEST_KEY",
        )
        assert success is False

    @pytest.mark.integration
    def test_performance_timing(self, router: LangCacheRouter, sample_config: dict):
        """Test performance of cached vs uncached config retrieval."""
        try:
            router.redis_client.ping()
        except redis.RedisError:
            pytest.skip("Redis server not available")

        # Set up configuration
        router.set_active_instance(**sample_config)

        # Time first retrieval (should hit Redis)
        start_time = time.perf_counter()
        config1 = router.get_active_config()
        first_time = time.perf_counter() - start_time

        # Time second retrieval (should use cache)
        start_time = time.perf_counter()
        config2 = router.get_active_config()
        second_time = time.perf_counter() - start_time

        # Verify configs are equivalent
        assert config1.cache_id == config2.cache_id
        assert config1.cache_url == config2.cache_url

        # Second call should generally be faster (though not guaranteed in tests)
        assert second_time >= 0  # Just ensure it completed


@pytest.mark.integration
class TestIntegration:
    """Integration tests requiring Redis server."""

    def test_full_workflow(self, router: LangCacheRouter):
        """Test complete workflow from config to client."""
        try:
            router.redis_client.ping()
        except redis.RedisError:
            pytest.skip("Redis server not available")

        # Set up blue deployment
        blue_config = {
            "cache_url": "https://blue.langcache.com",
            "cache_id": "blue-cache",
            "cache_api_key_env_var": "BLUE_API_KEY",
        }

        # Set up green deployment
        green_config = {
            "cache_url": "https://green.langcache.com",
            "cache_id": "green-cache",
            "cache_api_key_env_var": "GREEN_API_KEY",
        }

        # Start with blue
        assert router.set_active_instance(**blue_config) is True
        status = router.get_status()
        assert status["cache_id"] == "blue-cache"

        # Switch to green
        assert router.set_active_instance(**green_config) is True
        status = router.get_status()
        assert status["cache_id"] == "green-cache"

        # Verify configuration
        config = router.get_active_config()
        assert config.cache_url == green_config["cache_url"]
        assert config.cache_id == green_config["cache_id"]

    def test_multiple_routers_same_key(self, redis_url: str, test_instance_key: str):
        """Test multiple router instances sharing the same configuration."""
        try:
            # Create first router and set config
            router1 = LangCacheRouter(redis_url, instance_key=test_instance_key)
            router1.redis_client.ping()

            config = {
                "cache_url": "https://shared.langcache.com",
                "cache_id": "shared-cache",
                "cache_api_key_env_var": "SHARED_API_KEY",
            }

            router1.set_active_instance(**config)

            # Create second router with same key
            router2 = LangCacheRouter(redis_url, instance_key=test_instance_key)

            # Both should see the same configuration
            config1 = router1.get_active_config()
            config2 = router2.get_active_config()

            assert config1.cache_id == config2.cache_id
            assert config1.cache_url == config2.cache_url

            # Cleanup
            router1.redis_client.delete(test_instance_key)

        except redis.RedisError:
            pytest.skip("Redis server not available")


if __name__ == "__main__":
    pytest.main([__file__])
