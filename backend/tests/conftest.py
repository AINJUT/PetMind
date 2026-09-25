import os

import pytest

os.environ.setdefault("PETMIND_DATABASE_URL", "sqlite:///./petmind-test.db")
os.environ.setdefault("PETMIND_INTERNAL_API_TOKEN", "test-internal-token")
os.environ.setdefault("PETMIND_LOCAL_STORAGE_ROOT", "./petmind-test-media")
os.environ.setdefault("PETMIND_AUTH_RATE_LIMIT_PER_MINUTE", "1000")
os.environ.setdefault("PETMIND_ANALYSIS_RATE_LIMIT_PER_MINUTE", "1000")
os.environ.setdefault("PETMIND_ENVIRONMENT", "test")


@pytest.fixture(autouse=True)
def reset_in_memory_rate_limiter():
    from petmind.rate_limit import limiter
    limiter._events.clear()
    yield
    limiter._events.clear()
