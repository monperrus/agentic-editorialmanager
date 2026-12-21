"""Pure parsers for Editorial Manager pages: no network, testable on fixtures."""

from __future__ import annotations

import json
import re
import warnings
from dataclasses import asdict, dataclass, field
from html import unescape
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup


@dataclass
class Invitation:
    """One row of the reviewer's "New Reviewer Invitations" grid."""

    ms_number: str
    title: str = ""
    article_type: str = ""
    status: str = ""
    status_date: str = ""
    invited_on: str = ""
    days_outstanding: str = ""
    editor: str = ""
    corresponding_author: str = ""
    other_authors: str = ""
    keywords: str = ""
    classifications: str = ""
    docid: str = ""
    rev: str = ""
    msid: str = ""
    decline_url: str = ""
    extra: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


# grid column unique name -> Invitation attribute
_COLUMN_FIELDS = {
    "ManuscriptNumber": "ms_number",
    "ArticleType": "article_type",
    "ArticleTitle": "title",
    "StatusDate": "status_date",
    "CurrentStatus": "status",
    "DateReviewerInvited": "invited_on",
    "DaysInviteOutstanding": "days_outstanding",
    "EditorsName": "editor",
    "CorrespondingAuthor": "corresponding_author",
    "OtherAuthors": "other_authors",
    "Keywords": "keywords",
    "Classifications": "classifications",
}


