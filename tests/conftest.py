"""Shared fixtures. No test here talks to the real Miro API or needs a token."""
import pytest
import responses

import provision_boards as pb


@pytest.fixture(autouse=True)
def isolated_run(tmp_path, monkeypatch):
    """Run in an empty directory (the log path is relative) with no real token."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MIRO_TOKEN", raising=False)


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    """Record retry waits instead of sleeping through them."""
    recorded = []
    monkeypatch.setattr(pb.time, "sleep", recorded.append)
    return recorded


@pytest.fixture(autouse=True)
def api():
    """Intercept all HTTP. A request with no registered response raises ConnectionError."""
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        yield mock
