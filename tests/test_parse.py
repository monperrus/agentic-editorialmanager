"""Page parsers on fixtures."""

from __future__ import annotations

import pytest

from agentic_editorialmanager._parse import (
    decline_params,
    page_title,
    parse_decline_confirmation,
    parse_form,
    parse_invitations,
    parse_reviewer_menu,
)


def test_invitations_rows(page):
    invs = parse_invitations(page("new_invitations.html"))
    assert [i.ms_number for i in invs] == ["DEMO-D-26-00042", "DEMO-D-26-00077"]
    a = invs[0]
    assert a.title == "A Study of Imaginary Systems & Their Proofs"
    assert a.article_type == "Full Length Article"
    assert a.status == "Under Review"
    assert a.invited_on == "Dec 14, 2026"
    assert a.days_outstanding == "1"
    assert a.editor == "Jane Editor, Ph.D."
    assert a.corresponding_author == "Alice Author,Example University"
    assert a.other_authors == "Bob Coauthor,Sample Institute; Carol Coauthor,Test Lab"
    assert a.keywords == "formal methods; testing"
    assert a.classifications == "1: Software; 2: AI (securing of)"
    assert (a.docid, a.rev, a.msid) == ("501", "0", "11111111-2222-3333-4444-555555555555")
    assert a.decline_url == ("reviewer_decline.asp?docid=501&rev=0&ms_num=DEMO-D-26-00042"
                             "&msid=11111111-2222-3333-4444-555555555555&returnPage=newgrid")
    assert invs[1].other_authors == ""
    assert invs[1].decline_url.startswith("reviewer_decline.asp?docid=502&")


def test_invitations_empty_grid(page):
    assert parse_invitations(page("new_invitations_empty.html")) == []


def test_invitations_rejects_other_pages(page):
    with pytest.raises(ValueError, match="Reviewer Main Menu"):
        parse_invitations(page("reviewers.html"))


def test_invitations_warns_when_grid_has_more_rows(page):
    html = page("new_invitations.html").replace('"TotalRecords": 2', '"TotalRecords": 30')
    with pytest.warns(UserWarning, match="30 invitations"):
        assert len(parse_invitations(html)) == 2


def test_reviewer_menu(page):
    assert parse_reviewer_menu(page("reviewers.html")) == {
        "new_reviewer_invitations": 2,
        "my_reviewer_assignments": 0,
        "completed_assignments": 3,
    }


def test_decline_form(page):
    action, fields = parse_form(page("reviewer_decline.html"), "declineForm")
    assert action == "reviewer_decline2.asp"
    assert fields == {"docID": "501", "rev": "0", "ms_num": "DEMO-D-26-00042",
                      "msid": "11111111-2222-3333-4444-555555555555", "reason": ""}


def test_role_form_takes_selected_option(page):
    _, fields = parse_form(page("default_navmenu.html"), "navMenuForm")
    assert fields["RoleDropdown"] == "author"
    assert fields["__VIEWSTATE"] == "VS123"


def test_missing_form(page):
    with pytest.raises(ValueError, match="no form"):
        parse_form(page("reviewers.html"), "declineForm")


def test_decline_confirmation(page):
    html = page("reviewer_decline2.html")
    assert parse_decline_confirmation(html, "DEMO-D-26-00042")
    assert not parse_decline_confirmation(html, "DEMO-D-26-00077")
    assert not parse_decline_confirmation(page("reviewer_decline.html"), "DEMO-D-26-00042")


def test_decline_params():
    assert decline_params("reviewer_decline.asp?docid=5&rev=1&ms_num=X-1&msid=abc") == {
        "docid": "5", "rev": "1", "ms_num": "X-1", "msid": "abc"}


def test_page_title(page):
    assert page_title(page("reviewers.html")) == "Reviewer Main Menu - Editorial Manager"
