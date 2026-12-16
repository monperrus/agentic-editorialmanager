"""Identity cookies from a Firefox profile."""

from __future__ import annotations

import sqlite3
import time

import pytest

from agentic_editorialmanager import _auth


def make_profile(path, rows):
    path.mkdir(parents=True)
    db = sqlite3.connect(path / "cookies.sqlite")
    db.execute("CREATE TABLE moz_cookies (name TEXT, value TEXT, host TEXT, path TEXT, expiry INTEGER)")
    db.executemany("INSERT INTO moz_cookies VALUES (?,?,?,?,?)", rows)
    db.commit()
    db.close()
    return path


def test_import_picks_freshest_profile(tmp_path, monkeypatch):
    now = int(time.time())
    root = tmp_path / "firefox"
    make_profile(root / "a.old", [("EM-Identity-Session-ELSEVIER-0", "old", "id.editorialmanager.com", "/",
                                   (now + 3600) * 1000)])
    make_profile(root / "b.new", [
        ("EM-Identity-Session-ELSEVIER-0", "new", "id.editorialmanager.com", "/", (now + 7 * 86400) * 1000),
        ("AWSALBAuthNonce", "n", "id.editorialmanager.com", "/", (now + 900) * 1000),
        ("EMIdentity", "x", ".editorialmanager.com", "/", (now + 86400) * 1000),
        ("other", "y", "example.org", "/", (now + 86400) * 1000),
    ])
    (root / "profiles.ini").write_text("[Profile0]\nName=a\nIsRelative=1\nPath=a.old\n\n"
                                       "[Profile1]\nName=b\nIsRelative=1\nPath=b.new\n")
    monkeypatch.setattr(_auth, "FIREFOX_ROOTS", (str(root),))
    cookies = _auth.import_from_firefox()
    assert {c.name: c.value for c in cookies} == {"EM-Identity-Session-ELSEVIER-0": "new", "AWSALBAuthNonce": "n"}
    assert _auth.expires_at(cookies) == now + 7 * 86400  # ms converted to s


def test_import_without_session_fails(tmp_path, monkeypatch):
    root = tmp_path / "firefox"
    make_profile(root / "p", [("EM-Identity-Session-ELSEVIER-0", "gone", "id.editorialmanager.com", "/",
                               (int(time.time()) - 60) * 1000)])
    monkeypatch.setattr(_auth, "FIREFOX_ROOTS", (str(root),))
    with pytest.raises(_auth.AuthError):
        _auth.import_from_firefox()


def test_load_from_env(monkeypatch):
    monkeypatch.setenv("EM_IDENTITY_COOKIES",
                       '[{"name": "EM-Identity-Session-X-0", "value": "v", "domain": "id.editorialmanager.com"}]')
    assert _auth.load()[0].value == "v"
