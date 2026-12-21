"""Save a new manuscript as a draft (author), from a kit file, up to "Build PDF for Approval".

The wizard is driven over HTTP the way the browser drives it (protocol read from a live run):

1. `submit_manuscript.asp` → `SubSelectArticle.aspx?SessionThreadIdField=<thread>`: article type,
   postback `proceedButton`. The draft exists from here (its docID is in the next page's script).
2. `SubAttachFiles.aspx`: each file is a multipart POST to `upload.aspx` (the first one as the
   "primary file", typed afterwards); types change through `modifiedSubmissionItemTypes`;
   Proceed is `upload.aspx` with `act=7`, then the next page.
3. `SubReviewPrefs.aspx` (suggested reviewers: none), `SubAuthorForm.aspx` (questionnaire,
   answered from the kit by question text), `SubComments.aspx` (cover letter).
4. `SubManuscriptData.aspx`: co-authors through `FormListHandler.ashx` (JSON), title, abstract,
   keywords, funding; `proceedButton` builds the PDF. The server checks required answers only
   here, and says what is missing in `hdnErrorMsg`.

Nothing here approves the submission: the PDF waits for the author's approval
(`approve`, a separate, outward-facing step).

Kit (TOML), paths relative to the kit file::

    article_type = "Research Papers"
    title = "..."
    abstract_file = "abstract.txt"          # or abstract = "..."
    keywords = ["a", "b"]
    comments_file = "cover-letter.txt"      # optional; or comments = "..."
    no_funding = true                       # funding sources are not supported yet
    [[files]]
    path = "paper.pdf"
    type = "Manuscript"                     # item type label, as the journal names it
    [[authors]]                             # in order; the submitting account is `me = true`
    me = true
    [[authors]]
    title = "Dr."
    first = "Ada"
    last = "Lovelace"
    email = "ada@example.org"
    institution = "KTH Royal Institute of Technology"   # matched in the journal's list
    country = "se"
    [answers]                               # question text (a distinctive part, or "Q<n>") = answer
    "journal first submission" = "No"
    "Terms and conditions" = true           # consents only ever come from here
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, dataclass, field
from html import unescape
from pathlib import Path
from urllib.parse import quote, urljoin
from typing import TYPE_CHECKING, Any

from bs4 import BeautifulSoup

from ._forms import Form, csrf_token, hidden_error, js_int, js_object, page_title

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

if TYPE_CHECKING:
    from ._session import EditorialManagerSession

PRIMARY_TYPE = "999999999"  # "Choose": the type of a file uploaded as the primary file


class KitError(ValueError):
    """The kit is incomplete or does not fit the journal; nothing more was sent."""


class DraftError(RuntimeError):
    """The journal stopped the submission; the draft stays in Incomplete Submissions."""

    def __init__(self, message: str, docid: int | None = None):
        super().__init__(message)
        self.docid = docid


# ---- kit ------------------------------------------------------------------------------------------
@dataclass
class KitFile:
    path: Path
    type: str
    description: str = ""


@dataclass
class KitAuthor:
    me: bool = False
    title: str = ""
    first: str = ""
    middle: str = ""
    last: str = ""
    degree: str = ""
    email: str = ""
    institution: str = ""
    institution_id: str = ""   # Ringgold id, when the name alone is ambiguous
    country: str = ""

    @property
    def name(self) -> str:
        return "me" if self.me else " ".join(p for p in (self.first, self.middle, self.last) if p)


@dataclass
class Kit:
    article_type: str
    title: str
    abstract: str
    keywords: list[str]
    files: list[KitFile]
    authors: list[KitAuthor] = field(default_factory=list)
    answers: dict[str, Any] = field(default_factory=dict)
    comments: str = ""
    no_funding: bool = False
    journal: str = ""

    def problems(self) -> list[str]:
        """What is wrong with the kit before anything is sent."""
        out = []
        for name in ("article_type", "title", "abstract"):
            if not str(getattr(self, name)).strip():
                out.append(f"{name} is missing")
        if not self.files:
            out.append("no [[files]]")
        out += [f"file not found: {f.path}" for f in self.files if not f.path.is_file()]
        out += [f"file {f.path.name}: no type" for f in self.files if not f.type]
        if len({f.path.name for f in self.files}) != len(self.files):
            out.append("two files have the same name (the journal refuses duplicates)")
        if self.authors and sum(a.me for a in self.authors) != 1:
            out.append("exactly one of [[authors]] must be `me = true` (the submitting account)")
        for a in self.authors:
            if a.me:
                continue
            missing = [k for k in ("title", "first", "last", "email", "institution", "country") if not getattr(a, k)]
            if missing:
                out.append(f"author {a.name or '?'}: missing {', '.join(missing)}")
        if not self.no_funding:
            out.append("funding sources are not supported yet: set `no_funding = true`, or add them in the browser")
        return out


def load_kit(path: str | Path) -> Kit:
    """Read a kit file (TOML); `*_file` keys are read relative to it."""
    p = Path(path)
    d = tomllib.loads(p.read_text())
    base = p.parent

    def text(key: str) -> str:
        if d.get(f"{key}_file"):
            return (base / d[f"{key}_file"]).read_text().strip()
        return str(d.get(key, "")).strip()

    known = {"article_type", "title", "abstract", "abstract_file", "keywords", "comments", "comments_file",
             "files", "authors", "answers", "no_funding", "journal"}
    unknown = sorted(set(d) - known)
    if unknown:
        raise KitError(f"unknown kit keys: {', '.join(unknown)}")
    kw = d.get("keywords", [])
    return Kit(
        article_type=str(d.get("article_type", "")), title=text("title"), abstract=text("abstract"),
        keywords=[k.strip() for k in (kw.split(";") if isinstance(kw, str) else kw) if k.strip()],
        files=[KitFile(base / f["path"], str(f.get("type", "")), str(f.get("description", ""))) for f in d.get("files", [])],
        authors=[KitAuthor(**a) for a in d.get("authors", [])],
        answers=dict(d.get("answers", {})), comments=text("comments"),
        no_funding=bool(d.get("no_funding", False)), journal=str(d.get("journal", "")),
    )


def plan(kit: Kit) -> list[str]:
    """The actions `save-draft` takes for `kit`, in order (what is shown without --yes)."""
    steps = [f"start a new submission, article type {kit.article_type!r}"]
    steps += [f"attach {f.path.name} as {f.type!r}" + (f" ({f.description})" if f.description else "") for f in kit.files]
    steps.append("no suggested reviewers")
    steps += [f"answer {q!r}: {a!r}" for q, a in kit.answers.items()]
    if kit.comments:
        steps.append(f"comments to the editorial office: {len(kit.comments)} characters")
    steps += [f"add author {a.name} <{a.email}>, {a.institution}, {a.country}" for a in kit.authors if not a.me]
    if kit.authors:
        steps.append("author order: " + ", ".join(a.name for a in kit.authors))
    steps.append(f"title {kit.title!r}; abstract {len(kit.abstract)} characters; keywords {'; '.join(kit.keywords)}")
    if kit.no_funding:
        steps.append("funding: none")
    steps.append("build the PDF for approval (not approved: that is `approve`)")
    return steps


# ---- page readers ----------------------------------------------------------------------------------
def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", unescape(s).lower()).split())


def options(html: str, select_name: str) -> dict[str, str]:
    """{label: value} of a <select>."""
    soup = BeautifulSoup(html, "html.parser")
    sel = soup.find("select", attrs={"name": select_name}) or soup.find("select", id=select_name)
    if sel is None:
        raise ValueError(f"no select {select_name!r} in page {page_title(html)!r}")
    return {" ".join(o.get_text().split()): str(o.get("value", "")) for o in sel.find_all("option")}


def pick(choices: dict[str, str], wanted: str, what: str) -> str:
    """The value of the choice whose label is `wanted` (case and punctuation ignored, then prefix)."""
    w = _norm(wanted)
    exact = [v for k, v in choices.items() if _norm(k) == w]
    if len(exact) == 1:
        return exact[0]
    near = [v for k, v in choices.items() if _norm(k).startswith(w)] if w else []
    if len(near) == 1:
        return near[0]
    raise KitError(f"{what} {wanted!r} is not one of: {', '.join(k for k in choices if k)}")


def item_types(attach_html: str) -> dict[str, str]:
    """{label: id} of the journal's submission item types (Attach Files page)."""
    items = js_object(attach_html, "submissionItems = ")
    return {" ".join(v["Description"].split()).rstrip("."): str(v["ID"]) for v in items.values()}


