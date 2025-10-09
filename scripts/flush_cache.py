#!/usr/bin/env python3
"""
Flush Cache Script

This script flushes the langcache for the non-active (inactive) deployment.
It determines which deployment is currently active, then flushes the opposite (inactive) deployment.
This is useful for clearing the cache before loading new data in a blue/green deployment scenario.
"""

import asyncio
import logging
import os
import sys
from typing import Optional

from dotenv import load_dotenv
from langcache import LangCache

from langcache_router import LangCacheRouter

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

# Configuration
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379")

# Blue/Green deployment configurations
BLUE = {
    "cache_url": os.environ.get("LANGCACHE_URL_BLUE"),
    "cache_id": os.environ.get("LANGCACHE_CACHE_ID_BLUE"),
    "cache_api_key_env_var": "LANGCACHE_API_KEY_BLUE",
}
GREEN = {
    "cache_url": os.environ.get("LANGCACHE_URL_GREEN"),
    "cache_id": os.environ.get("LANGCACHE_CACHE_ID_GREEN"),
    "cache_api_key_env_var": "LANGCACHE_API_KEY_GREEN",
}


def create_langcache_client(config: dict) -> LangCache:
    """
    Create a LangCache client for the specified configuration.
    
    Args:
        config: Deployment configuration dictionary
        
    Returns:
        Configured LangCache client
        
    Raises:
        ValueError: If API key environment variable is not set
        Exception: If client creation fails
    """
    try:
        # Get the API key from environment variable
        api_key = os.getenv(config["cache_api_key_env_var"])
        if not api_key:
            raise ValueError(
                f"API key environment variable '{config['cache_api_key_env_var']}' is not set"
            )
        
        # Create LangCache client
        client = LangCache(
            server_url=config["cache_url"],
            cache_id=config["cache_id"],
            api_key=api_key
        )
        
        logger.info(f"Created LangCache client for: {config['cache_id']}")
        return client
        
    except Exception as e:
        logger.error(f"Failed to create LangCache client: {e}")
        raise


async def flush_cache(client: LangCache, cache_id: str) -> bool:
    """
    Flush all entries from the langcache.
    
    Args:
        client: LangCache client instance
        cache_id: Cache ID for logging purposes
        
    Returns:
        True if successful, False otherwise
    """
    try:
        logger.info(f"Flushing cache: {cache_id}")
        
        # Use delete_query_async with empty attributes to flush all entries
        await client.delete_query_async(attributes={"category": "all"})
        
        logger.info(f"Successfully flushed cache: {cache_id}")
        return True
        
    except Exception as e:
        logger.error(f"Failed to flush cache {cache_id}: {e}")
        return False


async def main():
    """Main function to flush the non-active langcache deployment."""
    
    print("🧹 Starting LangCache Flush Script")
    print("=" * 50)
    
    # Initialize router
    try:
        router = LangCacheRouter(redis_url=REDIS_URL)
        logger.info("Router initialized successfully")
    except Exception as e:
        logger.error(f"Failed to initialize router: {e}")
        return 1
    
    # Get non-active deployment configuration
    try:
        nonactive_config = router.get_nonactive_config(BLUE, GREEN)
        print(f"Target deployment to flush: {nonactive_config['cache_id']} (inactive deployment)")
        
        # Create LangCache client for non-active deployment
        nonactive_client = create_langcache_client(nonactive_config)
        
    except Exception as e:
        logger.error(f"Error setting up non-active deployment: {e}")
        return 1
    
    # Flush the non-active cache
    try:
        success = await flush_cache(nonactive_client, nonactive_config['cache_id'])
        
        print("\n" + "=" * 50)
        if success:
            print("✅ FLUSH COMPLETE")
            print("=" * 50)
            print(f"Successfully flushed cache: {nonactive_config['cache_id']}")
            print("The inactive deployment cache has been cleared and is ready for new data.")
            return 0
        else:
            print("❌ FLUSH FAILED")
            print("=" * 50)
            print(f"Failed to flush cache: {nonactive_config['cache_id']}")
            return 1
            
    except KeyboardInterrupt:
        logger.warning("Flush interrupted by user")
        print("\n👋 Flush cancelled by user!")
        return 1
    except Exception as e:
        logger.error(f"Error during cache flush: {e}")
        print(f"\n❌ Unexpected error during flush: {e}")
        return 1


if __name__ == "__main__":
    try:
        exit_code = asyncio.run(main())
        sys.exit(exit_code)
    except KeyboardInterrupt:
        print("\n👋 Flush cancelled by user!")
        sys.exit(1)
