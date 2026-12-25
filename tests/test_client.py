"""The HTTP wrapper: auth, retries, errors and dry-run."""
import email.utils

import pytest

import provision_boards as pb

URL = f"{pb.V2}/boards/b1"


def test_call_sends_token_and_returns_json(api):
    api.get(URL, json={"id": "b1"})

    assert pb.Miro("s3cret").call("GET", URL) == {"id": "b1"}
    assert api.calls[0].request.headers["Authorization"] == "Bearer s3cret"


def test_call_returns_empty_dict_for_empty_body(api):
    api.patch(URL, status=204)
    assert pb.Miro("t").call("PATCH", URL, json={}) == {}


def test_rate_limit_waits_for_retry_after_then_succeeds(api, sleeps):
    api.post(URL, status=429, headers={"Retry-After": "7"})
    api.post(URL, json={"id": "b1"})

    assert pb.Miro("t").call("POST", URL) == {"id": "b1"}
    assert sleeps == [7]


def test_retry_wait_is_capped_at_a_minute(api, sleeps):
    api.get(URL, status=429, headers={"Retry-After": "3600"})
    api.get(URL, json={})

    pb.Miro("t").call("GET", URL)
    assert sleeps == [60]


def test_server_errors_back_off_then_give_up(api, sleeps):
    api.get(URL, status=503)

    with pytest.raises(RuntimeError, match="Retries exhausted"):
        pb.Miro("t").call("GET", URL)
    assert len(api.calls) == 5
    assert sleeps[:4] == [1, 2, 4, 8]


@pytest.mark.parametrize(
    ("retry_after", "expected"),
    [
        (None, 4),  # no header: exponential backoff, 2 ** attempt
        ("7", 7),
        ("nonsense", 4),
        (email.utils.formatdate(1_000_030, usegmt=True), 30),
        (email.utils.formatdate(999_000, usegmt=True), 0),  # already past
    ],
)
def test_retry_wait_accepts_seconds_dates_and_junk(monkeypatch, retry_after, expected):
    monkeypatch.setattr(pb.time, "time", lambda: 1_000_000)
    assert pb.retry_wait(retry_after, attempt=2) == expected


def test_post_is_not_repeated_after_a_server_error(api, sleeps):
    api.post(URL, status=502)

    with pytest.raises(RuntimeError, match="HTTP 502 POST .*may have gone through"):
        pb.Miro("t").call("POST", URL)
    assert len(api.calls) == 1
    assert sleeps == []


def test_client_error_is_raised_immediately_with_the_response_body(api, sleeps):
    api.get(URL, status=403, body="insufficient scope")

    with pytest.raises(RuntimeError, match="HTTP 403 GET .*insufficient scope"):
        pb.Miro("t").call("GET", URL)
    assert len(api.calls) == 1
    assert sleeps == []


@pytest.mark.parametrize("method", ["POST", "PATCH", "PUT", "DELETE"])
def test_dry_run_never_sends_writes(api, capsys, method):
    pb.Miro("t", dry_run=True).call(method, URL, json={"name": "Ada"})

    assert len(api.calls) == 0
    assert f"[dry-run] {method} {URL} {{'name': 'Ada'}}" in capsys.readouterr().out
