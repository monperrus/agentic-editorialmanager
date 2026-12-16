"""Drive Editorial Manager (editorialmanager.com) without a browser: a library and CLI for agents."""

from __future__ import annotations

from ._auth import AuthError, Cookie
from ._parse import Invitation, parse_invitations, parse_reviewer_menu
from ._session import EditorialManagerSession, PageError

__all__ = [
    "AuthError",
    "Cookie",
    "EditorialManagerSession",
    "Invitation",
    "PageError",
    "parse_invitations",
    "parse_reviewer_menu",
]
