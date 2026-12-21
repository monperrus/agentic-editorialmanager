"""The submission wizard against a stub journal that plays EM's protocol on hand-written pages."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from agentic_editorialmanager import Cookie, EditorialManagerSession
from agentic_editorialmanager._draft import (
    KitError,
    DraftBuilder,
    DraftError,
    answer,
    load_kit,
    parse_questionnaire,
    plan,
)

FIX = Path(__file__).parent / "fixtures" / "draft"
BASE = "https://www.editorialmanager.com/demo/"


@dataclass
class R:
    url: str
    text: str = ""
    status_code: int = 200


@dataclass
class Journal:
    """Stub EM journal: serves the wizard pages and records what the client sent."""

    build_error: str = ""
    institutions: list = field(default_factory=lambda: [
        {"Id": "7655-KTH Royal Institute of Technology", "Name": "KTH Royal Institute of Technology",
         "Isni": "0000000121581", "RoR": None, "RinggoldId": "7655-KTH Royal Institute of Technology"},
        {"Id": "1-KTH Something Else", "Name": "KTH Something Else", "Isni": None, "RoR": None, "RinggoldId": "1-x"}])
    files: dict = field(default_factory=dict)      # Identity -> [name, type]
    posts: list = field(default_factory=list)
    authors: list = field(default_factory=lambda: ["me-1"])
    saved_authors: dict = field(default_factory=dict)
    comments: str = ""
    cookies: object = None

    def page(self, name: str) -> str:
        return (FIX / name).read_text()

    def get(self, url, headers=None):
        p = url.replace(BASE, "").split("?")[0]
        if p == "submit_manuscript.asp":
            return R(BASE + "SubSelectArticle.aspx?parentDocID=0&SessionThreadIdField=t-1", self.page("select.html"))
        if p == "SubAttachFiles.aspx":
            rows = "".join(f"<tr class='submissionItemRow' id='fileRow_{i}' data-id='{i}'><td><select id='fileType_{i}' "
                           f"name='fileType_{i}'><option value='0'>a</option><option selected  value='{t}'>x</option></select></td>"
                           f"<td class='fileNameCell'>{n}</td></tr>" for i, (n, t) in self.files.items())
            return R(url, self.page("attach.html").replace("{ROWS}", rows))
        if p == "SubReviewPrefs.aspx":
            return R(url, self.page("prefs.html"))
        if p == "SubAuthorForm.aspx":
            return R(url, self.page("authorform.html"))
        if p == "SubComments.aspx":
            return R(url, self.page("comments.html").replace("{COMMENTS}", self.comments))
        if p == "SubManuscriptData.aspx":
            return R(url, self.page("msdata.html").replace("{ERROR}", ""))
        if p == "AuthorMainMenu.aspx":
            return R(url, '<a href="auth_incSubmissions.asp?currentPage=1">Incomplete Submissions</a>'
                          '<span class="count"> (1)</span>')
        if p == "auth_incSubmissions.asp":
            return R(url, self.page("incomplete.html"))
        return R(url.replace(p, "login.ashx"), "<title>Login</title>")

    def post(self, url, data=None, multipart=None, headers=None):
        p = url.replace(BASE, "").split("?")[0]
        if multipart is not None:
            data, fname = multipart
        self.posts.append((p, dict(data or {})))
        if p == "SubSelectArticle.aspx":
            assert data["__EVENTTARGET"] == "proceedButton"
            return R(BASE + "SubAttachFiles.aspx?SessionThreadIdField=t-1", self.page("attach.html"))
        if p == "upload.aspx":
            if multipart is not None:
                ident = 500 + len(self.files)
                typ = "999999999" if data["act"] == "9" else data["file_type_id"]
                self.files[ident] = [fname, typ]
                return R(url, json.dumps({"UploadFileInfoList": [{"SubmissionItems": [
                    {"Identity": ident, "SubmissionItemType": int(typ), "Filename": fname}], "SubmissionItemErrors": []}]}))
            for k, v in json.loads(data["modifiedSubmissionItemTypes"]).items():
                self.files[int(k.split("_")[1])][1] = v
            return R(url, '{"UploadFileInfoList":[],"NewSubmissionItemsOrder":null}')
        if p in ("SubReviewPrefs.aspx", "SubAuthorForm.aspx"):
            return R(url, "<html><title>next</title></html>")
        if p == "SubComments.aspx":
            self.comments = data["txtComments"]
            return R(url, self.page("comments.html").replace("{COMMENTS}", self.comments))
        if p == "DataHandlers/InstitutionDataHandler.ashx":
            return R(url, json.dumps({"Response": {"Institutions": self.institutions}}))
        if p == "FormListHandler.ashx":
            action = url.split("action=")[1]
            if action == "LoadItem":
                assert data["identityValue"] == "tmpl-1"
                return R(url, json.dumps({"Result": 0, "ListItemData": {"IdentityValue": "tmpl-1", "AuthorFieldValues": {}}}))
            if action == "SaveItem":
                d = json.loads(data["listItemData"])
                new = f"au-{len(self.authors)}"
                self.authors.append(new)
                self.saved_authors[new] = d["AuthorFieldValues"]
                return R(url, json.dumps({"Result": 0, "ListItemData": {"IdentityValue": new}}))
            if action == "UpdateItemRanks":
                self.authors = json.loads(data["identityValueListStr"]).split(",")
                return R(url, '{"Result":0}')
        if p == "SubManuscriptData.aspx":
            if self.build_error:
                return R(url, self.page("msdata.html").replace("{ERROR}", self.build_error))
            return R(BASE + "auth_waitingApproval.asp", "<title>Submissions Waiting for Author's Approval</title>")
        if p == "process_submission_decision.asp":
            return R(url, "<title>Author's Decision</title>")
        raise AssertionError(f"unexpected POST {p}")


KIT = '''
article_type = "Research Papers"
title = "A Study & More"
abstract = "First paragraph.\\n\\nSecond."
keywords = ["agents", "mining"]
comments = "Dear editor, please consider this."
no_funding = true
[[files]]
path = "tp.pdf"
type = "Title Page containing ALL Author Contact Info"
[[files]]
path = "paper.pdf"
type = "Manuscript"
[[authors]]
title = "Dr."
first = "Ada"
last = "Lovelace"
email = "ada@example.org"
institution = "KTH Royal Institute of Technology"
country = "SE"
[[authors]]
me = true
[answers]
"Does the paper qualify as a journal first" = "No"
"Partner author dashboard" = "I understand"
Q36 = true
'''


@pytest.fixture
def kit(tmp_path):
    (tmp_path / "tp.pdf").write_bytes(b"%PDF-1.4 tp")
    (tmp_path / "paper.pdf").write_bytes(b"%PDF-1.4 paper")
    (tmp_path / "kit.toml").write_text(KIT)
    return load_kit(tmp_path / "kit.toml")


@pytest.fixture
def em(tmp_path, monkeypatch):
    monkeypatch.setenv("EM_STATE_DIR", str(tmp_path / "state"))
    s = EditorialManagerSession("demo", cookies=[Cookie("x", "y", "id.editorialmanager.com", "/", 4102444800)])
    s._authenticated, s._role = True, "author"
    s.http = Journal()
    monkeypatch.setattr(DraftBuilder, "_multipart", staticmethod(lambda data, file: (data, file.name)))
    return s


def test_kit_and_plan(kit):
    assert kit.problems() == []
    assert kit.abstract == "First paragraph.\n\nSecond." and kit.keywords == ["agents", "mining"]
    steps = plan(kit)
    assert steps[0] == "start a new submission, article type 'Research Papers'"
    assert "attach paper.pdf as 'Manuscript'" in steps
    assert "author order: Ada Lovelace, me" in steps
    assert steps[-1].startswith("build the PDF for approval")


def test_kit_problems(tmp_path):
    (tmp_path / "k.toml").write_text('article_type = "X"\ntitle = "T"\n[[files]]\npath = "nope.pdf"\ntype = "Manuscript"\n'
                                     '[[authors]]\nfirst = "A"\n')
    probs = load_kit(tmp_path / "k.toml").problems()
    assert "abstract is missing" in probs and any("file not found" in p for p in probs)
    assert any("me = true" in p for p in probs) and any("missing title" in p for p in probs)
    assert any("no_funding" in p for p in probs)
    (tmp_path / "u.toml").write_text('titel = "typo"\n')
    with pytest.raises(KitError, match="unknown kit keys: titel"):
        load_kit(tmp_path / "u.toml")


def test_questionnaire():
    qs = parse_questionnaire((FIX / "authorform.html").read_text())
    assert [(q.number, q.kind, q.required) for q in qs] == [
        (8, "textarea", False), (10, "select", True), (27, "radio", True), (36, "checkbox", True)]
    assert qs[2].choices == {"I understand that my data will be shared.": "36"}   # placeholder dropped
    assert answer(qs, {"journal first": "No", "Q27": "I understand", "Terms and conditions": True}) == {
        "QR2_1$Q10$RSP_10": "2", "QR2_1$Q27$RSP_27": "36", "QR2_1$Q36$RSP_36$0": "on"}
    with pytest.raises(KitError, match="required question not answered: 'Terms and conditions"):
        answer(qs, {"journal first": "No", "Q27": "I understand"})       # consents are never defaulted
    with pytest.raises(KitError, match="'Maybe' is not one of: Yes, No"):
        answer(qs, {"journal first": "Maybe", "Q27": "I understand", "Q36": True})
    with pytest.raises(KitError, match="matches 0 questions"):
        answer(qs, {"color of the sky": "blue", "journal first": "No", "Q27": "I understand", "Q36": True})


def test_save_draft_flow(em, kit):
    res = em.save_draft(kit)
    j = em.http
    assert res.docid == 777
    assert j.posts[0][1]["ddlArticleType"] == "9"
    assert {n: t for n, t in j.files.values()} == {"tp.pdf": "11", "paper.pdf": "6"}   # primary file retyped
    uploads = [d for p, d in j.posts if p == "upload.aspx" and "act" in d]
    assert uploads[0]["act"] == "9" and uploads[1]["act"] == "1" and uploads[-1]["act"] == "7"
    assert uploads[0]["docID"] == "777" and uploads[0]["SessionThreadIdField"] == "t-1"
    q = next(d for p, d in j.posts if p == "SubAuthorForm.aspx")
    assert q["QR2_1$Q36$RSP_36$0"] == "on" and q["QR2_1$Q10$RSP_10"] == "2"
    assert j.comments == "Dear editor, please consider this."
    ada = j.saved_authors["au-1"]
    assert (ada["1"], ada["3"], ada["6"], ada["32"], ada["15"]) == ("Ada", "Lovelace", "ada@example.org", "7655", "se")
    assert j.authors == ["au-1", "me-1"]
    build = [d for p, d in j.posts if p == "SubManuscriptData.aspx"][-1]
    assert build["__EVENTTARGET"] == "proceedButton" and build["FundingInfoNotAvailable"] == "on"
    assert build["txtFullTitle"] == "A Study & More" and build["fullTitleHtml"] == "<p>A Study &amp; More</p>"
    assert build["abstractHtml"] == "<p>First paragraph.</p><p>Second.</p>" and build["txtKeywords"] == "agents; mining"
    assert not any(p == "process_submission_decision.asp" for p, _ in j.posts)   # never approves


def test_build_refused_keeps_draft(em, kit):
    em.http.build_error = "Required information is missing from the &lt;a href=&quot;#&quot;&gt;Additional Information&lt;/a&gt; step."
    with pytest.raises(DraftError, match="did not build the PDF: Required information is missing from the "
                                          "Additional Information step") as e:
        em.save_draft(kit)
    assert e.value.docid == 777


def test_ambiguous_institution(em, kit):
    kit.authors[0].institution = "KTH"
    with pytest.raises(DraftError, match="institution 'KTH' of Ada Lovelace: 0 matches; candidates: KTH Royal"):
        em.save_draft(kit)
    kit.authors[0].institution_id = "7655"
    em.http = type(em.http)()
    assert em.save_draft(kit).docid == 777


def test_remove_draft(em):
    assert em.remove_draft(777) == "Submission 777 removed (Author's Decision)."
    p, data = em.http.posts[-1]
    assert p == "process_submission_decision.asp" and data == {"csrfToken": "tok-9"}
    with pytest.raises(KeyError, match="no submission 778"):
        em.remove_draft(778)


def test_untyped_file_stops(em, kit, monkeypatch):
    j = em.http
    real = j.post

    def no_retype(url, data=None, multipart=None, headers=None):   # the journal ignores the type change
        if multipart is None and data and data.get("updateOnly") == "1":
            return R(url, '{"UploadFileInfoList":[]}')
        return real(url, data=data, multipart=multipart, headers=headers)

    monkeypatch.setattr(j, "post", no_retype)
    with pytest.raises(DraftError, match="no item type on tp.pdf") as e:
        em.save_draft(kit)
    assert e.value.docid == 777
