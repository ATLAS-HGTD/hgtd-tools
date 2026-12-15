"""Shared pytest setup.

Tests must never reach the real ProdDB: they run offline in CI, and a test
that writes to the production database by accident would be very bad. Every
HTTP request made through `requests` is therefore refused, and a test that
tried one fails, even if the code under test caught the error.
"""

import pytest
import requests


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    attempts = []

    def refuse(self, method, url, *args, **kwargs):
        attempts.append(f"{str(method).upper()} {url}")
        raise requests.exceptions.ConnectionError(f"network disabled in tests: {method} {url}")

    monkeypatch.setattr(requests.sessions.Session, "request", refuse)
    yield attempts
    if attempts:
        pytest.fail(
            "test tried to reach the network (patch the util/api call instead): "
            + ", ".join(attempts)
        )
