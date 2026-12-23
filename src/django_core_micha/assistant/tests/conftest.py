"""Expose the remote MCP fixtures to every assistant test module and start each test with an empty cache."""

import pytest
from django.core.cache import cache

from .mcp_test_support import mcp_setup, signed_in_client  # noqa: F401


@pytest.fixture(autouse=True)
def _empty_cache():
    """Kept detector results would answer for the next test's detector."""
    cache.clear()
