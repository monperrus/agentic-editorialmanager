"""Drive Editorial Manager (editorialmanager.com) without a browser: a library and CLI for agents."""

from __future__ import annotations

from ._auth import AuthError, Cookie
from ._parse import Invitation, Submission, parse_author_folder, parse_author_menu, parse_invitations, parse_reviewer_menu
from ._session import EditorialManagerSession, PageError
from ._submit import Kit, KitError, SubmitError, SubmitResult, load_kit

__all__ = [
    "AuthError",
    "Cookie",
    "EditorialManagerSession",
    "Invitation",
    "Kit",
    "KitError",
    "PageError",
    "Submission",
    "SubmitError",
    "SubmitResult",
    "load_kit",
    "parse_author_folder",
    "parse_author_menu",
    "parse_invitations",
    "parse_reviewer_menu",
]
