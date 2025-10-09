#!/usr/bin/env python3
"""
Load Entries Script

This script loads a specified number of unique entries to langcache using the set_async() API.
It demonstrates blue/green deployment by loading the INACTIVE cache while the active one serves traffic.
The router determines which deployment is active, then we load the opposite (inactive) deployment.
"""

import argparse
import asyncio
import logging
import os
import sys
import time
from typing import List, Tuple, Optional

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

# Base prompt/response pairs to augment with numbers
BASE_ENTRIES = [
    {
        "prompt": "What is the meaning of life?",
        "response": "The meaning of life is a philosophical question that has been pondered for centuries. Many believe it involves finding purpose, happiness, and connection with others."
    },
    {
        "prompt": "How does machine learning work?",
        "response": "Machine learning works by training algorithms on data to recognize patterns and make predictions or decisions without being explicitly programmed for each specific task."
    },
    {
        "prompt": "What is the capital of France?",
        "response": "The capital of France is Paris, a major European city known for its art, fashion, gastronomy, and culture."
    },
    {
        "prompt": "Explain quantum computing",
        "response": "Quantum computing uses quantum mechanical phenomena like superposition and entanglement to perform calculations that would be extremely difficult for classical computers."
    },
    {
        "prompt": "What is climate change?",
        "response": "Climate change refers to long-term shifts in global temperatures and weather patterns, primarily caused by human activities like burning fossil fuels."
    }
]


def parse_arguments():
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Load unique entries to langcache using the router"
    )
    parser.add_argument(
        "count",
        type=int,
        help="Number of entries to load to langcache"
    )
    parser.add_argument(
        "--max-concurrency",
        type=int,
        default=24,
        help="Maximum number of concurrent set_async operations (default: 24)"
    )
    return parser.parse_args()


def generate_unique_entries(count: int) -> List[Tuple[str, str]]:
    """
    Generate unique prompt/response pairs by augmenting base entries with numbers.
    
    Args:
        count: Number of unique entries to generate
        
    Returns:
        List of (prompt, response) tuples
    """
    entries = []
    base_count = len(BASE_ENTRIES)
    
    for i in range(count):
        # Cycle through base entries
        base_entry = BASE_ENTRIES[i % base_count]
        
        # Augment with unique number to make it unique
        unique_prompt = f"{base_entry['prompt']} (Entry #{i+1})"
        unique_response = f"{base_entry['response']} [Entry #{i+1} - Generated at {int(time.time())}]"
        
        entries.append((unique_prompt, unique_response))
    
    return entries


def get_target_deployment_config(router: LangCacheRouter) -> dict:
    """
    Determine the target (inactive) deployment to load based on the currently active deployment.
    This enables blue/green deployment where we load the inactive cache while active serves traffic.
    
    Args:
        router: LangCacheRouter instance
        
    Returns:
        Dictionary with target (inactive) deployment configuration
        
    Raises:
        ValueError: If active deployment cannot be determined
    """
    try:
        # Use the router's built-in method to get non-active config
        target_config = router.get_nonactive_config(BLUE, GREEN)
        return target_config
            
    except Exception as e:
        logger.error(f"Error determining target deployment: {e}")
        raise


def create_target_langcache_client(target_config: dict) -> LangCache:
    """
    Create a direct LangCache client for the target deployment.
    
    Args:
        target_config: Target deployment configuration dictionary
        
    Returns:
        Configured LangCache client
        
    Raises:
        ValueError: If API key environment variable is not set
        Exception: If client creation fails
    """
    try:
        # Get the API key from environment variable
        api_key = os.getenv(target_config["cache_api_key_env_var"])
        if not api_key:
            raise ValueError(
                f"API key environment variable '{target_config['cache_api_key_env_var']}' is not set"
            )
        
        # Create direct LangCache client
        client = LangCache(
            server_url=target_config["cache_url"],
            cache_id=target_config["cache_id"],
            api_key=api_key
        )
        
        logger.info(f"Created direct LangCache client for target: {target_config['cache_id']}")
        return client
        
    except Exception as e:
        logger.error(f"Failed to create target LangCache client: {e}")
        raise


