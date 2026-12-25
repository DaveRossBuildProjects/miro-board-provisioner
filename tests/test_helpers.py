"""Board references, CSV parsing and the resume log."""
import csv

import pytest

import provision_boards as pb


@pytest.mark.parametrize(
    "ref",
    [
        "uXjVABC=",
        "  uXjVABC=  ",
        "https://miro.com/app/board/uXjVABC=",
        "https://miro.com/app/board/uXjVABC=/",
        "https://miro.com/app/board/uXjVABC=/?share_link_id=123",
        "https://miro.com/app/board/uXjVABC=#frame",
        "https://miro.com/app/board/uXjVABC%3D/",
    ],
)
def test_board_id_from_accepts_ids_and_urls(ref):
    assert pb.board_id_from(ref) == "uXjVABC="


def test_enc_escapes_characters_that_would_break_the_path():
    assert pb.enc("uXjV/ABC=") == "uXjV%2FABC%3D"


def write_csv(path, text, encoding="utf-8"):
    path.write_text(text, encoding=encoding)
    return str(path)


def test_read_people_trims_names_and_normalises_emails(tmp_path):
    path = write_csv(tmp_path / "people.csv", "name,email\n Ada Example , Ada@Example.COM \n")
    assert pb.read_people(path, "name", "email") == [("Ada Example", "ada@example.com")]


def test_read_people_skips_rows_missing_a_name_or_email(tmp_path):
    path = write_csv(tmp_path / "people.csv", "name,email\nAda,\n,grace@example.com\nLinus,linus@example.com\n")
    assert pb.read_people(path, "name", "email") == [("Linus", "linus@example.com")]


def test_read_people_matches_custom_headers_case_insensitively(tmp_path):
    path = write_csv(tmp_path / "people.csv", "Ticket, Full Name ,E-Mail\n1,Ada,ada@example.com\n")
    assert pb.read_people(path, "full name", "e-mail") == [("Ada", "ada@example.com")]


def test_read_people_handles_excel_bom_and_accented_names(tmp_path):
    path = write_csv(tmp_path / "people.csv", "name,email\nZoë Exämple,zoe@example.com\n", encoding="utf-8-sig")
    assert pb.read_people(path, "name", "email") == [("Zoë Exämple", "zoe@example.com")]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("name,email\n", "CSV is empty"),
        ("name,phone\nAda,555-0100\n", "CSV needs columns 'name' and 'email'"),
    ],
)
def test_read_people_exits_on_unusable_csv(tmp_path, text, message):
    path = write_csv(tmp_path / "people.csv", text)
    with pytest.raises(SystemExit, match=message):
        pb.read_people(path, "name", "email")


def test_load_done_is_empty_before_the_first_run():
    assert pb.load_done() == set()


def test_log_round_trip_only_counts_successes_as_done(tmp_path):
    pb.log({"email": "ada@example.com", "name": "Ada", "status": "ok"})
    pb.log({"email": "grace@example.com", "name": "Grace", "status": "error", "error": "boom"})

    assert pb.load_done() == {"ada@example.com"}
    with open(tmp_path / pb.LOG_FILE, newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    assert reader.fieldnames == pb.LOG_FIELDS
    assert len(rows) == 2  # the header is written once, not once per row
    assert rows[1]["error"] == "boom"
    assert rows[1]["board_id"] == ""
