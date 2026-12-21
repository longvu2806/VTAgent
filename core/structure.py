"""Document metadata read from a document's opening lines with fixed patterns, no model
(SDD 5.4, FR-13): the number ("Số: 389/2026/NĐ-CP") and the title ("NGHỊ ĐỊNH" + its name)
that Vietnamese legal documents and contracts print above their first "Căn cứ" or Điều, or for
any other document its first display heading."""

from __future__ import annotations

import re
import unicodedata
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.models import PageText

# Document types whose name line follows the type line ("LUẬT" / "GIAO THÔNG ĐƯỜNG BỘ").
DOCUMENT_TYPES = ("luật", "bộ luật", "pháp lệnh", "nghị quyết", "nghị định", "quyết định", "thông tư",
                  "thông tư liên tịch", "chỉ thị", "hợp đồng")
_NUMBER = re.compile(r"\bsố\s*:\s*(\d[\w.\-]*/[\w./\-]*\w)", re.IGNORECASE)  # "Luật số: 24/2026/QH16"
_STOP = re.compile(r"(căn cứ|theo đề nghị|điều\s+\d|chương\s+[ivxlc\d]|phần\s+[ivxlc\d])", re.IGNORECASE)
OPENING_LINES = 40  # the title block of every test document ends well before this line
MAX_NAME_LINES = 6
# Upper-case opening lines that name the state or the issuer, not the document.
_NOT_A_TITLE = re.compile(r"(cộng hòa xã hội|độc lập|quốc hội|chính phủ|ủy ban|hội đồng|bộ |sở |tổng công ty|tập đoàn|"
                          r"công ty|ngân hàng|trường |cục |văn phòng|bên )", re.IGNORECASE)
_MD_HEADING = re.compile(r"#{1,2}\s+(.*\S)")
UPPER_SHARE = 0.8  # of a title line's letters: "HỢP ĐỒNG THUÊ BAO PHẦN MỀM (SaaS)" is one too


def extract_metadata(pages: list[PageText]) -> tuple[str, str]:
    """(title, number) of the document; an empty string for what its opening does not show.
    The title is the type and the name in sentence case: "Luật sửa đổi, bổ sung … luật đầu tư"."""
    lines = _opening_lines(pages)
    number = next((m.group(1) for line in lines if (m := _NUMBER.search(line))), "")
    for i, line in enumerate(lines):
        if line.lower() in DOCUMENT_TYPES:
            name = []
            for next_line in lines[i + 1 : i + 1 + MAX_NAME_LINES]:
                if _STOP.match(next_line) or next_line.lower() in DOCUMENT_TYPES:
                    break
                name.append(next_line)
            title = _sentence_case(" ".join([line, *name]))
            if name and not name[0].isupper():  # "NGHỊ ĐỊNH" / "Quy định về …" → "Nghị định quy định về …"
                cut = len(_sentence_case(line)) + 1
                title = title[:cut] + title[cut : cut + 1].lower() + title[cut + 1 :]
            return title, number
    return _display_heading(pages, lines), number


def _display_heading(pages: list[PageText], lines: list[str]) -> str:
    """The title of a document without a bare type line ("HỢP ĐỒNG THUÊ VĂN PHÒNG", "QUY CHẾ …"):
    its first upper-case line of two words or more with the upper-case lines it wraps onto, else
    its first markdown heading, else empty. Reading stops where the body starts."""
    found: list[str] = []
    for line in lines:
        if _STOP.match(line):
            break
        if _mostly_upper(line) and len(line.split()) > 1 and ":" not in line and not _NOT_A_TITLE.match(line):
            found.append(line)
            if len(found) == MAX_NAME_LINES:
                break
        elif found:
            break
    if not found:
        raw = (line for page in pages for line in page.text.splitlines()[:OPENING_LINES])
        heading = next((m.group(1) for line in raw if (m := _MD_HEADING.match(line.strip()))), "")
        found = [" ".join(re.sub(r"[*_#]", " ", heading).split())]
    return _sentence_case(" ".join(found))


def _mostly_upper(line: str) -> bool:
    letters = [c for c in line if c.isalpha()]
    return bool(letters) and sum(c.isupper() for c in letters) >= UPPER_SHARE * len(letters)


def document_label(title: str, number: str) -> str:
    """How a source names its document: "Luật giao thông đường bộ (23/2008/QH12)"."""
    if title and number:
        return f"{title} ({number})"
    return title or number


def _opening_lines(pages: list[PageText]) -> list[str]:
    """The first non-empty lines, without markdown, each table cell a line of its own."""
    lines = []
    for page in pages:
        for raw in page.text.splitlines():
            for cell in raw.split("|"):
                text = unicodedata.normalize("NFC", " ".join(re.sub(r"[*_#]", " ", cell).split()))
                if text and not set(text) <= set("-: "):  # skip markdown table rules
                    lines.append(text)
            if len(lines) >= OPENING_LINES:
                return lines
    return lines


def _sentence_case(text: str) -> str:
    """Upper-case title lines lowered; the first letter capitalised."""
    words = [w.lower() if w.isupper() else w for w in text.split()]
    title = " ".join(words)
    return title[:1].upper() + title[1:]
