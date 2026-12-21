"""Shared ASP.NET form plumbing: read a page's form, post it back, read what the server said.

Editorial Manager pages are classic ASP.NET WebForms: one `<form>` per page carrying hidden state
(`__VIEWSTATE`, `SessionThreadIdField`, ...); a button press is a postback of the whole form with
`__EVENTTARGET` set to the button's id. Reviewer and author code both go through `Form`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from html import unescape
from urllib.parse import urljoin

from bs4 import BeautifulSoup


def page_title(html: str) -> str:
    m = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
    return " ".join(unescape(m.group(1)).split()) if m else ""


def parse_form(html: str, name: str) -> tuple[str, dict[str, str]]:
    """(action, fields) of the form `name`: the values a browser would submit untouched."""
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


@dataclass
class Form:
    """A form of a fetched page, ready to post back to where the browser would."""

    name: str
    page_url: str
    action: str = ""
    fields: dict[str, str] = field(default_factory=dict)

    @classmethod
    def of(cls, html: str, name: str, page_url: str) -> Form:
        action, fields = parse_form(html, name)
        return cls(name, page_url, action, fields)

    @property
    def url(self) -> str:
        return urljoin(self.page_url, self.action) if self.action else self.page_url

    def postback(self, target: str = "", argument: str = "", **values: str) -> dict[str, str]:
        """The fields to send for a press on control `target` (`__EVENTTARGET`), with `values` set."""
        data = dict(self.fields)
        if target:
            data.update({"__EVENTTARGET": target, "__EVENTARGUMENT": argument})
        data.update(values)
        return data


def hidden_error(html: str) -> str:
    """Text of the page's `hdnErrorMsg` (where wizard pages put what blocks them), "" if none."""
    m = re.search(r'id="hdnErrorMsg"[^>]*value="([^"]*)"', html) or re.search(
        r'value="([^"]*)"[^>]*id="hdnErrorMsg"', html)
    if not m:
        return ""
    return " ".join(BeautifulSoup(unescape(m.group(1)), "html.parser").get_text(" ").split())


def csrf_token(html: str) -> str:
    m = re.search(r'<input[^>]*(?:name|id)="csrfToken"[^>]*value="([^"]*)"', html) or re.search(
        r'<input[^>]*value="([^"]*)"[^>]*(?:name|id)="csrfToken"', html)
    return m.group(1) if m else ""


def js_object(html: str, marker: str) -> dict:
    """The JSON object literal that follows `marker` in the page's scripts."""
    i = html.find(marker)
    if i < 0:
        raise ValueError(f"{marker!r} not in page {page_title(html)!r}")
    obj, _ = json.JSONDecoder().raw_decode(html[i + len(marker):].lstrip())
    return obj


def js_int(html: str, pattern: str) -> int:
    """First integer captured by `pattern` (a regex with one group) in the page."""
    m = re.search(pattern, html)
    if not m:
        raise ValueError(f"{pattern!r} not in page {page_title(html)!r}")
    return int(m.group(1))
