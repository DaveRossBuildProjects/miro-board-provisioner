"""End-to-end runs of main() against a mocked Miro API."""
import csv
import json
from pathlib import Path

import pytest

import provision_boards as pb

SAMPLE_CSV = Path(__file__).parent.parent / "sample_attendees.csv"
TEMPLATE_URL = "https://miro.com/app/board/tmpl=/"
TEMPLATE = f"{pb.V2}/boards/tmpl%3D"
COPY = f"{pb.V1}/boards/tmpl%3D/copy"
IDENTITY = f"{pb.V1}/oauth-token"
SPACES = f"{pb.V2}/orgs/org1/teams/team1/projects"
BOARD = f"{pb.V2}/boards/new%3D"
MEMBERS = f"{BOARD}/members"


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Run the command line against a CSV of the given people; return its exit code."""

    def _run(*args, people=(("Ada", "ada@example.com"),), token="t"):
        path = tmp_path / "people.csv"
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([("name", "email"), *people])
        if token:
            monkeypatch.setenv("MIRO_TOKEN", token)
        monkeypatch.setattr("sys.argv", ["provision_boards.py", "--template", TEMPLATE_URL, "--csv", str(path), *args])
        with pytest.raises(SystemExit) as exit_info:
            pb.main()
        return exit_info.value.code

    return _run


@pytest.fixture
def miro(api):
    """A Miro API where every step succeeds."""
    api.get(TEMPLATE, json={"name": "Workshop", "team": {"id": "team1"}})
    api.get(IDENTITY, json={"organization": {"id": "org1"}})
    api.post(SPACES, json={"id": "space1"})
    api.post(COPY, json={"id": "new="})
    api.patch(BOARD, json={"id": "new="})
    api.post(MEMBERS, json={"successful": ["m1"]})
    return api


def writes(api):
    """Every non-GET request as (method, url, JSON body)."""
    return [
        (c.request.method, c.request.url, json.loads(c.request.body) if c.request.body else None)
        for c in api.calls
        if c.request.method != "GET"
    ]


def spaces_created(api):
    return [body["name"] for _, url, body in writes(api) if url == SPACES]


def read_log():
    with open(pb.LOG_FILE, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_provisions_one_person_in_the_documented_order(run, miro):
    assert run("--also-share", "host@example.com") == 0

    assert writes(miro) == [
        ("POST", SPACES, {"name": "Ada"}),
        ("POST", COPY, None),
        ("PATCH", BOARD, {"name": "Ada"}),
        ("PATCH", BOARD, {"teamId": "team1", "projectId": "space1"}),
        ("POST", MEMBERS, {"emails": ["ada@example.com", "host@example.com"], "role": "editor"}),
    ]
    assert read_log() == [
        {
            "email": "ada@example.com",
            "name": "Ada",
            "space_id": "space1",
            "board_id": "new=",
            "board_url": "https://miro.com/app/board/new=",
            "status": "ok",
            "error": "",
        }
    ]


def test_names_are_truncated_to_miros_60_character_limit(run, miro):
    assert run(people=[("x" * 80, "ada@example.com")]) == 0

    names = [body["name"] for _, _, body in writes(miro) if body and "name" in body]
    assert names == ["x" * 60, "x" * 60]  # space and board


def test_role_is_passed_on_and_attendee_is_not_shared_with_twice(run, miro):
    assert run("--role", "viewer", "--also-share", "ADA@example.com") == 0
    assert writes(miro)[-1] == ("POST", MEMBERS, {"emails": ["ada@example.com"], "role": "viewer"})


def test_explicit_org_and_team_override_detection(run, miro):
    miro.post(f"{pb.V2}/orgs/org2/teams/team2/projects", json={"id": "space2"})

    assert run("--org-id", "org2", "--team-id", "team2") == 0

    assert not [c for c in miro.calls if c.request.url == IDENTITY]
    assert writes(miro)[3][2] == {"teamId": "team2", "projectId": "space2"}


def test_exits_before_writing_when_org_cannot_be_detected(run, api):
    api.get(TEMPLATE, json={"name": "Workshop", "team": {"id": "team1"}})
    api.get(IDENTITY, json={"organization": None})

    assert "pass --org-id" in run()
    assert writes(api) == []


def test_exits_before_any_request_without_a_token(run, api):
    assert "Set MIRO_TOKEN" in run(token=None)
    assert len(api.calls) == 0


def test_one_failure_is_logged_and_does_not_stop_the_run(run, miro):
    miro.replace("POST", SPACES, status=400, body="bad name")
    miro.post(SPACES, json={"id": "space2"})

    assert run(people=[("Ada", "ada@example.com"), ("Grace", "grace@example.com")]) == 1

    ada, grace = read_log()
    assert (ada["status"], ada["space_id"]) == ("error", "")
    assert "HTTP 400" in ada["error"]
    assert (grace["status"], grace["space_id"]) == ("ok", "space2")


def test_share_failure_is_an_error_that_keeps_the_ids_for_cleanup(run, miro):
    miro.replace("POST", MEMBERS, json={"failed": [{"email": "ada@example.com"}]})

    assert run() == 1

    (row,) = read_log()
    assert row["status"] == "error"
    assert "share failed" in row["error"]
    assert (row["space_id"], row["board_id"]) == ("space1", "new=")


def test_rerun_skips_successes_and_retries_errors(run, miro):
    pb.log({"email": "ada@example.com", "status": "ok"})
    pb.log({"email": "grace@example.com", "status": "error"})

    assert run(people=[("Ada", "ADA@example.com"), ("Grace", "grace@example.com")]) == 0
    assert spaces_created(miro) == ["Grace"]


def test_limit_processes_only_the_first_n_people(run, miro):
    people = [("Ada", "ada@example.com"), ("Grace", "grace@example.com"), ("Linus", "linus@example.com")]
    assert run("--limit", "2", people=people) == 0
    assert spaces_created(miro) == ["Ada", "Grace"]


@pytest.mark.parametrize("limit", ["0", "-1"])
def test_limit_below_one_is_rejected(run, api, limit):
    assert run("--limit", limit) == 2
    assert len(api.calls) == 0


def test_interrupting_a_person_logs_what_was_already_created(run, miro, monkeypatch):
    real_call = pb.Miro.call

    def interrupt_rename(self, method, url, **kw):
        if method == "PATCH":
            raise KeyboardInterrupt
        return real_call(self, method, url, **kw)

    monkeypatch.setattr(pb.Miro, "call", interrupt_rename)
    with pytest.raises(KeyboardInterrupt):
        run()

    (row,) = read_log()
    assert (row["space_id"], row["board_id"], row["status"]) == ("space1", "new=", "error")
    assert row["error"] == "interrupted"


def test_pause_prompts_between_people_but_not_after_the_last(run, miro, monkeypatch):
    prompts = []
    monkeypatch.setattr("builtins.input", prompts.append)

    assert run("--pause", people=[("Ada", "ada@example.com"), ("Grace", "grace@example.com")]) == 0
    assert len(prompts) == 1


def test_dry_run_of_the_sample_csv_needs_no_token_and_sends_nothing(run, api, capsys):
    assert run("--dry-run", "--csv", str(SAMPLE_CSV), token=None) == 0

    assert len(api.calls) == 0
    assert not Path(pb.LOG_FILE).exists()
    out = capsys.readouterr().out
    assert "3 to process" in out
    assert out.count("[dry-run]") == 15  # 3 people x 5 writes
