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
