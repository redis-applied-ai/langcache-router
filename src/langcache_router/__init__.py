"""
LangCache Router

A Redis-based routing system that provides LangCache client connections
based on the active blue-green deployment instance.
"""

from .router import LangCacheConfig, LangCacheRouter

__version__ = "0.1.0"
__all__ = ["LangCacheRouter", "LangCacheConfig"]

