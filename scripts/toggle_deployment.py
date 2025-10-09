#!/usr/bin/env python3
"""
Simple Blue/Green Deployment Toggle for LangCache
"""

import os
import sys

from dotenv import load_dotenv

from langcache_router import LangCacheRouter

load_dotenv()

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379")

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


def main():
    router = LangCacheRouter(redis_url=REDIS_URL)
    status = router.get_status()
    current = status.get("cache_id")
    if current == BLUE["cache_id"]:
        target = GREEN
        name = "Green"
    else:
        target = BLUE
        name = "Blue"

    print(f"Toggling to LangCache {name} -- ({target['cache_id']})")
    ok = router.set_active_instance(**target)
    if ok:
        print("Switched successfully.")
    else:
        print("Failed to switch.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