@dataclass
class Question:
    number: int
    text: str
    required: bool
    kind: str                        # textarea, select, radio, checkbox
    name: str                        # form field name
    choices: dict[str, str] = field(default_factory=dict)   # label -> value (select, radio)

    def as_dict(self) -> dict:
        return asdict(self)


def parse_questionnaire(html: str) -> list[Question]:
    """Questions of an Additional Information page (tables `..._Q<n>_AnswerTbl`)."""
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for tbl in soup.find_all("table", id=re.compile(r"_Q\d+_AnswerTbl$")):
        n = int(re.search(r"_Q(\d+)_AnswerTbl$", tbl["id"]).group(1))
        first = tbl.find("tr")
        text = " ".join(first.get_text(" ").split()) if first else ""
        required = "Answer Required" in tbl.get_text(" ")
        fields = [el for el in tbl.find_all(["input", "select", "textarea"])
                  if re.search(rf"\$Q{n}\$RSP_", el.get("name") or "")]
        if not fields:
            continue
        el = fields[0]
        kind = el.name if el.name != "input" else el.get("type", "text")
        choices: dict[str, str] = {}
        if el.name == "select":
            choices = {" ".join(o.get_text().split()): str(o.get("value", "")) for o in el.find_all("option")}
        elif kind == "radio":
            for r in fields:
                lab = tbl.find("label", attrs={"for": str(r.get("id", ""))})
                value = str(r.get("value", ""))
                choices[" ".join((lab.get_text(" ") if lab else value).split())] = value
        choices = {k: v for k, v in choices.items() if v not in ("", "0")}  # "Please select a response"
        out.append(Question(n, text, required, str(kind), str(el["name"]), choices))
    return out


