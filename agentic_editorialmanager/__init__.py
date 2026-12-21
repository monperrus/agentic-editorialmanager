"""Drive Editorial Manager (editorialmanager.com) without a browser: a library and CLI for agents."""

from __future__ import annotations

from ._auth import AuthError, Cookie
from ._parse import Invitation, Submission, parse_author_folder, parse_author_menu, parse_invitations, parse_reviewer_menu
from ._session import EditorialManagerSession, PageError
from ._draft import Kit, KitError, DraftError, DraftResult, load_kit

__all__ = [
    "AuthError",
    "Cookie",
    "EditorialManagerSession",
    "Invitation",
    "Kit",
    "KitError",
    "PageError",
    "Submission",
    "DraftError",
    "DraftResult",
    "load_kit",
    "parse_author_folder",
    "parse_author_menu",
    "parse_invitations",
    "parse_reviewer_menu",
]
