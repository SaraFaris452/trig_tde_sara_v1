"""Tests must never use Sara's credentials or submit real survey requests."""
import pytest
import requests


@pytest.fixture(autouse=True)
def no_unmocked_http(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Unmocked HTTP request in offline test")
    monkeypatch.setattr(requests.sessions.Session, "request", forbidden)
