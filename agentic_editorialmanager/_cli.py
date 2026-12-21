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
from ._draft import KitError, DraftError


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


def _import(args, browser: str) -> None:
    ident, orcid = _auth.import_browser(browser, Path(args.profile) if args.profile else None)
    lines, data = [], {"browser": browser, "identity": len(ident), "orcid": len(orcid)}
    if ident:
        _auth.save(ident)
        exp = _auth.expires_at(ident)
        data["identity_expires"] = exp
        lines.append(f"identity session stored, expires {time.strftime('%Y-%m-%d %H:%M', time.localtime(exp))}")
    if orcid:
        _auth.save_orcid(orcid)
        lines.append("orcid.org session stored (shared with agentic-orcid)")
    _out(args, data, "\n".join(lines))


def cmd_import_firefox(args) -> None:
    _import(args, "firefox")


def cmd_import_chrome(args) -> None:
    _import(args, "chrome")


def cmd_status(args) -> None:
    data: dict = {}
    lines = []
    try:
        exp = _auth.expires_at(_auth.load())
        data.update(identity_expires=exp, identity_valid=exp > time.time())
        left = exp - time.time()
        lines.append(f"identity session expires {time.strftime('%Y-%m-%d %H:%M', time.localtime(exp))}"
                     + (" (EXPIRED)" if left <= 0 else f" ({left / 3600:.0f} h left)"))
    except AuthError:
        data["identity_valid"] = False
    if args.journal or os.environ.get("EM_JOURNAL"):
        em = EditorialManagerSession(_journal(args))
        em.authenticate()
        data.update(journal=em.journal, login=em.login)
        lines.append(f"{em.journal} accepts it ({em.login})")
    elif not lines:
        raise AuthError("nothing stored: run `agentic-editorialmanager auth import-chrome` (or import-firefox)")
    _out(args, data, "; ".join(lines))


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


def cmd_submissions(args) -> None:
    subs = EditorialManagerSession(_journal(args)).submissions(args.folder)
    lines = [f"{s.ms_number or 'draft ' + s.docid}  {s.status}  (since {s.status_date}"
             + (f"; submitted {s.submitted_on}" if s.submitted_on else "")
             + (f"; decision {s.decision} on {s.decided_on}" if s.decision and s.decision != s.status else "")
             + f")\n  {s.title}"
             + (f"\n  folder: {s.folder}" if args.verbose else "") for s in subs]
    _out(args, [s.as_dict() for s in subs], "\n".join(lines))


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


def cmd_save_draft(args) -> None:
    from ._draft import load_kit, plan

    kit = load_kit(args.kit)
    problems = kit.problems()
    if problems:
        raise KitError("; ".join(problems))
    journal = args.journal or kit.journal or os.environ.get("EM_JOURNAL", "")
    if not journal:
        raise SystemExit("error: give --journal, `journal = ...` in the kit, or EM_JOURNAL")
    if not args.yes:
        steps = plan(kit)
        print(f"would save a draft on {journal}:\n" + "\n".join(f"  {i}. {s}" for i, s in enumerate(steps, 1))
              + "\nThe draft is created on the journal; nothing is approved. Add --yes to run.", file=sys.stderr)
        raise SystemExit(2)
    say = None if args.json else (lambda m: print(m, file=sys.stderr))
    res = EditorialManagerSession(journal).save_draft(kit, say=say)
    _out(args, res.as_dict(), f"draft {res.docid}: PDF being built. Check it with "
         f"`agentic-editorialmanager submissions -j {journal}`, view it in the browser, then "
         f"`agentic-editorialmanager approve <ms-number> -j {journal} --yes`.")


def cmd_remove_draft(args) -> None:
    em = EditorialManagerSession(_journal(args))
    if not args.yes:
        print(f"would permanently delete submission {args.docid} on {em.journal} (incomplete or not yet approved)."
              " Add --yes to delete.", file=sys.stderr)
        raise SystemExit(2)
    _out(args, {"docid": args.docid, "removed": True}, em.remove_draft(args.docid))


