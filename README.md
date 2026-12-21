# agentic-editorialmanager

Drive [Editorial Manager](https://www.editorialmanager.com) (Aries Systems) without a browser: a
Python library and a CLI for coding agents and scripts, meant to cover everything a user does on
the site, in every role. Sibling of
[agentic-scholarone](https://github.com/monperrus/agentic-scholarone) for ScholarOne.

What it does today, on any journal (`https://www.editorialmanager.com/<journal>/`):

* **Sign-in**, without a password: with the Elsevier identity session or with ORCID (e.g. Springer
  journals such as EMSE), from cookies imported from Chrome or Firefox.
* **Author**
  * list your manuscripts in every Author Main Menu folder, with status and decision;
  * save a new manuscript from a kit file (files, authors, questionnaire, title, abstract,
    comments) as a draft, up to "Build PDF for Approval";
  * approve a built submission (sends it to the editorial office), or delete a draft.
* **Reviewer**
  * menu counts (new invitations, assignments, completed);
  * list pending invitations: number, title, type, editor, authors, keywords, classifications;
  * decline an invitation, with an optional message to the editor.

Not yet: revisions and their response letter, accepting an invitation and submitting a review,
the editor role.

Editorial Manager has no public API. This client speaks the web app's own protocol: ASP.NET forms
and postbacks, form-list handlers, and grids whose first rows the page carries inline as JSON.

> ⚠️ Editorial Manager is a live production system. Reading needs no care. **Saving a draft,
> approving, removing and declining are outward-facing**: `save-draft` creates a draft on the
> journal (editors do not see it), `approve` sends the manuscript to the editorial office,
> `remove-draft` deletes for good, `decline` tells the editor at once. None can be undone. The CLI
> refuses each without `--yes`.

## Install

```bash
pip install git+https://github.com/monperrus/agentic-editorialmanager
```

Not on PyPI: it depends on [agentic-orcid](https://github.com/monperrus/agentic-orcid) from its git
repository.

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

Every command takes `-j JOURNAL` (default `$EM_JOURNAL`) and `--json` for machine output.

Author:

```bash
export EM_JOURNAL=emse                           # or -j emse on each command
agentic-editorialmanager submissions -v          # your manuscripts, status, decision; -v adds the folder
agentic-editorialmanager submissions --folder "Submissions Being Processed"
agentic-editorialmanager save-draft kit.toml          # lists the actions, sends nothing
agentic-editorialmanager save-draft kit.toml --yes    # creates the draft, builds the PDF
agentic-editorialmanager approve EMSE-S-26-01234 --yes       # submits, after viewing the PDF
agentic-editorialmanager remove-draft 12048 --yes            # docid from `submissions`
```

Reviewer:

```bash
agentic-editorialmanager menu -j cose
agentic-editorialmanager invitations -j cose -v  # -v adds authors, keywords, classifications
agentic-editorialmanager decline COSE-D-26-01234 -j cose --reason "Out of my area; try Dr. X."   # says what it would do
agentic-editorialmanager decline COSE-D-26-01234 -j cose --reason "..." --yes                     # sends
```

A kit is a TOML file; paths are relative to it. Unknown keys are refused:

```toml
journal = "emse"                          # optional: used when -j and EM_JOURNAL are not given
article_type = "Research Papers"          # as the journal names it
title = "..."
abstract_file = "abstract.txt"            # or abstract = "..."
keywords = ["mining software repositories", "AI agents"]
comments_file = "cover-letter.txt"        # optional: comments to the editorial office
no_funding = true                         # funding sources are not supported yet

[[files]]                                 # in order; `type` is the journal's item type label
path = "title-page.pdf"
type = "Title Page containing ALL Author Contact Info"
[[files]]
path = "paper.pdf"
type = "Manuscript"
description = "Main text"                 # optional file description

[[authors]]                               # in order; `me = true` is the submitting account
me = true
[[authors]]
title = "Dr."
first = "Ada"                             # also optional `middle` and `degree`
last = "Lovelace"
email = "ada@example.org"
institution = "KTH Royal Institute of Technology"   # must match one entry of the journal's list
institution_id = "7655"                   # optional Ringgold id, when the name is ambiguous
country = "se"

[answers]                                 # questionnaire: part of the question text, or "Q<n>"
"Does the paper qualify as a journal first submission" = "No"
"Research Square author dashboard" = "I understand"
"Terms and conditions" = true
```

Consents in the questionnaire (terms, data sharing) are only ever answered from `[answers]`; a
required question left out stops `save-draft` before anything is posted on that page. When the journal
stops a submission midway, the draft stays in Incomplete Submissions and the error says how to
finish it in the browser or delete it.

Commands print nothing when there is nothing to report. Exit codes: 0 done, 1 page or server
error, 2 refused (no `--yes`) or usage, 3 sign-in needed.

## Library

```python
from agentic_editorialmanager import EditorialManagerSession

em = EditorialManagerSession("emse")             # signs in with ORCID on Springer journals
for s in em.submissions():                       # author: every Author Main Menu folder
    print(s.ms_number, s.status, s.decision)
res = em.save_draft("kit.toml", say=print)       # outward-facing: creates the draft, builds the PDF
print(res.docid)                                 # em.approve(ms_number) submits, once the PDF is checked

em = EditorialManagerSession("cose")             # identity cookies from the secret store
print(em.reviewer_menu())                        # reviewer: {'new_reviewer_invitations': 2, ...}
for inv in em.invitations():
    print(inv.ms_number, inv.title, inv.invited_on, inv.editor)
em.decline("COSE-D-26-01234", reason="...")      # outward-facing; raises unless the server confirms
```

Every state-changing action is appended to `em_actions.jsonl` in the state directory
(`EM_STATE_DIR`, default `~/.local/state/agentic-editorialmanager`).

## How it works

Identity sign-in:

1. `GET id.editorialmanager.com/api/v1/journal/<journal>/authenticate?newRegistration=false` with
   header `X-Identity-Provider: ELSEVIER` and the identity cookie sets the journal's `EMSessionID`.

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

Submission wizard (all ASP.NET postbacks of the page's form, `SessionThreadIdField` in every URL):

1. `GET submit_manuscript.asp` → `SubSelectArticle.aspx`: `ddlArticleType`, `proceedButton`.
2. `SubAttachFiles.aspx`: each file is a multipart `POST upload.aspx` (`upload_file` plus the
   page's `getPostObject` fields; the first file with `act=9` as the primary file, the next ones
   with `act=1` and their item type); a type is changed with `modifiedSubmissionItemTypes`; Proceed
   is `act=7` with `newLocation`.
3. `SubReviewPrefs.aspx`, `SubAuthorForm.aspx` (questionnaire tables `…_Q<n>_AnswerTbl`, fields
   `…$Q<n>$RSP_<n>`), `SubComments.aspx` (`txtComments`, `persistPageButton`).
4. `SubManuscriptData.aspx`: co-authors through `FormListHandler.ashx` (`LoadItem` of the page's
   new-author template, `SaveItem`, `UpdateItemRanks`), institutions from
   `DataHandlers/InstitutionDataHandler.ashx?st=…`; title, abstract, keywords; `proceedButton`
   builds the PDF. Required answers are checked by the server only here (`hdnErrorMsg`).
5. Approve or remove: `POST process_submission_decision.asp?docid=…&eid=4` (approve) or `eid=23`
   (remove), with the folder page's `csrfToken`.

Reviewer pages:

1. `POST <journal>/Default.aspx` with `__EVENTTARGET=RoleDropdown&RoleDropdown=reviewer` (plus the
   page's view state) switches the session to the reviewer role; without it the reviewer pages
   answer with a "Security Warning" error page.
2. `GET Reviewer_NewInvitations.aspx`: rows are in the third argument of `new fgrid.fg(...)`.
3. Decline: `GET reviewer_decline.asp?docid=…&ms_num=…&msid=…`, then `POST reviewer_decline2.asp`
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
