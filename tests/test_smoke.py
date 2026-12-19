"""Smoke test: the app starts and /healthz answers."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_app_starts_and_health_ok(make_container) -> None:
    container = make_container()
    with TestClient(create_app(container)) as client:
        r = client.get("/healthz")
        assert r.status_code == 200
        assert r.json() == {"status": "ok"}
        assert client.app.state.container is container


def test_tunnel_guard_hides_private_paths(make_container) -> None:
    with TestClient(create_app(make_container())) as client:
        assert client.get("/kitchen", headers={"CF-Connecting-IP": "1.2.3.4"}).status_code == 404
        assert client.get("/healthz", headers={"CF-Connecting-IP": "1.2.3.4"}).status_code == 200


def test_generated_kitchen_password_when_unset(make_container) -> None:
    container = make_container(kitchen_password="")
    with TestClient(create_app(container)):
        assert len(container.settings.kitchen_password) >= 12


def test_prod_requires_kitchen_password() -> None:
    problems = Settings(_env_file=None, app_env="prod", app_secret_key="x",
                        meta_verify_token="y", kitchen_password="").validate_for_prod()
    assert "KITCHEN_PASSWORD is required" in problems
