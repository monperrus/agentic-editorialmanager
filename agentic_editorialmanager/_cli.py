"""Command line: `agentic-editorialmanager <command>`; `--json` for machine output.

Exit codes: 0 done, 1 server/page error, 2 usage or refused (missing --yes), 3 authentication.
Commands print nothing when there is nothing to report (e.g. no pending invitation).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import _auth
from ._auth import AuthError
from ._session import EditorialManagerSession, PageError


def _journal(args) -> str:
    j = args.journal or os.environ.get("EM_JOURNAL", "")
    if not j:
        raise SystemExit("error: give --journal ACRONYM (the path after editorialmanager.com/) or set EM_JOURNAL")
    return j


def _out(args, data, text: str) -> None:
    if args.json:
        print(json.dumps(data, indent=1, ensure_ascii=False))
    elif text:
        print(text)


def cmd_import_firefox(args) -> None:
    cookies = _auth.import_from_firefox(Path(args.profile) if args.profile else None)
    _auth.save(cookies)
    exp = _auth.expires_at(cookies)
    _out(args, {"imported": len(cookies), "expires": exp},
         f"identity session stored, expires {time.strftime('%Y-%m-%d %H:%M', time.localtime(exp))}")


def cmd_status(args) -> None:
    cookies = _auth.load()
    exp = _auth.expires_at(cookies)
    left = exp - time.time()
    data = {"expires": exp, "valid": left > 0}
    if args.journal or os.environ.get("EM_JOURNAL"):
        em = EditorialManagerSession(_journal(args), cookies)
        em.authenticate()
        data["journal"] = em.journal
    _out(args, data, f"identity session expires {time.strftime('%Y-%m-%d %H:%M', time.localtime(exp))}"
         + (" (EXPIRED)" if left <= 0 else f" ({left / 3600:.0f} h left)")
         + (f"; {data['journal']} accepts it" if "journal" in data else ""))


def cmd_menu(args) -> None:
    counts = EditorialManagerSession(_journal(args)).reviewer_menu()
    _out(args, counts, "\n".join(f"{v:4d}  {k.replace('_', ' ')}" for k, v in counts.items()))


def cmd_invitations(args) -> None:
    invs = EditorialManagerSession(_journal(args)).invitations()
    lines = []
    for i in invs:
        lines.append(f"{i.ms_number}  invited {i.invited_on}  editor {i.editor}\n  {i.title}")
        if args.verbose:
            lines.append(f"  type: {i.article_type}\n  authors: {i.corresponding_author}; {i.other_authors}"
                         f"\n  keywords: {i.keywords}\n  classifications: {i.classifications}")
    _out(args, [i.as_dict() for i in invs], "\n".join(lines))


def cmd_decline(args) -> None:
    em = EditorialManagerSession(_journal(args))
    inv = em.invitation(args.ms_number)
    if not args.yes:
        print(f"would decline {inv.ms_number} ({inv.title}) on {em.journal}"
              + (f" with reason: {args.reason!r}" if args.reason else " without a reason")
              + "; the editor is notified. Add --yes to send.", file=sys.stderr)
        raise SystemExit(2)
    msg = em.decline(args.ms_number, args.reason)
    _out(args, {"ms_number": args.ms_number, "declined": True}, msg)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentic-editorialmanager", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--journal", "-j", help="journal acronym, e.g. cose (default: $EM_JOURNAL)")
    common.add_argument("--json", action="store_true", help="machine-readable output")
    sub = p.add_subparsers(dest="command", required=True)

    auth = sub.add_parser("auth", help="identity session (sign-in) management")
    asub = auth.add_subparsers(dest="auth_command", required=True)
    s = asub.add_parser("import-firefox", parents=[common],
                        help="copy the identity session from Firefox into the OS secret store")
    s.add_argument("--profile", help="Firefox profile directory (default: the freshest session found)")
    s.set_defaults(func=cmd_import_firefox)
    s = asub.add_parser("status", parents=[common],
                        help="show when the identity session expires; with --journal, check it signs in")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("menu", parents=[common], help="reviewer menu counts")
    s.set_defaults(func=cmd_menu)
    s = sub.add_parser("invitations", parents=[common], help="pending reviewer invitations")
    s.add_argument("--verbose", "-v", action="store_true", help="also authors, keywords, classifications")
    s.set_defaults(func=cmd_invitations)
    s = sub.add_parser("decline", parents=[common], help="decline a review invitation (outward-facing)")
    s.add_argument("ms_number", help="manuscript number, e.g. COSE-D-26-07407")
    s.add_argument("--reason", default="", help="message to the editor (optional)")
    s.add_argument("--yes", action="store_true", help="really send; without it, only says what would happen")
    s.set_defaults(func=cmd_decline)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except AuthError as e:
        print(f"auth error: {e}", file=sys.stderr)
        return 3
    except (PageError, KeyError) as e:
        print(f"error: {e.args[0] if e.args else e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
