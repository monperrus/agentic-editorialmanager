"""Identity cookies: import them from a Firefox profile, keep them in the OS secret store.

Editorial Manager signs in through `id.editorialmanager.com`, which delegates to a publisher's
identity provider (Elsevier: password, then a link mailed to confirm the device). That provider
leaves an `EM-Identity-Session-<PROVIDER>-<n>` cookie on `id.editorialmanager.com`, valid for
days. With it, any journal session is minted without a password (see `_session.authenticate`).
So the client never handles a password: sign in once in Firefox, import the cookies.
"""

from __future__ import annotations

import configparser
import json
import os
import shutil
import sqlite3
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

KEYRING_SERVICE = "agentic-editorialmanager"
KEYRING_NAME = "identity-cookies"
IDENTITY_HOST = "id.editorialmanager.com"
IDENTITY_COOKIE_PREFIX = "EM-Identity-Session-"

FIREFOX_ROOTS = (
    "~/.mozilla/firefox",
    "~/snap/firefox/common/.mozilla/firefox",
    "~/.var/app/org.mozilla.firefox/.mozilla/firefox",
    "~/Library/Application Support/Firefox",
    "~/AppData/Roaming/Mozilla/Firefox",
)


class AuthError(RuntimeError):
    """No usable identity session: sign in to Editorial Manager in Firefox, then import."""


@dataclass
class Cookie:
    name: str
    value: str
    domain: str
    path: str = "/"
    expiry: int = 0  # unix seconds, 0 = session cookie

    def expired(self, now: float | None = None) -> bool:
        return bool(self.expiry) and self.expiry < (now or time.time())


def firefox_profiles() -> list[Path]:
    """Every Firefox profile directory holding a cookie database."""
    found: list[Path] = []
    for root in FIREFOX_ROOTS:
        base = Path(os.path.expanduser(root))
        ini = base / "profiles.ini"
        dirs: list[Path] = []
        if ini.is_file():
            cp = configparser.ConfigParser()
            cp.read(ini)
            for sec in cp.sections():
                if "Path" in cp[sec]:
                    p = cp[sec]["Path"]
                    dirs.append(base / p if cp[sec].get("IsRelative", "1") == "1" else Path(p))
        elif base.is_dir():
            dirs = [d for d in base.iterdir() if d.is_dir()]
        found += [d for d in dirs if (d / "cookies.sqlite").is_file() and d not in found]
    return found


def read_firefox_cookies(profile: Path, host_suffix: str = "editorialmanager.com") -> list[Cookie]:
    """Cookies of `host_suffix` from a profile, read from a copy (Firefox locks the live file)."""
    with tempfile.TemporaryDirectory() as tmp:
        for suffix in ("", "-wal"):
            src = profile / f"cookies.sqlite{suffix}"
            if src.exists():
                shutil.copy(src, Path(tmp) / f"cookies.sqlite{suffix}")
        db = sqlite3.connect(Path(tmp) / "cookies.sqlite")
        try:
            rows = db.execute(
                "SELECT name, value, host, path, expiry FROM moz_cookies WHERE host LIKE ?",
                ("%" + host_suffix,),
            ).fetchall()
        finally:
            db.close()
    # Firefox stores expiry in ms in recent versions, in s in older ones.
    return [Cookie(n, v, h, p, int(e // 1000 if e > 10**11 else e)) for n, v, h, p, e in rows]


def identity_cookies(cookies: list[Cookie]) -> list[Cookie]:
    """The unexpired cookies of the identity host (the session cookie and its load-balancer nonce)."""
    ident = [c for c in cookies if c.domain.lstrip(".") == IDENTITY_HOST and not c.expired()]
    return ident if any(c.name.startswith(IDENTITY_COOKIE_PREFIX) for c in ident) else []


def import_from_firefox(profile: Path | None = None) -> list[Cookie]:
    """Identity cookies of `profile`, or of the profile whose identity session expires last."""
    best: list[Cookie] = []
    for prof in [profile] if profile else firefox_profiles():
        ident = identity_cookies(read_firefox_cookies(prof))
        if ident and _expiry(ident) > _expiry(best):
            best = ident
    if not best:
        raise AuthError(
            "no Editorial Manager identity session in Firefox: sign in to your journal's Editorial "
            "Manager site in Firefox, then import again"
        )
    return best


def _expiry(cookies: list[Cookie]) -> int:
    return max((c.expiry for c in cookies if c.name.startswith(IDENTITY_COOKIE_PREFIX)), default=0)


def expires_at(cookies: list[Cookie]) -> int:
    """Unix time at which the identity session ends (0 if unknown)."""
    return _expiry(cookies)


def save(cookies: list[Cookie]) -> None:
    import keyring

    keyring.set_password(KEYRING_SERVICE, KEYRING_NAME, json.dumps([asdict(c) for c in cookies]))


def load() -> list[Cookie]:
    """Stored identity cookies; `EM_IDENTITY_COOKIES` (the same JSON) overrides the secret store."""
    raw = os.environ.get("EM_IDENTITY_COOKIES")
    if raw is None:
        _ensure_dbus()
        import keyring

        raw = keyring.get_password(KEYRING_SERVICE, KEYRING_NAME)
    if not raw:
        raise AuthError("no identity session stored: run `agentic-editorialmanager auth import-firefox`")
    return [Cookie(**c) for c in json.loads(raw)]


def _ensure_dbus() -> None:
    """Point a cron-launched process at the user's session bus, where the secret store lives."""
    if "DBUS_SESSION_BUS_ADDRESS" not in os.environ and hasattr(os, "getuid"):
        run = f"/run/user/{os.getuid()}"
        if os.path.exists(f"{run}/bus"):
            os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={run}/bus"
            os.environ.setdefault("XDG_RUNTIME_DIR", run)
