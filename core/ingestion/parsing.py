"""Turn PDF / DOCX files into page texts. Text-layer documents only."""

import io
import re
import statistics
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path

from core.models import PageText

_DIGITS = re.compile(r"\d+")
_EDGE_NUMBERS = re.compile(r"^[#\s]+|[#\s]+$")  # a page number before or after a running header
PAGES_PER_TASK = 50  # pages one process reads in a go: big enough to pay for opening the file
RUNNING_LINE_EDGE = 3  # lines at a page's top and bottom that may be a running header or footer
# (3: a digital-signature stamp on page 1 pushes the header down to the third line)
RUNNING_LINE_MIN_PAGES = 3
_DOCX_HEADING = re.compile(r"Heading (\d)")

# Rebuilding paragraphs from a PDF page's visual lines (fixed parsing machinery, not tuned per run).
LINE_X_TOLERANCE = 1.5  # points between two characters of one word (Vietnamese accents sit close)
LINE_Y_TOLERANCE = 3  # points of vertical jitter within one line
PARAGRAPH_GAP = 0.5  # a gap this many line heights above the usual spacing starts a paragraph
SHORT_LINE = 0.85  # a line ending before this share of the text width ends its paragraph
HEADING_SIZE = 1.15  # a one-line paragraph set this much larger than the body text is a heading
# A line that opens a unit of structure: an article or division, a numbered item or point, a
# bullet, a quotation. After a finished sentence it starts a new paragraph.
_OPENS_UNIT = re.compile(r"(?:điều|chương|mục|phần|phụ lục)\s+\S|\d+(?:\.\d+)*[.)]\s|[a-zđ][.)]\s|[-•+]\s|[“\"]",
                         re.IGNORECASE)
_ENDS_SENTENCE = (".", ":", ";", "!", "?", "”", "\"")
_HEADING_LABEL = re.compile(r"(?:điều|chương|mục|phần|phụ lục)\s+[\divxlc]+[a-z]?\b", re.IGNORECASE)


class UnsupportedDocumentError(ValueError):
    """The file cannot be ingested: unsupported format, or no extractable text."""


