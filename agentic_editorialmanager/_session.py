"""HTTP session on one Editorial Manager journal, acting as a reviewer."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from urllib.parse import urljoin

from curl_cffi import requests

from . import _auth
from ._auth import AuthError, Cookie
from ._parse import (
    Invitation,
    decline_params,
    page_title,
    parse_decline_confirmation,
    parse_form,
    parse_invitations,
    parse_reviewer_menu,
)

BASE = "https://www.editorialmanager.com"
IDENTITY = "https://id.editorialmanager.com"


class PageError(RuntimeError):
    """The server answered with a login, error or unexpected page."""


def state_dir() -> Path:
    return Path(os.environ.get("EM_STATE_DIR", "~/.local/state/agentic-editorialmanager")).expanduser()


class EditorialManagerSession:
    """A signed-in session on `https://www.editorialmanager.com/<journal>/`.

    >>> em = EditorialManagerSession("cose")      # identity cookies from the secret store
    >>> em.invitations()                          # [Invitation(...), ...]
    """

    provider = "ELSEVIER"

    def __init__(self, journal: str, cookies: list[Cookie] | None = None, provider: str | None = None):
        self.journal = journal.strip("/").lower()
        self.provider = provider or os.environ.get("EM_PROVIDER", self.provider)
        self.http = requests.Session(impersonate="firefox")
        self._identity = cookies if cookies is not None else _auth.load()
        for c in self._identity:
            self.http.cookies.set(c.name, c.value, domain=c.domain, path=c.path)
        self._role: str | None = None
        self._authenticated = False

    # ---- plumbing -------------------------------------------------------------------------
    def url(self, page: str) -> str:
        return urljoin(f"{BASE}/{self.journal}/", page)

    def _get(self, page: str, referer: str = "Default.aspx") -> str:
        r = self.http.get(self.url(page), headers={"Referer": self.url(referer)})
        return self._check(r)

    def _post(self, page: str, data: dict[str, str], referer: str) -> str:
        r = self.http.post(self.url(page), data=data, headers={"Referer": self.url(referer)})
        return self._check(r)

    def _check(self, r) -> str:
        if r.status_code != 200:
            raise PageError(f"HTTP {r.status_code} on {r.url}")
        low = r.url.lower()
        if "login.ashx" in low or "/error.aspx" in low:
            raise PageError(f"{page_title(r.text)!r} at {r.url}")
        return r.text

    # ---- authentication -------------------------------------------------------------------
    def authenticate(self) -> None:
        """Mint a journal session from the identity session (no password, no mail)."""
        r = self.http.get(
            f"{IDENTITY}/api/v1/journal/{self.journal}/authenticate?newRegistration=false",
            headers={"Content-Type": "application/json", "X-Identity-Provider": self.provider,
                     "Accept": "application/json"},
        )
        if r.status_code == 409:
            raise AuthError(f"several Editorial Manager registrations match you on {self.journal}: "
                            "merge them in the browser first")
        if r.status_code == 404:
            raise PageError(f"no Editorial Manager journal {self.journal!r} (check {BASE}/{self.journal}/)")
        if r.status_code != 200:
            raise AuthError(f"identity session refused by {self.journal} (HTTP {r.status_code}): sign in "
                            "again in Firefox, then run `agentic-editorialmanager auth import-firefox`")
        self._authenticated = True
        self._save_identity()

    def _save_identity(self) -> None:
        """Store the identity cookies again if the server refreshed them."""
        fresh = [Cookie(c.name, c.value, c.domain or _auth.IDENTITY_HOST, c.path or "/",
                        int(c.expires) if c.expires else 0)
                 for c in self.http.cookies.jar if (c.domain or "").lstrip(".") == _auth.IDENTITY_HOST]
        if os.environ.get("EM_IDENTITY_COOKIES") is not None:
            return
        old = {(c.name, c.value) for c in self._identity}
        if fresh and {(c.name, c.value) for c in fresh} != old:
            try:
                _auth.save(fresh)
                self._identity = fresh
            except Exception:  # secret store unavailable: the old cookies still work until expiry
                pass

    def ensure_role(self, role: str = "reviewer") -> None:
        """Switch the journal session to `role` with the navigation bar's role dropdown."""
        if not self._authenticated:
            self.authenticate()
        if self._role == role:
            return
        html = self._get("Default.aspx")
        action, fields = parse_form(html, "navMenuForm")
        if fields.get("RoleDropdown") != role:
            fields.update({"__EVENTTARGET": "RoleDropdown", "__EVENTARGUMENT": "", "RoleDropdown": role})
            self._post(action or "Default.aspx", fields, referer="Default.aspx")
        self._role = role

    # ---- reviewer -------------------------------------------------------------------------
    def reviewer_menu(self) -> dict[str, int]:
        """Counts of the Reviewer Main Menu: new invitations, assignments, completed."""
        self.ensure_role("reviewer")
        return parse_reviewer_menu(self._get("reviewers.asp"))

    def invitations(self) -> list[Invitation]:
        """Pending reviewer invitations (the "New Reviewer Invitations" grid)."""
        self.ensure_role("reviewer")
        return parse_invitations(self._get("Reviewer_NewInvitations.aspx", referer="reviewers.asp"))

    def invitation(self, ms_number: str) -> Invitation:
        for inv in self.invitations():
            if inv.ms_number == ms_number:
                return inv
        raise KeyError(f"no pending invitation for {ms_number} on {self.journal}")

    def decline(self, ms_number: str, reason: str = "") -> str:
        """Decline the invitation to review `ms_number`. Outward-facing: the editor is told.

        Returns the confirmation text. Raises unless the server confirms.
        """
        inv = self.invitation(ms_number)
        if not inv.decline_url:
            raise PageError(f"{ms_number}: the invitation offers no decline link")
        html = self._get(inv.decline_url, referer="Reviewer_NewInvitations.aspx")
        action, fields = parse_form(html, "declineForm")
        if fields.get("ms_num") != ms_number:
            raise PageError(f"decline form is for {fields.get('ms_num')!r}, not {ms_number!r}")
        fields["reason"] = reason
        result = self._post(action or "reviewer_decline2.asp", fields, referer=inv.decline_url)
        ok = parse_decline_confirmation(result, ms_number)
        self._log("decline", ms_number=ms_number, reason=reason, ok=ok,
                  params=decline_params(inv.decline_url))
        if not ok:
            raise PageError(f"decline of {ms_number} not confirmed: page {page_title(result)!r}")
        return f"Decline of {ms_number} forwarded to the journal."

    # ---- worklog --------------------------------------------------------------------------
    def _log(self, action: str, **fields) -> None:
        d = state_dir()
        d.mkdir(parents=True, exist_ok=True)
        entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "journal": self.journal, "action": action, **fields}
        with open(d / "em_actions.jsonl", "a") as f:
            f.write(json.dumps(entry) + "\n")