def cmd_approve(args) -> None:
    em = EditorialManagerSession(_journal(args))
    if not args.yes:
        print(f"would approve {args.ms_number} on {em.journal}: the submission goes to the editorial office and "
              "cannot be taken back. View the built PDF first. Add --yes to approve.", file=sys.stderr)
        raise SystemExit(2)
    _out(args, {"ms_number": args.ms_number, "approved": True}, em.approve(args.ms_number))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentic-editorialmanager", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--journal", "-j", help="journal acronym, e.g. cose (default: $EM_JOURNAL)")
    common.add_argument("--json", action="store_true", help="machine-readable output")
    sub = p.add_subparsers(dest="command", required=True)

    auth = sub.add_parser("auth", help="sign-in management: import and check the identity and orcid.org sessions")
    asub = auth.add_subparsers(dest="auth_command", required=True)
    s = asub.add_parser("import-firefox", parents=[common],
                        help="copy the identity and orcid.org sessions from Firefox into the OS secret store")
    s.add_argument("--profile", help="Firefox profile directory (default: the freshest session found)")
    s.set_defaults(func=cmd_import_firefox)
    s = asub.add_parser("import-chrome", parents=[common],
                        help="copy the identity and orcid.org sessions from Chrome into the OS secret store")
    s.add_argument("--profile", help="Chrome profile directory (default: all profiles)")
    s.set_defaults(func=cmd_import_chrome)
    s = asub.add_parser("status", parents=[common],
                        help="show the stored sign-in; with --journal, sign in and say how (identity or orcid)")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("menu", parents=[common], help="reviewer menu counts")
    s.set_defaults(func=cmd_menu)
    s = sub.add_parser("invitations", parents=[common], help="pending reviewer invitations")
    s.add_argument("--verbose", "-v", action="store_true", help="also authors, keywords, classifications")
    s.set_defaults(func=cmd_invitations)
    s = sub.add_parser("submissions", parents=[common], help="your manuscripts as author, with their status")
    s.add_argument("--folder", help='only this Author Main Menu folder, e.g. "Submissions Being Processed"')
    s.add_argument("--verbose", "-v", action="store_true", help="also the folder of each manuscript")
    s.set_defaults(func=cmd_submissions)
    s = sub.add_parser("decline", parents=[common], help="decline a review invitation (outward-facing)")
    s.add_argument("ms_number", help="manuscript number, e.g. COSE-D-26-07407")
    s.add_argument("--reason", default="", help="message to the editor (optional)")
    s.add_argument("--yes", action="store_true", help="really send; without it, only says what would happen")
    s.set_defaults(func=cmd_decline)
    s = sub.add_parser("save-draft", parents=[common],
                       help="save a new manuscript from a kit file as a draft on the journal, up to the PDF for "
                            "approval; nothing reaches the editors until `approve`")
    s.add_argument("kit", help="kit file (TOML): article type, files, authors, answers, title, abstract, ...")
    s.add_argument("--yes", action="store_true", help="really run; without it, only lists the actions")
    s.set_defaults(func=cmd_save_draft)
    s = sub.add_parser("remove-draft", parents=[common],
                       help="delete an incomplete or not yet approved submission (irreversible)")
    s.add_argument("docid", type=int, help="the draft's document id (`submissions` shows it)")
    s.add_argument("--yes", action="store_true", help="really delete")
    s.set_defaults(func=cmd_remove_draft)
    s = sub.add_parser("approve", parents=[common],
                       help="approve a built PDF: the submission goes to the journal (irreversible)")
    s.add_argument("ms_number", help="manuscript number shown while waiting for approval")
    s.add_argument("--yes", action="store_true", help="really approve")
    s.set_defaults(func=cmd_approve)
    return p


def _draft_hint(e: Exception) -> str:
    docid = getattr(e, "docid", None)
    return (f"\nThe draft {docid} stays in Incomplete Submissions: fix and finish it in the browser, or delete it with "
            f"`agentic-editorialmanager remove-draft {docid} --yes`.") if docid else ""


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except AuthError as e:
        print(f"auth error: {e}", file=sys.stderr)
        return 3
    except KitError as e:
        print(f"kit error: {e}" + _draft_hint(e), file=sys.stderr)
        return 2
    except (PageError, KeyError, DraftError) as e:
        print(f"error: {e.args[0] if e.args else e}" + _draft_hint(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