def match_question(questions: list[Question], key: str) -> list[Question]:
    """Questions `key` designates: `Q<n>` by number, else by text (those starting with it first)."""
    m = re.fullmatch(r"\s*[Qq](\d+)\s*", key)
    if m:
        return [q for q in questions if q.number == int(m.group(1))]
    k = _norm(key)
    starts = [q for q in questions if _norm(q.text).startswith(k)]
    return starts if len(starts) == 1 else [q for q in questions if k in _norm(q.text)]


def answer(questions: list[Question], answers: dict[str, Any], check_required: bool = True) -> dict[str, str]:
    """Form values for the kit's `answers`; raises KitError on an unmatched or missing answer.

    `check_required=False` lets required questions go unanswered (the journal then refuses the
    PDF build): for testing the wizard on a throwaway draft without giving consents."""
    values: dict[str, str] = {}
    answered: set[int] = set()
    problems = []
    for key, val in answers.items():
        hits = match_question(questions, key)
        if len(hits) != 1:
            problems.append(f"answer {key!r} matches {len(hits)} questions" + (
                "" if hits else f"; the questions are: {' | '.join(q.text[:80] for q in questions)}"))
            continue
        q = hits[0]
        answered.add(q.number)
        if q.kind == "checkbox":
            if val is True or _norm(str(val)) in ("yes", "true", "agree", "i agree"):
                values[q.name] = "on"
            continue
        if q.kind in ("select", "radio"):
            try:
                values[q.name] = pick(q.choices, str(val), f"answer to {key!r}")
            except KitError as e:
                problems.append(str(e))
            continue
        values[q.name] = str(val)
    missing = [q for q in questions if check_required and q.required and q.number not in answered]
    problems += [f"required question not answered: {q.text[:160]!r}" for q in missing]
    if problems:
        raise KitError("; ".join(problems))
    return values


def attached_files(html: str) -> dict[str, str]:
    """{file name: selected item type id} of the Attach Files inventory (`tr.submissionItemRow`)."""
    out = {}
    for row in BeautifulSoup(html, "html.parser").select("tr.submissionItemRow"):
        name = row.select_one(".fileNameCell")
        sel = row.find("select", id=re.compile(r"^fileType_\d+$"))
        opt = sel.find("option", selected=True) if sel else None
        if name:
            out[" ".join(name.get_text().split())] = str(opt.get("value", "")) if opt else ""
    return out


