#!/usr/bin/env python3
"""
Query Loop Script

This script continuously queries the langcache service through the router
with controlled concurrency using semaphores. It demonstrates the blue/green 
deployment capability by showing which service is handling requests.
"""

import argparse
import asyncio
import logging
import os
import sys
import time
from typing import List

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

# Sample queries to rotate through
SAMPLE_QUERIES = [
    "What is semantic caching?",
    "How does LangCache work?",
    "What are the benefits of caching LLM responses?",
    "Explain blue-green deployment",
    "What is Redis used for?",
    "How does machine learning work?",
    "What is the capital of France?",
    "Explain quantum computing",
    "What is climate change?",
    "What is the meaning of life?",
]


def parse_arguments():
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Continuously query langcache with controlled concurrency"
    )
    parser.add_argument(
        "--max-concurrency",
        type=int,
        default=10,
        help="Maximum number of concurrent queries (default: 10)"
    )
    parser.add_argument(
        "--health-check-interval",
        type=int,
        default=50,
        help="Perform health check every N queries (default: 50)"
    )
    return parser.parse_args()


async def query_worker(worker_id: int, router: LangCacheRouter, progress_counter: dict, 
                      health_check_interval: int):
    """
    Worker that continuously executes queries.
    
    Args:
        worker_id: Unique worker identifier
        router: LangCacheRouter instance
        progress_counter: Shared progress counter
        health_check_interval: Health check interval
    """
    query_num = 0
    
    while True:
        # Perform health check periodically (only from worker 0 to avoid spam)
        if (worker_id == 0 and 
            progress_counter['completed'] % health_check_interval == 0 and 
            progress_counter['completed'] > 0):
            try:
                status = router.get_status()
                if status.get("healthy", False):
                    print(f"[HealthCheck] OK (cache_id={status.get('cache_id', 'Unknown')})")
                else:
                    print(f"[HealthCheck] UNHEALTHY: {status.get('error', 'Unknown error')}")
            except Exception as e:
                logger.warning(f"Health check failed: {e}")
        
        # Select query (rotate through samples)
        query = SAMPLE_QUERIES[query_num % len(SAMPLE_QUERIES)]
        query_num += 1
        
        try:
            # Get langcache client
            lc = router.get_client()
            
            # Execute query
            start_time = time.time()
            cache_result = await lc.search_async(prompt=query)
            search_time = time.time() - start_time
            
            # Update progress counters
            progress_counter['completed'] += 1
            progress_counter['success'] += 1
            
            # Log progress every 25 successful queries (only from worker 0)
            if (worker_id == 0 and progress_counter['success'] % 25 == 0):
                logger.info(f"  Completed {progress_counter['success']} queries successfully")
            
        except Exception as e:
            progress_counter['completed'] += 1
            progress_counter['failed'] += 1
            logger.error(f"Worker {worker_id} query failed: {e}")


async def main():
    """Main query loop function."""
    
    # Parse arguments
    args = parse_arguments()
    
    print("🚀 Starting LangCache Query Loop")
    print("=" * 50)
    print(f"Max concurrency: {args.max_concurrency}")
    print(f"Health check interval: every {args.health_check_interval} queries")
    print("Press Ctrl+C to stop")
    
    # Initialize router
    try:
        router = LangCacheRouter(redis_url=REDIS_URL)
        logger.info("Router initialized successfully")
    except Exception as e:
        logger.error(f"Failed to initialize router: {e}")
        return 1
    
    # Shared progress counter
    progress_counter = {
        'completed': 0,
        'success': 0,
        'failed': 0
    }
    
    start_time = time.time()
    
    try:
        # Create worker tasks
        workers = [
            asyncio.create_task(
                query_worker(i, router, progress_counter, args.health_check_interval)
            )
            for i in range(args.max_concurrency)
        ]
        
        # Wait for workers (they run indefinitely)
        await asyncio.gather(*workers)
        
    except KeyboardInterrupt:
        print("\n🛑 Query loop stopped by user")
        
        # Cancel all workers
        for worker in workers:
            worker.cancel()
        
        # Wait for cancellation to complete
        await asyncio.gather(*workers, return_exceptions=True)
    
    # Calculate and display final results
    end_time = time.time()
    total_duration = end_time - start_time
    
    print("\n" + "=" * 50)
    print("📊 QUERY LOOP COMPLETE")
    print("=" * 50)
    print(f"Total queries completed: {progress_counter['success']}/{progress_counter['completed']}")
    if progress_counter['completed'] > 0:
        print(f"Success rate: {(progress_counter['success']/progress_counter['completed'])*100:.1f}%")
    print(f"Total time: {total_duration:.2f} seconds")
    if total_duration > 0 and progress_counter['success'] > 0:
        print(f"Average rate: {progress_counter['success']/total_duration:.2f} queries/second")
    
    return 0




if __name__ == "__main__":
    try:
        exit_code = asyncio.run(main())
        sys.exit(exit_code)
    except KeyboardInterrupt:
        print("\n👋 Query loop cancelled by user!")
        sys.exit(1)
