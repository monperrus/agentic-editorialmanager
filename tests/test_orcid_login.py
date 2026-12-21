"""EM's ORCID login replayed against a stub journal; ORCID itself is stubbed."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

import agentic_orcid
from agentic_editorialmanager import _orcid

BASE = "https://www.editorialmanager.com/demo/"
AUTHORIZE = ("https://orcid.org/oauth/authorize?client_id=APP-1&response_type=code&scope=/authenticate"
             "&redirect_uri=" + BASE + "DotNetPopUps/OrcidPopUp.aspx")


@dataclass
class R:
    text: str = ""
    status_code: int = 200


@dataclass
class Journal:
    popup: str
    accept_code: bool = True
    calls: list = field(default_factory=list)
    signed_in: bool = False

    def get(self, url, headers=None):
        self.calls.append(("GET", url.replace(BASE, ""), None))
        page = url.replace(BASE, "")
        if page.startswith("login.asp"):
            return R('<form name="loginForm"><input name="username" value=""/><input name="password" value=""/>'
                     '<input type="hidden" id="orcid" name="orcid" value=""/><input type="hidden" name="orcidLogin" '
                     'value="0"/></form>')
        if page.startswith("DotNetPopUps/OrcidPopUp.aspx?code="):
            ok = "true" if self.accept_code else "false"
            return R(self.popup.replace('id="orcidAuthenticated" value="0"', f'id="orcidAuthenticated" value="{ok}"')
                     .replace('<input type="hidden" name="orcidId" id="orcidId" />',
                              '<input type="hidden" name="orcidId" id="orcidId" value="0000-0001" />'))
        if page.startswith("DotNetPopUps/OrcidPopUp.aspx"):
            return R(self.popup)
        return R("<html></html>")

    def post(self, url, data=None, headers=None):
        page = url.replace(BASE, "")
        self.calls.append(("POST", page, dict(data or {})))
        if page.startswith("DotNetPopUps/OrcidPopUp.aspx"):
            return R(self.popup.replace('name="orcidUrl" id="orcidUrl" value=""',
                                        f'name="orcidUrl" id="orcidUrl" value="{AUTHORIZE.replace("&", "&amp;")}"'))
        if page == "login.asp?":
            return R('<form name="loginForm" action="#"><input type="hidden" name="username" value=""/>'
                     '<input type="hidden" name="role" value=""/>'
                     f'<input type="hidden" name="orcid" value="{data["orcid"]}"/>'
                     '<input type="hidden" name="orcidLogin" value="1"/></form>')
        if page == "LoginAction.ashx?":
            self.signed_in = data.get("orcidLogin") == "1" and data.get("orcid") == "0000-0001"
        return R("")


def run(journal, monkeypatch, authorize=None):
    seen = {}

    def fake_authorize(url, cookies, http):
        seen["url"] = url
        return BASE + "DotNetPopUps/OrcidPopUp.aspx?code=c0de"

    monkeypatch.setattr(agentic_orcid, "authorize", authorize or fake_authorize)
    _orcid.login(journal, lambda p: BASE + p, [], lambda: {"IsUserFullyLoggedIn": journal.signed_in})
    return seen


def test_orcid_login_flow(page, monkeypatch):
    j = Journal(page("orcid_popup.html"))
    seen = run(j, monkeypatch)
    assert seen["url"] == AUTHORIZE
    assert j.signed_in
    login_post = next(d for m, p, d in j.calls if m == "POST" and p == "login.asp?")
    assert (login_post["orcid"], login_post["orcidAuthenticated"], login_post["orcidLogin"]) == ("0000-0001", "true", "1")
    assert login_post["password"] == ""


def test_code_refused(page, monkeypatch):
    j = Journal(page("orcid_popup.html"), accept_code=False)
    with pytest.raises(_orcid.OrcidLoginError, match="did not accept"):
        run(j, monkeypatch)


def test_redirect_to_other_site_refused(page, monkeypatch):
    j = Journal(page("orcid_popup.html"))
    with pytest.raises(_orcid.OrcidLoginError, match="elsewhere"):
        run(j, monkeypatch, authorize=lambda u, c, h: "https://evil.example/cb?code=x")
