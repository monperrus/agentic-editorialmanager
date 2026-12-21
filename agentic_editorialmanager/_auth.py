"""Sign-in material: browser cookies imported once, kept in the OS secret store. Never a password.

Editorial Manager journals sign in one of two ways (see `_session.login_mode`):

* identity (Elsevier journals): `id.editorialmanager.com` delegates to the publisher's identity
  provider and leaves an `EM-Identity-Session-<PROVIDER>-<n>` cookie on `id.editorialmanager.com`,
  valid for days. With it, any journal session is minted without a password.
* ORCID (e.g. Springer journals): the journal's legacy login page accepts an ORCID OAuth code.
  With the user's orcid.org session cookies, ORCID hands out that code without a password once
  the user has authorized the journal. The orcid.org cookies and the code come from the
  `agentic-orcid` package, whose secret-store entry other agentic tools share.

So the client never handles a password: sign in once in the browser (to the journal, or at
orcid.org), then import the cookies from Chrome or Firefox.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path

import agentic_orcid as _ao
from agentic_orcid import Cookie

KEYRING_SERVICE = "agentic-editorialmanager"
KEYRING_NAME = "identity-cookies"
IDENTITY_HOST = "id.editorialmanager.com"
IDENTITY_COOKIE_PREFIX = "EM-Identity-Session-"
ORCID_HOST = "orcid.org"
ORCID_SESSION_COOKIE = "SESSION"

FIREFOX_ROOTS = _ao._cookies.FIREFOX_ROOTS
CHROME_ROOTS = _ao._cookies.CHROME_ROOTS

__all__ = ["AuthError", "Cookie", "import_browser", "import_from_firefox", "load", "load_orcid", "save",
           "save_orcid", "expires_at"]


class AuthError(RuntimeError):
    """No usable sign-in: sign in in the browser, then import the cookies."""


def identity_cookies(cookies: list[Cookie]) -> list[Cookie]:
    """The unexpired cookies of the identity host (the session cookie and its load-balancer nonce)."""
    ident = [c for c in cookies if c.domain.lstrip(".") == IDENTITY_HOST and not c.expired()]
    return ident if any(c.name.startswith(IDENTITY_COOKIE_PREFIX) for c in ident) else []


orcid_cookies = _ao.orcid_cookies


def _expiry(cookies: list[Cookie]) -> int:
    return max((c.expiry for c in cookies if c.name.startswith(IDENTITY_COOKIE_PREFIX)), default=0)


def expires_at(cookies: list[Cookie]) -> int:
    """Unix time at which the identity session ends (0 if unknown)."""
    return _expiry(cookies)


def _best(profiles: list[Path], read) -> tuple[list[Cookie], list[Cookie]]:
    """(identity, orcid) cookies: identity from the profile whose session lasts longest, orcid from the first."""
    ident: list[Cookie] = []
    orcid: list[Cookie] = []
    for prof in profiles:
        found = identity_cookies(read(prof, "editorialmanager.com"))
        if found and _expiry(found) > _expiry(ident):
            ident = found
        if not orcid:
            orcid = orcid_cookies(read(prof, ORCID_HOST))
    return ident, orcid


def import_from_firefox(profile: Path | None = None) -> list[Cookie]:
    """Identity cookies of `profile`, or of the profile whose identity session expires last."""
    ident, _ = _best([profile] if profile else _ao.firefox_profiles(FIREFOX_ROOTS), _ao.read_firefox_cookies)
    if not ident:
        raise AuthError("no Editorial Manager identity session in Firefox: sign in to your journal's Editorial "
                        "Manager site in Firefox, then import again")
    return ident


def import_browser(browser: str, profile: Path | None = None) -> tuple[list[Cookie], list[Cookie]]:
    """(identity, orcid) cookie sets from Chrome or Firefox; either may be empty, not both."""
    if browser == "chrome":
        profiles = [profile] if profile else _ao.chrome_profiles(CHROME_ROOTS)
        read = _ao.read_chrome_cookies
    else:
        profiles = [profile] if profile else _ao.firefox_profiles(FIREFOX_ROOTS)
        read = _ao.read_firefox_cookies
    if not profiles:
        raise AuthError(f"no {browser} profile with cookies found")
    try:
        ident, orcid = _best(profiles, read)
    except _ao.BrowserError as e:
        raise AuthError(str(e)) from e
    if not ident and not orcid:
        raise AuthError(f"no sign-in in {browser}: sign in at https://orcid.org (journals with ORCID login) or "
                        "to your journal's Editorial Manager site (Elsevier identity), then import again")
    return ident, orcid


def _dump(cookies: list[Cookie]) -> str:
    return json.dumps([asdict(c) for c in cookies])


def save(cookies: list[Cookie]) -> None:
    import keyring

    keyring.set_password(KEYRING_SERVICE, KEYRING_NAME, _dump(cookies))


def save_orcid(cookies: list[Cookie]) -> None:
    """Store the orcid.org cookies where every agentic tool finds them (agentic-orcid's entry)."""
    _ao._store.save(cookies)


def _load(env: str, name: str, missing: str) -> list[Cookie]:
    raw = os.environ.get(env)
    if raw is None:
        _ensure_dbus()
        import keyring

        raw = keyring.get_password(KEYRING_SERVICE, name)
    if not raw:
        raise AuthError(missing)
    return [Cookie(**c) for c in json.loads(raw)]


def load() -> list[Cookie]:
    """Stored identity cookies; `EM_IDENTITY_COOKIES` (the same JSON) overrides the secret store."""
    return _load("EM_IDENTITY_COOKIES", KEYRING_NAME,
                 "no identity session stored: run `agentic-editorialmanager auth import-firefox` (or import-chrome)")


def load_orcid() -> list[Cookie]:
    """Stored orcid.org cookies (agentic-orcid's entry; `AGENTIC_ORCID_COOKIES` overrides it)."""
    try:
        return _ao.load_cookies()
    except _ao.StoreError as e:
        raise AuthError("no ORCID session stored: sign in at https://orcid.org in Chrome, then run "
                        "`agentic-editorialmanager auth import-chrome`") from e


def _ensure_dbus() -> None:
    """Point a cron-launched process at the user's session bus, where the secret store lives."""
    if "DBUS_SESSION_BUS_ADDRESS" not in os.environ and hasattr(os, "getuid"):
        run = f"/run/user/{os.getuid()}"
        if os.path.exists(f"{run}/bus"):
            os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={run}/bus"
            os.environ.setdefault("XDG_RUNTIME_DIR", run)