async def load_single_entry(target_client: LangCache, semaphore: asyncio.Semaphore, 
                          entry_num: int, prompt: str, response: str, 
                          progress_counter: dict) -> bool:
    """
    Load a single entry to the target langcache with semaphore-controlled concurrency.
    
    Args:
        target_client: Direct LangCache client for target deployment
        semaphore: Asyncio semaphore for concurrency control
        entry_num: Entry number for logging
        prompt: Prompt text
        response: Response text
        progress_counter: Shared counter dict for progress tracking
        
    Returns:
        True if successful, False otherwise
    """
    async with semaphore:
        try:
            await target_client.set_async(
                prompt=prompt, response=response, attributes={"category": "all"}
            )
            
            # Thread-safe counter increment
            progress_counter['completed'] += 1
            progress_counter['success'] += 1
            
            # Log progress every 10 successful entries
            if progress_counter['success'] % 10 == 0:
                logger.info(f"  Loaded {progress_counter['success']}/{progress_counter['total']} entries to target cache")
            
            return True
            
        except Exception as e:
            progress_counter['completed'] += 1
            progress_counter['failed'] += 1
            logger.error(f"Failed to load entry {entry_num}: {e}")
            return False


async def load_entries_concurrent(target_client: LangCache, entries: List[Tuple[str, str]], 
                                max_concurrency: int) -> int:
    """
    Load entries to target langcache with controlled concurrency using semaphores.
    
    Args:
        target_client: Direct LangCache client for target deployment
        entries: List of (prompt, response) tuples
        max_concurrency: Maximum number of concurrent operations
        
    Returns:
        Number of entries successfully loaded
    """
    logger.info(f"Loading {len(entries)} entries to target cache with max concurrency of {max_concurrency}...")
    
    # Create semaphore for concurrency control
    semaphore = asyncio.Semaphore(max_concurrency)
    
    # Shared progress counter
    progress_counter = {
        'total': len(entries),
        'completed': 0,
        'success': 0,
        'failed': 0
    }
    
    # Create tasks for all entries
    tasks = []
    for i, (prompt, response) in enumerate(entries):
        task = load_single_entry(
            target_client, semaphore, i + 1, prompt, response, progress_counter
        )
        tasks.append(task)
    
    # Wait for all tasks to complete
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    # Count successful results (True values, not exceptions)
    success_count = sum(1 for result in results if result is True)
    
    logger.info(f"Concurrent loading completed: {success_count}/{len(entries)} successful")
    return success_count


async def main():
    """Main function to load entries to langcache."""
    
    # Parse arguments
    args = parse_arguments()
    
    print("🚀 Starting LangCache Load Script")
    print("=" * 50)
    print(f"Target entries to load: {args.count}")
    print(f"Max concurrency: {args.max_concurrency}")
    
    # Initialize router
    try:
        router = LangCacheRouter(redis_url=REDIS_URL)
        logger.info("Router initialized successfully")
    except Exception as e:
        logger.error(f"Failed to initialize router: {e}")
        return 1
    
    # Determine target deployment (inactive cache to load)
    try:
        target_config = get_target_deployment_config(router)
        print(f"Target deployment: {target_config['cache_id']} (loading inactive cache)")
        
        # Create direct LangCache client for target deployment
        target_client = create_target_langcache_client(target_config)
        
    except Exception as e:
        logger.error(f"Error setting up target deployment: {e}")
        return 1
    
    # Generate unique entries
    logger.info(f"Generating {args.count} unique entries...")
    entries = generate_unique_entries(args.count)
    logger.info(f"Generated {len(entries)} unique prompt/response pairs")
    
    # Load entries to target deployment with controlled concurrency
    start_time = time.time()
    
    try:
        total_loaded = await load_entries_concurrent(target_client, entries, args.max_concurrency)
            
    except KeyboardInterrupt:
        logger.warning("Loading interrupted by user")
        total_loaded = 0
    except Exception as e:
        logger.error(f"Error during concurrent loading: {e}")
        total_loaded = 0
    
    # Calculate and display results
    end_time = time.time()
    duration = end_time - start_time
    
    print("\n" + "=" * 50)
    print("📊 LOADING COMPLETE")
    print("=" * 50)
    print(f"Total entries loaded: {total_loaded}/{args.count}")
    print(f"Success rate: {(total_loaded/args.count)*100:.1f}%")
    print(f"Time taken: {duration:.2f} seconds")
    print(f"Average rate: {total_loaded/duration:.2f} entries/second")
    print(f"Target cache: {target_config['cache_id']} (inactive deployment loaded while active serves traffic)")
    
    return 0 if total_loaded == args.count else 1


if __name__ == "__main__":
    try:
        exit_code = asyncio.run(main())
        sys.exit(exit_code)
    except KeyboardInterrupt:
        print("\n👋 Loading cancelled by user!")
        sys.exit(1)
