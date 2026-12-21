"""Author-side parsers on hand-written fixtures."""

from __future__ import annotations

from agentic_editorialmanager._parse import parse_author_folder, parse_author_menu
from agentic_editorialmanager._session import parse_login_mode


def test_author_menu(page):
    f = parse_author_menu(page("author_menu.html"))
    assert f["Submissions Being Processed"] == {"count": 1, "url": "auth_pendSubmissions.asp?currentPage=1"}
    assert f["Submissions Waiting for Author's Approval"] == {"count": 0, "url": ""}
    assert f["Submissions with a Decision"]["count"] == 2
    assert "Submit New Manuscript" not in f


def test_author_folder(page):
    (s,) = parse_author_folder(page("auth_pend.html"), "Submissions Being Processed")
    assert (s.ms_number, s.title, s.status, s.docid) == ("DEMO-D-26-00001", "A Study of Something & Else",
                                                         "With Editor", "777")
    assert (s.submitted_on, s.status_date) == ("21 Dec 2026", "22 Dec 2026")
    assert s.actions == ["View Submission", "Correspondence"]


def test_login_mode():
    assert parse_login_mode('<input type="hidden" id="hdnUseOrcidLogin" name="x" value="True" />'
                            '<input type="hidden" id="hdnUseIdentityLogin" value="False" />') == "orcid"
    assert parse_login_mode('<input id="hdnUseIdentityLogin" value="True"/><input id="hdnUseOrcidLogin" value="True"/>') \
        == "identity"
    assert parse_login_mode("<html></html>") is None


def test_decision_folder(page):
    (s,) = parse_author_folder(page("auth_comp.html"), "Submissions with a Decision")
    assert (s.ms_number, s.status, s.decision, s.decided_on, s.docid) == ("DEMO-D-13-00002", "Reject", "Reject",
                                                                          "14 Jul 2014", "55")
    assert s.extra == {}
