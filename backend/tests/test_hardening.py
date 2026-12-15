"""Step 8: request size limits and security headers on the API.

Run from the backend folder:  python -m pytest -v tests/test_hardening.py
"""

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_api_answers_carry_security_headers(client):
    resp = client.get("/health")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in resp.headers["content-security-policy"]
    assert "worker" in resp.json()


def test_error_answers_carry_them_too(client):
    resp = client.get("/tickets")      # not logged in
    assert resp.status_code in (401, 403)
    assert resp.headers["x-content-type-options"] == "nosniff"


def test_a_huge_request_is_refused_before_it_is_read(client):
    resp = client.post("/auth/login", content=b"x" * (2 * 1024 * 1024), headers={"content-type": "application/json"})
    assert resp.status_code == 413


def test_a_huge_request_without_a_declared_size_is_cut_off(client):
    def stream():
        for _ in range(40):
            yield b"x" * 65536    # 2.5 MB in pieces, no Content-Length

    resp = client.post("/auth/login", content=stream(), headers={"content-type": "application/json"})
    assert resp.status_code == 413


def test_a_normal_request_still_works(client):
    resp = client.post("/auth/login", json={"email": "nobody@tekmotif.test", "password": "not-the-password-123"})
    assert resp.status_code in (401, 429)
