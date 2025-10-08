"""
Shared pytest configuration and fixtures.
"""

import pytest


def pytest_configure(config):
    """Configure pytest with custom markers."""
    config.addinivalue_line(
        "markers",
        "integration: mark test as integration test requiring external services",
    )


def pytest_collection_modifyitems(config, items):
    """Automatically mark integration tests."""
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def redis_available():
    """Check if Redis is available for testing."""
    try:
        import redis

        client = redis.from_url("redis://localhost:6379/15")
        client.ping()
        return True
    except Exception:
        return False

