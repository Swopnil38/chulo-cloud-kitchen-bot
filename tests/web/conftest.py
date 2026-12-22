"""Fixtures for web tests: a TestClient over an app built from make_container."""
from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.container import Container
from app.main import create_app


@pytest.fixture
def container(make_container: Callable[..., Container]) -> Container:
    return make_container()


@pytest.fixture
def client(container: Container) -> Iterator[TestClient]:
    with TestClient(create_app(container)) as c:
        yield c


@pytest.fixture(autouse=True)
def _fresh_kitchen_lockout() -> Iterator[None]:
    """Wrong-password counts live in the process; each test starts with none."""
    from app.web import kitchen_routes
    kitchen_routes._FAILS.clear()
    yield
    kitchen_routes._FAILS.clear()
