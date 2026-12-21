# agentic-editorialmanager

Drive [Editorial Manager](https://www.editorialmanager.com) (Aries Systems) as a reviewer or an
author, without a browser: a Python library and a CLI for coding agents and scripts. Sibling of
[agentic-scholarone](https://github.com/monperrus/agentic-scholarone) for ScholarOne.

What it does today, on any journal (`https://www.editorialmanager.com/<journal>/`):

* sign in without a password, with the Elsevier identity session or with ORCID (e.g. Springer
  journals such as EMSE), from cookies imported from Chrome or Firefox;
* reviewer menu counts (new invitations, assignments, completed);
* list pending review invitations: number, title, type, editor, authors, keywords, classifications;
* decline an invitation, with an optional message to the editor;
* as author, list your manuscripts in every Author Main Menu folder, with status and decision.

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

The client never handles a password. Journals sign in one of two ways, read from their login page
(`EM_LOGIN=identity|orcid` overrides):

* **identity** (Elsevier journals): `id.editorialmanager.com` delegates to the publisher's identity
  provider (password, then a link mailed to confirm the device). That leaves an identity session
  cookie, valid for days, from which the client mints a session on any journal. Sign in to your
  journal's Editorial Manager site in the browser.
* **ORCID** (e.g. Springer journals): the journal's "Login using ORCID". With your orcid.org
  session, ORCID hands out the login code without a password for a journal you signed in to with
  ORCID before (once, in the browser). Sign in at https://orcid.org in the browser. This part is the
  [agentic-orcid](https://github.com/monperrus/agentic-orcid) package; its stored session is shared.

Then copy the sessions into the OS secret store:

```bash
agentic-editorialmanager auth import-chrome      # or import-firefox: identity and orcid.org sessions
agentic-editorialmanager auth status -j emse     # with -j, signs in and says how (identity or orcid)
```

Repeat when a session ends. Chrome's cookies are encrypted with a key from the OS keyring; if that
keyring is locked, the error names it. `EM_IDENTITY_COOKIES` and `AGENTIC_ORCID_COOKIES` (the JSON
the secret store holds) override the store, e.g. on a machine without one. `EM_PROVIDER` sets the
identity provider (default `ELSEVIER`).

## CLI

```bash
export EM_JOURNAL=cose                           # or -j cose on each command
agentic-editorialmanager menu
agentic-editorialmanager invitations -v          # --json for machine output
agentic-editorialmanager decline COSE-D-26-01234 --reason "Out of my area; try Dr. X."   # says what it would do
agentic-editorialmanager decline COSE-D-26-01234 --reason "..." --yes                     # sends
agentic-editorialmanager submissions -j emse     # your manuscripts as author, with status and decision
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

for s in EditorialManagerSession("emse").submissions():   # signs in with ORCID on Springer journals
    print(s.ms_number, s.status, s.decision)
```

Every state-changing action is appended to `em_actions.jsonl` in the state directory
(`EM_STATE_DIR`, default `~/.local/state/agentic-editorialmanager`).

## How it works

Identity sign-in and reviewer pages:

1. `GET id.editorialmanager.com/api/v1/journal/<journal>/authenticate?newRegistration=false` with
   header `X-Identity-Provider: ELSEVIER` and the identity cookie sets the journal's `EMSessionID`.
2. `POST <journal>/Default.aspx` with `__EVENTTARGET=RoleDropdown&RoleDropdown=reviewer` (plus the
   page's view state) switches the session to the reviewer role; without it the reviewer pages
   answer with a "Security Warning" error page.
3. `GET Reviewer_NewInvitations.aspx`: rows are in the third argument of `new fgrid.fg(...)`.
4. Decline: `GET reviewer_decline.asp?docid=…&ms_num=…&msid=…`, then `POST reviewer_decline2.asp`
   with `docID, rev, ms_num, msid, reason`; the answer is "Decline Review Confirmation".

ORCID sign-in (`login.asp` has `hdnUseOrcidLogin=True`):

1. `GET`, then `POST DotNetPopUps/OrcidPopUp.aspx?authenticate=1` (its hidden form): the answer's
   `orcidUrl` is ORCID's authorize link for this journal. In a browser, that page also logs you out
   of orcid.org, in JavaScript; the client skips it.
2. `agentic_orcid.authorize(orcidUrl)` asks `auth.orcid.org/oauth2/authorize` with the orcid.org
   cookies and gets back the popup URL with `?code=`.
3. `GET` that URL in the journal session: the journal exchanges the code (`orcidAuthenticated`,
   `orcidId`). `POST login.asp?` with `orcid`, `orcidAuthenticated`, `orcidLogin=1`, then post the
   returned form to `LoginAction.ashx`. `SessionThreadContentPage.ashx` then says
   `IsUserFullyLoggedIn: true`.

Author folders: `AuthorMainMenu.aspx` lists folders with counts; each non-empty one links to a page
(`auth_pendSubmissions.asp`, `auth_compSubmissions.asp`, ...) whose `datatable` rows are read by
column header.

## Development

```bash
uv venv && uv pip install -e ".[dev]"
pytest && ruff check . && mypy agentic_editorialmanager
```

Tests run on hand-written HTML fixtures shaped like the real pages. Never commit pages or HAR
captures from a live session: they hold passwords, cookies and the names of authors.

## License

MIT