def page_title(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    return " ".join(soup.title.get_text().split()) if soup.title else ""


def _grid_objects(html: str) -> tuple[dict, dict]:
    """Return (settings, rows) of the first `new fgrid.fg(...)` call in the page.

    The grid page carries its first rows inline: the constructor's arguments are a settings
    object, a text-resources object and a rows object with `NonfixedMarkUp`, `FixedMarkUp`
    and `ActionLinkLookupCollection`.
    """
    m = re.search(r"new fgrid\.fg\(\s*'[^']*'\s*,", html)
    if not m:
        raise ValueError("no fgrid grid in page")
    dec = json.JSONDecoder()
    pos = m.end()
    objs: list[dict] = []
    while len(objs) < 3:
        i = html.find("{", pos)
        if i < 0:
            break
        obj, end = dec.raw_decode(html, i)
        objs.append(obj)
        pos = end
    settings = objs[0] if objs else {}
    rows = next((o for o in objs if "NonfixedMarkUp" in o), {})
    return settings, rows


def _text(fragment: str) -> str:
    text = BeautifulSoup(fragment, "html.parser").get_text(" ")
    return " ".join(unescape(text).replace("\xa0", " ").split())


def _cell_texts(row_html: str) -> list[str]:
    """Cell texts of one grid row; `<br>`-separated items (authors, keywords) joined by "; ".

    The grid leaves `<td>` unclosed, so the row is split on the tag.
    """
    cells = []
    for piece in row_html.split("<td")[1:]:
        inner = piece[piece.find(">") + 1:]
        items = [_text(part) for part in re.split(r"<br\s*/?>", inner, flags=re.I)]
        cells.append("; ".join(i for i in items if i))
    return cells


def _split_rows(markup: str, prefix: str) -> dict[str, str]:
    """Map row index -> row html for rows whose id is `<prefix><index>`."""
    out = {}
    parts = re.split(r"(<tr[^>]*\bid='" + prefix + r"(\d+)'[^>]*>)", markup)
    # parts: [before, tr_tag, idx, body, tr_tag, idx, body, ...]
    for k in range(1, len(parts) - 2, 3):
        out[parts[k + 1]] = parts[k + 2]
    return out


def parse_invitations(html: str) -> list[Invitation]:
    """Parse Reviewer_NewInvitations.aspx into invitations."""
    if "fgrid.fg(" not in html:
        raise ValueError(f"not an invitations grid page: {page_title(html)!r}")
    settings, rows = _grid_objects(html)
    if not rows or not rows.get("NonfixedMarkUp"):
        return []
    columns = [c["UN"] for c in settings.get("GridSettings", {}).get("C", [])
               if not c.get("F") and c.get("UN") != "_RC_"]
    lookups = rows.get("ActionLinkLookupCollection") or rows.get("LookupCollection") or []
    data_rows = _split_rows(rows["NonfixedMarkUp"], "nfr")
    action_rows = _split_rows(rows.get("FixedMarkUp", ""), "fr")
    result = []
    for idx, row_html in data_rows.items():
        cells = _cell_texts(row_html)
        inv = Invitation(ms_number="")
        for name, value in zip(columns, cells):
            attr = _COLUMN_FIELDS.get(name)
            if attr:
                setattr(inv, attr, value)
            else:
                inv.extra[name] = value
        i = int(idx)
        if i < len(lookups):
            lk = lookups[i]
            inv.ms_number = inv.ms_number or str(lk.get("MN", ""))
            inv.docid, inv.rev, inv.msid = str(lk.get("DOCID", "")), str(lk.get("REV", "")), lk.get("MSID", "")
        m = re.search(r"href=(reviewer_decline\.asp\?[^\s>\"']+)", unescape(action_rows.get(idx, "")))
        if m:
            inv.decline_url = m.group(1)
        result.append(inv)
    total = int(rows.get("TotalRecords") or 0)
    if total > len(result):
        warnings.warn(f"grid holds {total} invitations, only the first {len(result)} are parsed", stacklevel=2)
    return result


def parse_reviewer_menu(html: str) -> dict[str, int]:
    """Counts of the Reviewer Main Menu (reviewers.asp), keyed by a slug of each entry."""
    soup = BeautifulSoup(html, "html.parser")
    counts = {}
    for p in soup.select("p.content"):
        span = p.find("span", class_="count")
        if not span:
            continue
        label = " ".join(p.get_text(" ").replace("\xa0", " ").split())
        label = re.sub(r"\(\d+\)\s*$", "", label).strip()
        key = re.sub(r"[^a-z]+", "_", label.lower()).strip("_")
        counts[key] = int(re.sub(r"\D", "", span.get_text()) or 0)
    return counts


def parse_form(html: str, name: str) -> tuple[str, dict[str, str]]:
    """(action, fields) of the form `name`, with hidden/text inputs and textareas."""
    soup = BeautifulSoup(html, "html.parser")
    form = soup.find("form", attrs={"name": name})
    if form is None:
        raise ValueError(f"no form {name!r} in page {page_title(html)!r}")
    fields: dict[str, str] = {}
    for el in form.find_all(["input", "textarea", "select"]):
        n = el.get("name")
        if not n or el.get("type") in ("submit", "button", "image", "reset"):
            continue
        if el.name == "textarea":
            fields[n] = el.get_text()
        elif el.name == "select":
            opt = el.find("option", selected=True) or el.find("option")
            fields[n] = opt.get("value", "") if opt else ""
        elif el.get("type") in ("checkbox", "radio"):
            if el.has_attr("checked"):
                fields[n] = el.get("value", "on")
        else:
            fields[n] = el.get("value", "")
    return form.get("action", ""), fields


def parse_decline_confirmation(html: str, ms_number: str) -> bool:
    """True when reviewer_decline2.asp confirms the decline of `ms_number`."""
    text = " ".join(BeautifulSoup(html, "html.parser").get_text(" ").split())
    return "Decline Review Confirmation" in text and ms_number in text and "decline" in text.lower()


def decline_params(decline_url: str) -> dict[str, str]:
    """Query parameters of a `reviewer_decline.asp?...` link."""
    return {k: v[0] for k, v in parse_qs(urlsplit(decline_url).query).items()}


# ---- author -------------------------------------------------------------------------------------
@dataclass
class Submission:
    """One row of an author folder (e.g. "Submissions Being Processed")."""

    ms_number: str
    title: str = ""
    submitted_on: str = ""
    status_date: str = ""
    status: str = ""
    decided_on: str = ""
    decision: str = ""
    docid: str = ""
    folder: str = ""
    actions: list[str] = field(default_factory=list)
    extra: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


def parse_author_menu(html: str) -> dict[str, dict]:
    """Author Main Menu folders: {name: {"count": n, "url": page or ""}} (no link when empty)."""
    folders: dict[str, dict] = {}
    for m in re.finditer(r'<(a|span)\b([^>]*)>([^<]+)</\1>\s*<span class="count">[^(<]*\((\d+)\)', html):
        href = re.search(r'href="([^"]*)"', m.group(2))
        name = " ".join(unescape(m.group(3)).split())
        folders[name] = {"count": int(m.group(4)), "url": unescape(href.group(1)) if href else ""}
    return folders


_FOLDER_COLUMNS = {
    "Manuscript Number": "ms_number",
    "Title": "title",
    "Initial Date Submitted": "submitted_on",
    "Status Date": "status_date",
    "Current Status": "status",
    "Date Final Disposition Set": "decided_on",
    "Final Disposition": "decision",
}


def _cell_text(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def parse_author_folder(html: str, folder: str = "") -> list[Submission]:
    """Rows of an author folder page (`auth_pendSubmissions.asp`, ...), columns read by header name."""
    table = html[html.find('id="datatable"'):]
    head = table[: table.find("</tr>")]
    headers = [_cell_text(h) for h in re.findall(r"<th\b[^>]*>(.*?)</th>", head, re.S)]
    out: list[Submission] = []
    for m in re.finditer(r'<tr id=["\']?row\d+["\']?>(.*?)</tr>', html, re.S):
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", m.group(1), re.S)
        if len(cells) < 2:
            continue
        sub = Submission(ms_number="", folder=folder)
        for name, cell in zip(headers, cells):
            attr = _FOLDER_COLUMNS.get(name)
            if attr:
                setattr(sub, attr, _cell_text(cell))
            elif name != "Action":
                sub.extra[name] = _cell_text(cell)
        doc = re.search(r"viewAuthorPDFs\((\d+)", cells[0])
        sub.docid = doc.group(1) if doc else ""
        sub.actions = [a for a in (_cell_text(x) for x in re.findall(r"<a\b[^>]*>(.*?)</a>", cells[0], re.S)) if a]
        if sub.ms_number:
            out.append(sub)
    return out
