# agentic-editorialmanager

Drive [Editorial Manager](https://www.editorialmanager.com) (Aries Systems / Elsevier) as a
reviewer, without a browser: a Python library and a CLI for coding agents and scripts. Sibling of
[agentic-scholarone](https://github.com/monperrus/agentic-scholarone) for ScholarOne.

What it does today, on any journal (`https://www.editorialmanager.com/<journal>/`):

* reviewer menu counts (new invitations, assignments, completed);
* list pending review invitations: number, title, type, editor, authors, keywords, classifications;
* decline an invitation, with an optional message to the editor.

Editorial Manager has no public API. This client speaks the web app's own protocol: ASP.NET forms
and the invitation grid, whose first rows the page carries inline as JSON.

> ⚠️ Editorial Manager is a live production system. Reading needs no care. **Declining is
> outward-facing**: the editor is told at once and it cannot be undone. The CLI refuses without
> `--yes`.

## Install

```bash
pip install agentic-editorialmanager
```

Python ≥ 3.10.

## Sign-in

The client never handles a password. Editorial Manager signs in through
`id.editorialmanager.com`, which delegates to the publisher's identity provider (for Elsevier
journals: password, then a link mailed to confirm the device). That leaves an identity session
cookie, valid for 7 days, from which the client mints a session on any journal.

1. Sign in to your journal's Editorial Manager site in Firefox.
2. Copy the identity session into the OS secret store:

```bash
agentic-editorialmanager auth import-firefox     # finds the freshest session in your Firefox profiles
agentic-editorialmanager auth status -j cose     # when it expires; with -j, checks the journal accepts it
```

Repeat when it expires. `EM_IDENTITY_COOKIES` (the JSON the secret store holds) overrides the store,
e.g. on a machine without one. `EM_PROVIDER` sets the identity provider (default `ELSEVIER`).

## CLI

```bash
export EM_JOURNAL=cose                           # or -j cose on each command
agentic-editorialmanager menu
agentic-editorialmanager invitations -v          # --json for machine output
agentic-editorialmanager decline COSE-D-26-01234 --reason "Out of my area; try Dr. X."   # says what it would do
agentic-editorialmanager decline COSE-D-26-01234 --reason "..." --yes                     # sends
```

Commands print nothing when there is nothing to report. Exit codes: 0 done, 1 page or server
error, 2 refused (no `--yes`) or usage, 3 sign-in needed.

## Library

```python
from agentic_editorialmanager import EditorialManagerSession

em = EditorialManagerSession("cose")             # identity cookies from the secret store
print(em.reviewer_menu())                        # {'new_reviewer_invitations': 2, ...}
for inv in em.invitations():
    print(inv.ms_number, inv.title, inv.invited_on, inv.editor)
em.decline("COSE-D-26-01234", reason="...")      # outward-facing; raises unless the server confirms
```

Every state-changing action is appended to `em_actions.jsonl` in the state directory
(`EM_STATE_DIR`, default `~/.local/state/agentic-editorialmanager`).

## How it works

1. `GET id.editorialmanager.com/api/v1/journal/<journal>/authenticate?newRegistration=false` with
   header `X-Identity-Provider: ELSEVIER` and the identity cookie sets the journal's `EMSessionID`.
2. `POST <journal>/Default.aspx` with `__EVENTTARGET=RoleDropdown&RoleDropdown=reviewer` (plus the
   page's view state) switches the session to the reviewer role; without it the reviewer pages
   answer with a "Security Warning" error page.
3. `GET Reviewer_NewInvitations.aspx`: rows are in the third argument of `new fgrid.fg(...)`.
4. Decline: `GET reviewer_decline.asp?docid=…&ms_num=…&msid=…`, then `POST reviewer_decline2.asp`
   with `docID, rev, ms_num, msid, reason`; the answer is "Decline Review Confirmation".

## Development

```bash
uv venv && uv pip install -e ".[dev]"
pytest && ruff check . && mypy agentic_editorialmanager
```

Tests run on hand-written HTML fixtures shaped like the real pages. Never commit pages or HAR
captures from a live session: they hold passwords, cookies and the names of authors.

## License

MIT
