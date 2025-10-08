#!/usr/bin/env python3
"""
Demo Query Loop Script

This script continuously queries the langcache service through the router
and logs the query, response, and active cache ID. It demonstrates the
blue/green deployment capability by showing which service is handling requests.
"""

import asyncio
import logging
import os
import sys
import time

from dotenv import load_dotenv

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
QUERY_INTERVAL = 0  # seconds between queries

# Sample queries to rotate through
SAMPLE_QUERIES = [
    "What is semantic caching?",
    "How does LangCache work?",
    "What are the benefits of caching LLM responses?",
    "Explain blue-green deployment",
    "What is Redis used for?",
]


async def main():
    """Main demo loop that continuously queries langcache."""

    print("🚀 Starting LangCache Router Demo")
    print("=" * 50)

    # Initialize router
    try:
        router = LangCacheRouter(redis_url=REDIS_URL)
        logger.info("Router initialized successfully")
    except Exception as e:
        logger.error(f"Failed to initialize router: {e}")
        return

    query_count = 0

    while True:
        try:
            # Only do a health check every 10 requests
            if query_count % 10 == 0:
                status = router.get_status()
                if status.get("healthy", False):
                    print(
                        f"[HealthCheck] OK (cache_id={status.get('cache_id', 'Unknown')})"
                    )
                else:
                    print(
                        f"[HealthCheck] UNHEALTHY: {status.get('error', 'Unknown error')}"
                    )

            # Get langcache client
            lc = router.get_client()

            # Select query (rotate through samples)
            query = SAMPLE_QUERIES[query_count % len(SAMPLE_QUERIES)]
            query_count += 1

            # Try to search for cached response first
            start_time = time.time()
            cache_result = await lc.search_async(prompt=query)
            search_time = time.time() - start_time

        except KeyboardInterrupt:
            print("\n\n🛑 Demo stopped by user")
            break
        except Exception as e:
            logger.error(f"Error during query: {e}")

        # Wait before next query
        await asyncio.sleep(QUERY_INTERVAL)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n👋 Goodbye!")
