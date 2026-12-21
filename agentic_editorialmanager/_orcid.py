"""Editorial Manager's legacy "Login using ORCID", done over HTTP with the user's orcid.org session.

In a browser: `login.asp` opens the popup `DotNetPopUps/OrcidPopUp.aspx?authenticate=1`, whose
first page logs the browser out of orcid.org (client-side JavaScript only) and posts back; the
answer carries `orcidUrl`, ORCID's authorize link with EM's client id and the popup as
redirect URI. After ORCID, the popup page (now with `?code=`) exchanges the code server-side and
fills `orcidAuthenticated` and `orcidId`; the opener then posts the login form to `login.asp`
with `orcid`, `orcidAuthenticated` and `orcidLogin=1`, and the page that comes back posts its own
hidden form to `LoginAction.ashx`, which signs the session in.

Here the ORCID step is `agentic_orcid.authorize` (no password, no consent screen for a journal
the user signed in to with ORCID before); the rest is replayed as is.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import agentic_orcid

from ._forms import page_title, parse_form

POPUP = "DotNetPopUps/OrcidPopUp.aspx?authenticate=1"


class OrcidLoginError(RuntimeError):
    """A step of the ORCID login did not answer as expected."""


def hidden_fields(html: str, form: str) -> dict[str, str]:
    try:
        return parse_form(html, form)[1]
    except ValueError as e:
        raise OrcidLoginError(str(e)) from e


def login(http: Any, url: Callable[[str], str], orcid_cookies: list, status: Callable[[], dict]) -> None:
    """Sign `http` (an anonymous journal session) in through ORCID. Raises unless signed in."""
    http.get(url("default.aspx"))
    r = http.get(url("login.asp"), headers={"Referer": url("mainpage.html")})
    login_form = hidden_fields(r.text, "loginForm")
    r = http.get(url(POPUP), headers={"Referer": url("login.asp")})
    fields = hidden_fields(r.text, "form1")
    r = http.post(url(POPUP), data=fields, headers={"Referer": url(POPUP)})
    authorize_url = hidden_fields(r.text, "form1").get("orcidUrl", "")
    if "oauth/authorize" not in authorize_url:
        raise OrcidLoginError("the journal's ORCID popup gave no ORCID authorize link")
    redirect = agentic_orcid.authorize(authorize_url, orcid_cookies, http)
    if not redirect.startswith(url("DotNetPopUps/")):
        raise OrcidLoginError("ORCID redirects elsewhere than this journal's ORCID popup")
    r = http.get(redirect, headers={"Referer": "https://orcid.org/"})
    cb = hidden_fields(r.text, "form1")
    if str(cb.get("orcidAuthenticated", "")).lower() not in ("1", "true") or not cb.get("orcidId"):
        raise OrcidLoginError(f"the journal did not accept the ORCID code (page {page_title(r.text)!r}; "
                              "is your ORCID iD linked to an account on this journal?)")
    login_form.update({"orcid": cb["orcidId"], "orcidAuthenticated": cb["orcidAuthenticated"], "orcidLogin": "1"})
    r = http.post(url("login.asp?"), data=login_form, headers={"Referer": url("login.asp")})
    action = hidden_fields(r.text, "loginForm")
    if action.get("orcidLogin") != "1":
        raise OrcidLoginError(f"login.asp did not take the ORCID login (page {page_title(r.text)!r})")
    http.post(url("LoginAction.ashx?"), data=action, headers={"Referer": url("login.asp")})
    if not status().get("IsUserFullyLoggedIn"):
        raise OrcidLoginError("ORCID login went through but the journal session is not signed in")