def parse(path: Path, workers: int = 1) -> list[PageText]:
    """Non-empty pages of ``path``: text, one paragraph per line, with markdown tables and headings. ``workers``:
    processes reading the pages of a long PDF at once (1: this process only; never more inside a worker process)."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        pages = _parse_pdf(path, workers)
    elif suffix == ".docx":
        pages = _parse_docx(path)
    else:
        raise UnsupportedDocumentError(f"{path.name}: unsupported format {suffix!r} (PDF and DOCX only)")

    # NFC: Word and some PDFs store "ệ" as "e" + combining marks, which queries never do.
    pages = [PageText(p.page, unicodedata.normalize("NFC", p.text)) for p in pages if p.text.strip()]
    if not pages:
        raise UnsupportedDocumentError(f"{path.name}: no text layer found (scanned document?)")
    return pages


def _parse_pdf(path: Path, workers: int = 1) -> list[PageText]:
    """Two passes: each page's tables and visual lines, then, with the running headers and
    footers known from all pages, the lines rebuilt into paragraphs. The first pass, nearly all
    the time, reads each page on its own, so ranges of pages go to ``workers`` processes."""
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        n_pages = len(pdf.pages)
    ranges = [(start, min(start + PAGES_PER_TASK, n_pages)) for start in range(0, n_pages, PAGES_PER_TASK)]
    if workers > 1 and len(ranges) > 1:
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(min(workers, len(ranges))) as pool:
            parts = list(pool.map(_pdf_pages_content, [path] * len(ranges), ranges))
    else:
        parts = [_pdf_pages_content(path, r) for r in ranges]
    pages = [page for part in parts for page in part]
    running = _running_lines([[line["text"] for line in lines] for _, lines in pages])
    texts = []
    for (tables, lines), drop in zip(pages, running):
        blocks = tables + _paragraphs([line for i, line in enumerate(lines) if i not in drop])
        texts.append("\n\n".join(text for _, text in sorted(blocks, key=lambda b: b[0]) if text.strip()))
    return [PageText(page=n, text=t) for n, t in enumerate(texts, start=1)]


def _pdf_pages_content(path: Path, pages: tuple[int, int]) -> list[tuple[list[tuple[float, str]], list[dict]]]:
    """The first pass over pages ``start``..``end`` (0-based, end excluded); runs in a worker process."""
    import pdfplumber

    found = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages[pages[0]:pages[1]]:
            found.append(_pdf_page_content(page))
            page.close()  # pdfplumber caches every page's objects; a long PDF would fill memory
    return found


def _pdf_page_content(page) -> tuple[list[tuple[float, str]], list[dict]]:
    """(top, markdown) of each ruled table, and the visual lines outside them, each with its
    text, position and median font size."""
    tables = [(t.bbox, rows) for t in page.find_tables() if _is_table(rows := t.extract())]
    boxes = [bbox for bbox, _ in tables]
    text_page = page.filter(lambda obj: not _inside(obj, boxes)) if boxes else page
    lines = [{"text": line["text"], "x0": line["x0"], "x1": line["x1"], "top": line["top"], "bottom": line["bottom"],
              "size": statistics.median(c["size"] for c in line["chars"]), "chars": len(line["chars"]),
              "bold": sum("bold" in c["fontname"].lower() for c in line["chars"]) > len(line["chars"]) / 2}
             for line in text_page.extract_text_lines(x_tolerance=LINE_X_TOLERANCE, y_tolerance=LINE_Y_TOLERANCE,
                                                      return_chars=True)]
    return [(bbox[1], _markdown_table(rows)) for bbox, rows in tables], lines


def _is_table(rows: list[list[str | None]]) -> bool:
    """Most rows hold text in two cells or more. A border around a page or a boxed heading
    also makes a "table", but one whose rows hold their text in a single cell."""
    multi = sum(sum(bool((cell or "").strip()) for cell in row) >= 2 for row in rows)
    return multi >= 2 and multi >= len(rows) / 2


def _inside(obj: dict, boxes: list[tuple]) -> bool:
    x, y = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
    return any(x0 <= x <= x1 and top <= y <= bottom for x0, top, x1, bottom in boxes)


def _paragraphs(lines: list[dict]) -> list[tuple[float, str]]:
    """(top, text) of each paragraph rebuilt from a page's visual lines. A new paragraph starts
    after a clear vertical gap, after a line that stops short of the right margin, where bold
    text turns regular or back, or where a line opens an article, item or quotation right after
    a finished sentence, an upper-case title or a labelled heading ("Điều 30. Đăng ký …" then
    "1. Doanh nghiệp …"). A one-line paragraph set clearly larger than the body text becomes a
    markdown heading."""
    if not lines:
        return []
    body_size = statistics.median(s for line in lines for s in [line["size"]] * line["chars"])
    height = statistics.median(line["bottom"] - line["top"] for line in lines)
    gaps = [b["top"] - a["bottom"] for a, b in zip(lines, lines[1:]) if b["top"] > a["bottom"]]
    usual_gap = min(statistics.median(gaps), height) if gaps else 0  # a page of a few lines has no usual spacing
    left, right = min(line["x0"] for line in lines), max(line["x1"] for line in lines)

    def starts_paragraph(first: dict, prev: dict, line: dict) -> bool:
        gap = line["top"] - prev["bottom"]
        finished = (prev["text"].rstrip().endswith(_ENDS_SENTENCE) or prev["text"].isupper()
                    or bool(_HEADING_LABEL.match(first["text"])))  # a heading's name ends before its first item
        return (gap > usual_gap + PARAGRAPH_GAP * height or gap < -height  # a gap, or a jump to a new column
                or prev["x1"] < left + SHORT_LINE * (right - left)
                or prev["bold"] != line["bold"]  # a bold heading and its regular body text
                or bool(_OPENS_UNIT.match(line["text"])) and finished)

    paragraphs, current = [], [lines[0]]
    for prev, line in zip(lines, lines[1:]):
        if starts_paragraph(current[0], prev, line):
            paragraphs.append(current)
            current = []
        current.append(line)
    paragraphs.append(current)

    out = []
    for para in paragraphs:
        text = " ".join(line["text"].strip() for line in para)
        if len(para) == 1 and para[0]["size"] >= HEADING_SIZE * body_size:
            text = f"# {text}"
        out.append((para[0]["top"], text))
    return out


def _running_lines(pages: list[list[str]]) -> list[set[int]]:
    """Per page, the indices of its running header and footer lines ("CÔNG BÁO/Số 713 + 714/Ngày
    24-7-2020", page numbers): lines at the page's top or bottom edge whose text, digits aside,
    comes back on at least half the pages, and on 3 or more. Once the pages are joined they would
    land inside an article. Lines seen once are never dropped (a layout model's header detection
    also dropped a signer's name, form titles and a row of a list that sat near the edge)."""
    edges = [_edge_lines(lines) for lines in pages]
    counts = Counter(key for page_edges in edges for key in set(page_edges.values()))
    running = {key for key, n in counts.items() if n >= max(RUNNING_LINE_MIN_PAGES, len(pages) / 2)}
    return [{i for i, key in page_edges.items() if key in running} for page_edges in edges]


def _edge_lines(lines: list[str]) -> dict[int, str]:
    """Index → comparable text of the first and last ``RUNNING_LINE_EDGE`` lines of a page:
    digits masked and a page number at either end left out, so "3 CÔNG BÁO/Số 713 + 714" on an
    odd page and "CÔNG BÁO/Số 713 + 714 4" on an even one read the same."""
    edge = range(len(lines)) if len(lines) <= 2 * RUNNING_LINE_EDGE else \
        [*range(RUNNING_LINE_EDGE), *range(len(lines) - RUNNING_LINE_EDGE, len(lines))]
    return {i: _EDGE_NUMBERS.sub("", _DIGITS.sub("#", lines[i].strip())) for i in edge}


def _parse_docx(path: Path) -> list[PageText]:
    import docx
    from docx.table import Table

    blocks = []
    for item in docx.Document(_docx_source(path)).iter_inner_content():
        if isinstance(item, Table):
            blocks.append(_markdown_table([[cell.text for cell in row.cells] for row in item.rows]))
        elif item.text.strip():
            blocks.append(_docx_heading_prefix(item.style.name if item.style else "") + item.text)
    return [PageText(page=None, text="\n\n".join(blocks))]


def _docx_heading_prefix(style: str) -> str:
    """Word's outline styles as markdown headings ("Heading 2" → "## "), so the chunker
    sees the document's outline; Word names the styles in English whatever the UI language."""
    if style == "Title":
        return "# "
    match = _DOCX_HEADING.fullmatch(style)
    return "#" * int(match.group(1)) + " " if match else ""


def _docx_source(path: Path) -> str | io.BytesIO:
    """The file, or an in-memory copy with '/' in its part names when the archive uses '\\'
    (digitally signed DOCX from government portals do). Windows Python reads such names as
    '/', Linux does not, and python-docx then misses parts such as docProps/app.xml."""
    with zipfile.ZipFile(path) as archive:
        if not any("\\" in info.filename for info in archive.infolist()):
            return str(path)
        fixed = io.BytesIO()
        with zipfile.ZipFile(fixed, "w", zipfile.ZIP_DEFLATED) as out:
            for info in archive.infolist():
                out.writestr(info.filename.replace("\\", "/"), archive.read(info))
    fixed.seek(0)
    return fixed


def _markdown_table(rows: list[list[str | None]]) -> str:
    """Rows as a markdown table, each cell on one line (a wrapped cell's lines joined)."""
    rows = [[" ".join((cell or "").split()) for cell in row] for row in rows if any(c and c.strip() for c in row)]
    if not rows:
        return ""
    lines = ["| " + " | ".join(row) + " |" for row in rows]
    lines.insert(1, "|" + " --- |" * len(rows[0]))
    return "\n".join(lines)
