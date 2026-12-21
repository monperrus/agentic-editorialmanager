"""CLI behaviour that needs no network."""

from __future__ import annotations

import pytest

from agentic_editorialmanager import _cli
from agentic_editorialmanager._parse import Invitation


class FakeSession:
    declined: list = []

    def __init__(self, journal, *a):
        self.journal = journal

    def invitations(self):
        return []

    def invitation(self, ms):
        return Invitation(ms_number=ms, title="T")

    def decline(self, ms, reason):
        FakeSession.declined.append((ms, reason))
        return f"Decline of {ms} forwarded to the journal."


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeSession.declined = []
    monkeypatch.setattr(_cli, "EditorialManagerSession", FakeSession)


def test_decline_needs_yes(capsys):
    with pytest.raises(SystemExit) as e:
        _cli.main(["decline", "X-1", "-j", "demo"])
    assert e.value.code == 2 and FakeSession.declined == []
    assert "--yes" in capsys.readouterr().err


def test_decline_with_yes(capsys):
    assert _cli.main(["decline", "X-1", "-j", "demo", "--yes", "--reason", "busy"]) == 0
    assert FakeSession.declined == [("X-1", "busy")]


def test_no_invitations_is_silent(capsys):
    assert _cli.main(["invitations", "-j", "demo"]) == 0
    assert capsys.readouterr().out == ""


def test_journal_required(monkeypatch):
    monkeypatch.delenv("EM_JOURNAL", raising=False)
    with pytest.raises(SystemExit, match="--journal"):
        _cli.main(["invitations"])


def test_save_draft_without_yes_lists_actions(tmp_path, capsys):
    (tmp_path / "p.pdf").write_bytes(b"%PDF")
    (tmp_path / "k.toml").write_text('article_type = "Research Papers"\ntitle = "T"\nabstract = "A"\nno_funding = true\n'
                                     '[[files]]\npath = "p.pdf"\ntype = "Manuscript"\n')
    with pytest.raises(SystemExit) as e:
        _cli.main(["save-draft", str(tmp_path / "k.toml"), "-j", "demo"])
    assert e.value.code == 2
    err = capsys.readouterr().err
    assert "would save a draft on demo" in err and "attach p.pdf as 'Manuscript'" in err and "--yes" in err


def test_save_draft_bad_kit(tmp_path, capsys):
    (tmp_path / "k.toml").write_text('article_type = "Research Papers"\n')
    assert _cli.main(["save-draft", str(tmp_path / "k.toml"), "-j", "demo"]) == 2
    assert "kit error: title is missing" in capsys.readouterr().err


def test_approve_and_remove_need_yes(capsys):
    for argv in (["approve", "DEMO-S-1", "-j", "demo"], ["remove-draft", "12", "-j", "demo"]):
        with pytest.raises(SystemExit) as e:
            _cli.main(argv)
        assert e.value.code == 2
    assert "cannot be taken back" in capsys.readouterr().err