def folder_row_links(html: str) -> dict[int, list[str]]:
    """{docid: [javascript hrefs of its action links]} of an author folder page."""
    out: dict[int, list[str]] = {}
    for m in re.finditer(r'<tr id=["\']?row\d+["\']?>(.*?)</tr>', html, re.S):
        row = m.group(1)
        d = re.search(r'id="score(\d+)"|<a name="(\d+)"|viewAuthorPDFs\((\d+)', row)
        if d:
            docid = int(next(g for g in d.groups() if g))
            out[docid] = [unescape(h) for h in re.findall(r'href="(javascript:[^"]*)"', row)]
    return out


def decision_link(links: list[str], eid: int) -> str:
    """The `process_submission_decision.asp?...eid=<eid>...` URL among a row's action links."""
    for h in links:
        m = re.search(r"'(process_submission_decision\.asp\?[^']*)'", h)
        if m and re.search(rf"[?&]eid={eid}(&|$)", m.group(1)):
            return m.group(1)
    return ""


# ---- the wizard ----------------------------------------------------------------------------------
@dataclass
class DraftResult:
    docid: int
    title: str
    status: str = "Building PDF"
    log: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


class DraftBuilder:
    """One run of the submission wizard for `kit` on the session's journal."""

    def __init__(self, em: EditorialManagerSession, kit: Kit, say=None, check_required: bool = True):
        self.em, self.kit, self.check_required = em, kit, check_required
        self.say = say or (lambda msg: None)
        self.docid: int | None = None
        self.thread = ""
        self.log: list[str] = []

    def _step(self, msg: str) -> None:
        self.log.append(msg)
        self.say(msg)

    def page(self, name: str) -> tuple[str, str]:
        return self.em._page(f"{name}?SessionThreadIdField={self.thread}")

    def fail(self, msg: str) -> DraftError:
        return DraftError(msg, self.docid)

    def run(self) -> DraftResult:
        problems = self.kit.problems()
        if problems:
            raise KitError("; ".join(problems))
        self.em.ensure_role("author")
        self.select_article_type()
        self.attach_files()
        self.review_preferences()
        self.additional_information()
        self.comments()
        self.manuscript_data()
        return DraftResult(self.docid or 0, self.kit.title, log=self.log)

    def select_article_type(self) -> None:
        url, html = self.em._page("submit_manuscript.asp", referer="AuthorMainMenu.aspx")
        m = re.search(r"SessionThreadIdField=([\w-]+)", url)
        if not m or "SubSelectArticle" not in url:
            raise self.fail(f"Submit New Manuscript led to {page_title(html)!r}, not the article type page")
        self.thread = m.group(1)
        value = pick(options(html, "ddlArticleType"), self.kit.article_type, "article type")
        url, html = self.em._submit(Form.of(html, "form1", url), "proceedButton", ddlArticleType=value)
        if "SubAttachFiles" not in url:
            raise self.fail(f"article type not accepted: page {page_title(html)!r}")
        self.docid = js_int(html, r"postData\.docID\s*=\s*(\d+)")
        self.attach_url, self.attach_html = url, html
        self._step(f"draft {self.docid}: article type {self.kit.article_type}")

    def _upload_fields(self, act: int, type_id: str, description: str = "", **extra: str) -> dict[str, str]:
        d = {"useDynamicUpload": "true", "scheme": "1", "file_type_id": type_id, "fid": type_id,
             "file_desc": description, "ufile_desc": description, "arXivUpload": "0", "arXivUploadFile": "",
             "updateOnly": "0", "delMethod": "elec", "docID": str(self.docid), "docRevision": "0",
             "useShortInterface": "0", "isEdit": "0", "SessionThreadIdField": self.thread, "PMImposeOrder": "true",
             "bUpdateFileOrder": "1", "act": str(act), "modifiedSubmissionItemTypes": "{}",
             "modifiedSubmissionItemOrders": "{}", "modifiedSubmissionDescriptions": "{}"}
        d.update(extra)
        return d

    @staticmethod
    def _multipart(data: dict[str, str], file: Path) -> Any:
        """The multipart body blueimp sends: the form fields, then the file as `upload_file`."""
        from curl_cffi import CurlMime

        mp = CurlMime()
        for k, v in data.items():
            mp.addpart(name=k, data=v.encode())
        mp.addpart(name="upload_file", filename=file.name, local_path=str(file),
                   content_type="application/pdf" if file.suffix.lower() == ".pdf" else "application/octet-stream")
        return mp

    def _upload_post(self, data: dict[str, str], file: Path | None = None) -> dict:
        headers = {"Referer": self.attach_url, "X-Requested-With": "XMLHttpRequest"}
        if file is None:
            r = self.em.http.post(self.em.url("upload.aspx"), data=data, headers=headers)
        else:
            r = self.em.http.post(self.em.url("upload.aspx"), multipart=self._multipart(data, file), headers=headers)
        try:
            return json.loads(r.text)
        except ValueError:
            raise self.fail(f"upload.aspx answered HTTP {r.status_code}, not JSON") from None

    def attach_files(self) -> None:
        types = item_types(self.attach_html)
        for i, f in enumerate(self.kit.files):
            type_id = pick(types, f.type, f"item type of {f.path.name}")
            first = i == 0
            data = self._upload_fields(9 if first else 1, PRIMARY_TYPE if first else type_id, f.description,
                                       multipleFilesUpload="false")
            res = self._upload_post(data, f.path)
            infos = res.get("UploadFileInfoList") or []
            items = [it for info in infos for it in info.get("SubmissionItems") or []]
            errors = [e for info in infos for e in info.get("SubmissionItemErrors") or []]
            if errors or len(items) != 1:
                raise self.fail(f"upload of {f.path.name} refused: {errors or res}")
            ident = items[0]["Identity"]
            if str(items[0].get("SubmissionItemType")) != type_id:
                upd = self._upload_fields(1, type_id, updateOnly="1", orderChanged="0",
                                          modifiedSubmissionItemTypes=json.dumps({f"fileId_{ident}": type_id}))
                self._upload_post(upd)
            self._step(f"attached {f.path.name} as {f.type}")
        url, html = self.page("SubAttachFiles.aspx")
        attached = attached_files(html)
        missing = [f.path.name for f in self.kit.files if f.path.name not in attached]
        if missing:
            raise self.fail(f"files missing after upload: {', '.join(missing)}")
        untyped = [name for name, t in attached.items() if t in ("", PRIMARY_TYPE)]
        if untyped:
            raise self.fail(f"no item type on {', '.join(untyped)}")
        form = Form.of(html, "form1", url)
        proceed = form.fields.get("proceedurl", "")
        self._upload_post(self._upload_fields(7, "0", newLocation=proceed,
                                              hasSubmissionItemTypes=form.fields.get("hdnHasSubmissionFileItemTypes", "True")))

    def review_preferences(self) -> None:
        url, html = self.page("SubReviewPrefs.aspx")
        self.em._submit(Form.of(html, "form1", url), "proceedButton")
        self._step("suggested reviewers: none")

    def additional_information(self) -> None:
        url, html = self.page("SubAuthorForm.aspx")
        values = answer(parse_questionnaire(html), self.kit.answers, self.check_required)
        url, html = self.em._submit(Form.of(html, "form1", url), "proceedButton", **values)
        self._step(f"questionnaire: {len(values)} answers")

    def comments(self) -> None:
        if not self.kit.comments:
            return
        url, html = self.page("SubComments.aspx")
        self.em._submit(Form.of(html, "manu", url), "persistPageButton", txtComments=self.kit.comments)
        _, html = self.page("SubComments.aspx")
        if self.kit.comments[:40] not in unescape(html):
            raise self.fail("comments were not saved")
        self._step("comments saved")

    def _authors(self, html: str) -> None:
        cfg = js_object(html, "new FormListViewModel('FLAuthors', ")

        def call(action: str, **data: str) -> dict:
            u = urljoin(self.em.url(""), cfg["HandlerPath"]) + (
                f"?ControllerInitParameters={cfg['ControllerInitParameters']}&action={action}")
            r = self.em.http.post(u, data=data, headers={"Referer": self.em.url("SubManuscriptData.aspx"),
                                                         "X-Requested-With": "XMLHttpRequest"})
            res = json.loads(r.text)
            if res.get("Result") != 0:
                raise self.fail(f"authors: {action} failed: {res.get('FailMessage') or res.get('Exception')}")
            return res

        tools = json.dumps(cfg["Tools"])
        items = cfg["ListItemResultCollection"]
        me = next(it["ListItemData"]["IdentityValue"] for it in items
                  if it["ListItemType"] == 0 and it["ListItemData"].get("IsCurrentOperator"))
        template = next(it["ListItemData"]["IdentityValue"] for it in items
                        if it["ListItemType"] == 1 and not it.get("IsAlternateItem"))
        new_settings = json.dumps(dict(cfg["FormSettings"]["LoadSettings"], FormMode=1, IsNewItem=True, ListItemType=1))
        order = []
        for a in self.kit.authors:
            if a.me:
                order.append(me)
                continue
            inst = self.institution(a)
            data = call("LoadItem", identityValue=template, loadSettings=new_settings, tools=tools)["ListItemData"]
            data["AuthorFieldValues"].update({
                "7": a.title, "1": a.first, "2": a.middle, "3": a.last, "5": a.degree, "6": a.email,
                "10": inst["Name"], "32": str(inst["RinggoldId"]).split("-")[0], "43": inst.get("Isni") or "",
                "44": inst.get("RoR") or "", "15": a.country.lower()})
            saved = call("SaveItem", listItemData=json.dumps(data), loadSettings=new_settings, tools=tools)
            order.append(saved["ListItemData"]["IdentityValue"])
            self._step(f"author {a.name} added ({inst['Name']})")
        call("UpdateItemRanks", identityValueListStr=json.dumps(",".join(order)))
        self._step("author order set")

    def institution(self, a: KitAuthor) -> dict:
        r = self.em.http.post(self.em.url(f"DataHandlers/InstitutionDataHandler.ashx?st={quote(a.institution)}"),
                              headers={"Referer": self.em.url("SubManuscriptData.aspx"), "X-Requested-With": "XMLHttpRequest"})
        found = (json.loads(r.text).get("Response") or {}).get("Institutions") or []
        if a.institution_id:
            hits = [i for i in found if str(i["RinggoldId"]).split("-")[0] == a.institution_id]
        else:
            w = _norm(a.institution)
            hits = [i for i in found if w in (_norm(i["Name"]), *(_norm(p) for p in i["Name"].split(":")))]
        if len(hits) != 1:
            names = "; ".join(f"{i['Name']} (institution_id {str(i['RinggoldId']).split('-')[0]})" for i in found[:8])
            raise self.fail(f"institution {a.institution!r} of {a.name}: {len(hits)} matches; candidates: {names or 'none'}")
        return hits[0]

    def manuscript_data(self) -> None:
        url, html = self.page("SubManuscriptData.aspx")
        if self.kit.authors:
            self._authors(html)
            url, html = self.page("SubManuscriptData.aspx")
        values = {"txtFullTitle": self.kit.title, "fullTitleHtml": f"<p>{_html(self.kit.title)}</p>",
                  "txtAbstract": self.kit.abstract, "abstractHtml": "".join(f"<p>{_html(p)}</p>" for p in self.kit.abstract.split("\n\n")),
                  "txtKeywords": "; ".join(self.kit.keywords)}
        if self.kit.no_funding:
            values["FundingInfoNotAvailable"] = "on"
        url, html = self.em._submit(Form.of(html, "form1", url), "proceedButton", **values)
        if "SubManuscriptData" in url:
            raise self.fail(f"the journal did not build the PDF: {hidden_error(html) or page_title(html)}")
        self._step("PDF build requested")


def _html(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def decide(em: EditorialManagerSession, docid: int, eid: int, folders: tuple[str, ...]) -> str:
    """Post the author's decision `eid` (4 approve, 23 remove) on draft `docid`; returns the page title."""
    em.ensure_role("author")
    for name, f in em.author_menu().items():
        if name not in folders or not f["count"] or not f["url"]:
            continue
        url, html = em._page(f["url"], referer="AuthorMainMenu.aspx")
        link = decision_link(folder_row_links(html).get(docid, []), eid)
        if link:
            r = em.http.post(em.url(link), data={"csrfToken": csrf_token(html)}, headers={"Referer": url})
            return page_title(em._check(r))
    raise KeyError(f"no submission {docid} with that action in {', '.join(folders)}")
