"""Session flows against a stub HTTP layer that serves fixtures and records requests."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import pytest

from agentic_editorialmanager import AuthError, Cookie, EditorialManagerSession, PageError

IDENT = [Cookie("EM-Identity-Session-ELSEVIER-0", "tok", "id.editorialmanager.com", "/", 4102444800)]


@dataclass
class Resp:
    url: str
    text: str = ""
    status_code: int = 200


@dataclass
class StubHttp:
    pages: dict
    auth_status: int = 200
    calls: list = field(default_factory=list)

    class _Jar:
        jar: list = []

        def set(self, *a, **k):
            pass

    cookies = _Jar()

    def get(self, url, headers=None):
        self.calls.append(("GET", url, None, headers))
        if "/api/v1/journal/" in url:
            return Resp(url, '{"users": []}', self.auth_status)
        return self._serve(url)

    def post(self, url, data=None, headers=None):
        self.calls.append(("POST", url, data, headers))
        return self._serve(url)

    def _serve(self, url):
        page = url.rsplit("/", 1)[1].split("?")[0]
        if page not in self.pages:
            return Resp(url.replace(page, "login.ashx?pg=" + page), "<title>Login</title>")
        return Resp(url, self.pages[page])


@pytest.fixture
def em(page, tmp_path, monkeypatch):
    monkeypatch.setenv("EM_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("EM_IDENTITY_COOKIES", "[]")
    s = EditorialManagerSession("DEMO", cookies=IDENT)
    s.http = StubHttp({
        "Default.aspx": page("default_navmenu.html"),
        "reviewers.asp": page("reviewers.html"),
        "Reviewer_NewInvitations.aspx": page("new_invitations.html"),
        "reviewer_decline.asp": page("reviewer_decline.html"),
        "reviewer_decline2.asp": page("reviewer_decline2.html"),
    })
    return s


def test_authenticate_then_switch_role(em):
    assert em.reviewer_menu()["new_reviewer_invitations"] == 2
    method, url, _, headers = em.http.calls[0]
    assert url == "https://id.editorialmanager.com/api/v1/journal/demo/authenticate?newRegistration=false"
    assert headers["X-Identity-Provider"] == "ELSEVIER"
    posts = [c for c in em.http.calls if c[0] == "POST"]
    assert len(posts) == 1 and posts[0][2]["RoleDropdown"] == "reviewer"
    assert posts[0][2]["__EVENTTARGET"] == "RoleDropdown" and posts[0][2]["__VIEWSTATE"] == "VS123"


def test_role_switched_once(em):
    em.invitations()
    em.invitations()
    assert sum(1 for c in em.http.calls if c[0] == "POST") == 1


def test_decline_posts_the_form_and_logs(em, tmp_path):
    msg = em.decline("DEMO-D-26-00042", "Out of my area; ask Dr. X.")
    assert "DEMO-D-26-00042" in msg
    method, url, data, headers = em.http.calls[-1]
    assert (method, url) == ("POST", "https://www.editorialmanager.com/demo/reviewer_decline2.asp")
    # the same body a browser sends (see the HAR of a manual decline)
    assert data == {"docID": "501", "rev": "0", "ms_num": "DEMO-D-26-00042",
                    "msid": "11111111-2222-3333-4444-555555555555", "reason": "Out of my area; ask Dr. X."}
    assert headers["Referer"].startswith("https://www.editorialmanager.com/demo/reviewer_decline.asp?docid=501")
    log = [json.loads(line) for line in (tmp_path / "em_actions.jsonl").read_text().splitlines()]
    assert log[-1]["action"] == "decline" and log[-1]["ok"] is True


def test_decline_unknown_manuscript(em):
    with pytest.raises(KeyError):
        em.decline("DEMO-D-26-99999")
    assert not any(c[0] == "POST" and "decline2" in c[1] for c in em.http.calls)


def test_decline_unconfirmed_raises(em, page):
    em.http.pages["reviewer_decline2.asp"] = page("reviewers.html")
    with pytest.raises(PageError, match="not confirmed"):
        em.decline("DEMO-D-26-00042")


def test_login_page_is_an_error(em):
    del em.http.pages["Reviewer_NewInvitations.aspx"]
    with pytest.raises(PageError, match="Login"):
        em.invitations()


@pytest.mark.parametrize("status,exc", [(401, AuthError), (409, AuthError), (404, PageError)])
def test_authenticate_failures(em, status, exc):
    em.http.auth_status = status
    with pytest.raises(exc):
        em.invitations()
