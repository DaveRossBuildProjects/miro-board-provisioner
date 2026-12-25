"""The HTTP wrapper: auth, retries, errors and dry-run."""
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
