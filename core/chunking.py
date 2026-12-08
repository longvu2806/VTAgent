"""Chunking. R0: fixed-size token windows (SAD Table 6.5). R1: parent–child chunks along
the document's outline (SAD 6.2): Phần / Chương / Điều / Khoản / Điểm in legal texts, and the
numbered or markdown headings of any other document."""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from observability import log

if TYPE_CHECKING:
    from tokenizers import Tokenizer

    from core.models import PageText

SECTION_SEP = " › "  # "Điều 8. Các hành vi bị nghiêm cấm › Khoản 8"


@dataclass(frozen=True)
class Piece:
    """A chunk before it gets ids. Pieces with the same ``parent_key`` share one parent."""

    text: str
    page: int | None
    section: str = ""
    parent_key: str | None = None
    parent_text: str = ""
    parent_section: str = ""  # the section the parent covers: ``section`` without the item


@dataclass(frozen=True)
class _Heading:
    start: int
    rank: int  # outline level: a smaller rank is an outer level
    title: str
    end: int  # end of its line
    division: bool = False  # a Phần, Chương or Mục: groups the articles below, holds no text itself


@dataclass(frozen=True)
class _Block:
    """A leaf section of the outline: where its span starts (a folded ancestor heading's line,
    or its own), its own heading line, and the titles from the outermost heading down."""

    start: int
    heading: int
    path: list[str]


def split_fixed(text: str, tokenizer: Tokenizer, chunk_size: int, overlap: int) -> list[str]:
    """Split ``text`` into windows of ``chunk_size`` tokens, consecutive windows sharing
    ``overlap`` tokens. Chunks are slices of the original text, so citations quote the
    source verbatim."""
    if not 0 <= overlap < chunk_size:
        raise ValueError(f"need 0 <= overlap < chunk_size, got {overlap=} {chunk_size=}")

    offsets = tokenizer.encode(text, add_special_tokens=False).offsets
    step = chunk_size - overlap
    chunks = []
    for start in range(0, len(offsets), step):
        window = offsets[start : start + chunk_size]
        chunks.append(text[window[0][0] : window[-1][1]].strip())
        if start + chunk_size >= len(offsets):
            break
    return chunks


def split_pages_fixed(pages: list[PageText], tokenizer: Tokenizer, chunk_size: int, overlap: int) -> list[Piece]:
    """R0: fixed windows per page, so every chunk cites exactly one page."""
    return [Piece(text, page.page) for page in pages for text in split_fixed(page.text, tokenizer, chunk_size, overlap)]


# Structure patterns of SAD Table 6.2, matched on a line stripped of markdown and lower-cased.
# Widened for contracts: "ĐIỀU 5:", "Điều 5 – …", "**Điều 88** . **…**", clauses "5.1.", points "a.".
_ARTICLE = re.compile(r"(?:điều\s+\d+[a-z]?|phụ lục(?:\s+(?:số\s+)?[\divxlc]+)?)\s*(?:[.:–-](?!\d)|$)")
_DIVISION = re.compile(r"(phần|chương|tiểu mục|mục)\s+(?:thứ\s+\w+|[ivxlc]+|\d+)\b")
_DIVISION_ONLY = re.compile(_DIVISION.pattern + r"[.:]?")  # "CHƯƠNG I", its name on the next line
# Labelled headings of Vietnamese documents (laws, decrees, regulations, charters, contracts),
# outermost first. A Phụ lục stands beside the body, not inside its last Chương, and may have
# parts of its own (a form's "Phần 1. Thông tin chung").
_LABEL_RANK = {"phụ lục": 0, "phần": 1, "chương": 2, "mục": 3, "tiểu mục": 4, "điều": 5}
# Numbered headings of any document, matched on the line without markdown, case kept.
_ROMAN = re.compile(r"([IVXLC]+)\.\s+(\S.*)")
_LETTER = re.compile(r"([A-Z])\.\s+(\S.*)")
_DECIMAL = re.compile(r"(\d+(?:\.\d+)+)\.?\s+(\S.*)|(\d+)\.\s+(\S.*)")  # "1.2 …", "1.2. …", "1. …"
_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
HEADING_MAX_CHARS = 90  # a longer line is a sentence, not a title
DIVISION_NAME_MAX_CHARS = 250  # a Chương's upper-case name may wrap over several lines
MIN_NUMBERED_HEADINGS = 3  # fewer, and numbered lines are list items
_CLAUSE = re.compile(r"(\d+(?:\.\d+)*)\.\s")
# The number a header keeps whole: "Khoản 7, 8", "ĐIỀU 1: ", "2.1 ", "IV ".
_SECTION_NUMBER = re.compile(r"(?:(?:phần|chương|tiểu mục|mục|điều|khoản|phụ lục)\s+)?"
                             r"(?:\d+(?:\.\d+)*|[IVXLC]+)\b(?:,\s*\d+(?:\.\d+)*)*[.:]?\s*", re.IGNORECASE)
_POINT = re.compile(r"[a-zđ][.)]\s")
_PARAGRAPH = re.compile(r"\n\s*\n")
_SENTENCE = re.compile(r"(?<=[.;!?])\s+")
_PAGE_NUMBER = re.compile(r"\n[ \t]*\d{1,4}[ \t]*$")  # page-number line closing a page
_SPACE = re.compile(r"\s*")


def split_structured(pages: list[PageText], tokenizer: Tokenizer, child_min: int, child_max: int,
                     parent_max: int, fallback_max: int) -> list[Piece]:
    """R1 parent–child chunks (SAD 6.2), for any document with an outline.

    Pages are joined first, so a section may run across pages; each child cites the page it
    starts on. The outline is read from the headings (see ``_Doc.headings``); each leaf
    section is a parent and each numbered item in it a child (in laws, a Khoản of a Điều),
    the lead-in before the first item joining the first child. A heading followed directly
    by a deeper one (a Chương, its name, then Điều 1) opens the deeper one's block.
    Children under ``child_min`` tokens merge with the next one;
    children over ``child_max`` are split at Điểm, then paragraph, then sentence boundaries
    (one sentence overlap). A section over ``parent_max`` tokens is cut into consecutive,
    non-overlapping groups of its children, each group a parent — SAD says a window around
    the child; fixed groups never repeat text, so parents dedupe cleanly. Text before the
    first heading (parties, preamble) is one more block. A chunk's section is its heading
    path, e.g. "Chương II › Điều 8. … › Khoản 3" or "2. Kết quả › 2.1 Doanh thu › 3".

    Without any heading the document is split at paragraphs and sentences into chunks of
    ``fallback_max`` tokens, without parents (SAD 6.2 fallback; one sentence overlap
    instead of 50 tokens)."""
    doc = _Doc(pages, tokenizer)
    blocks = doc.blocks()
    if not blocks:
        log.warning("no headings found; falling back to paragraph chunks of %d tokens", fallback_max)
        spans = doc.fit((0, len(doc.text)), fallback_max, [doc.md_headings, doc.paragraphs, doc.sentences])
        return [Piece(doc.slice(s), doc.page_at(s[0])) for s in spans if doc.slice(s)]

    item = "Khoản {}" if doc.has_articles else "{}"  # numbered items of a Điều are its Khoản
    pieces = []
    bounds = [b.start for b in blocks] + [len(doc.text)]
    if bounds[0] > 0:  # preamble
        pieces += doc.block_pieces((0, bounds[0]), _Block(0, 0, []), item, child_min, child_max, parent_max)
    for block, end in zip(blocks, bounds[1:]):
        pieces += doc.block_pieces((block.start, end), block, item, child_min, child_max, parent_max)
    return pieces


class _Doc:
    """The joined text of a document, its lines and token offsets."""

    def __init__(self, pages: list[PageText], tokenizer: Tokenizer):
        texts, self.page_starts, self.page_numbers = [], [], []
        offset = 0
        for page in pages:
            text = _PAGE_NUMBER.sub("", page.text.rstrip())
            self.page_starts.append(offset)
            self.page_numbers.append(page.page)
            texts.append(text)
            offset += len(text) + 2
        self.text = "\n\n".join(texts)
        self.lines = [(m.start(), _clean(m.group())) for m in re.finditer(r"(?m)^.*$", self.text)]
        self.quoted = self._quoted_lines()
        self.token_starts = [o[0] for o in tokenizer.encode(self.text, add_special_tokens=False).offsets]

    def _quoted_lines(self) -> set[int]:
        """Starts of the lines inside a multi-line “…” block: text an amending law quotes from
        another document, which opens no Điều, Khoản or Điểm of this one (SDD 5.4, FR-12).
        A block that never closes, or runs into the next opening quote, quotes one line only."""
        quoted, i = set(), 0
        while i < len(self.lines):
            clean = self.lines[i][1]
            if clean.startswith("“") and "”" not in clean[1:]:
                for j in range(i + 1, len(self.lines)):
                    if self.lines[j][1].startswith("“"):
                        break
                    if "”" in self.lines[j][1]:
                        quoted.update(s for s, _ in self.lines[i + 1 : j + 1])
                        i = j
                        break
            i += 1
        return quoted

    # --- basics ---

    def count(self, start: int, end: int) -> int:
        return bisect_left(self.token_starts, end) - bisect_left(self.token_starts, start)

    def slice(self, span: tuple[int, int]) -> str:
        return self.text[span[0] : span[1]].strip()

    def page_at(self, start: int) -> int | None:
        visible = _SPACE.match(self.text, start).end()
        return self.page_numbers[bisect_right(self.page_starts, visible) - 1]

    # --- structure ---

    def line_end(self, start: int) -> int:
        end = self.text.find("\n", start)
        return len(self.text) if end == -1 else end

    def blocks(self) -> list[_Block]:
        """The leaf sections of the outline, in document order. A heading followed by a deeper
        one opens the deeper one's block when it has no text of its own between them; a Phần,
        Chương or Mục always does (its name may run over several lines)."""
        headings = self.headings()
        blocks, stack, fold_start = [], [], None
        for i, h in enumerate(headings):
            while stack and stack[-1].rank >= h.rank:
                stack.pop()
            stack.append(h)
            following = headings[i + 1] if i + 1 < len(headings) else None
            if following and following.rank > h.rank and (h.division or not self.text[h.end : following.start].strip()):
                fold_start = h.start if fold_start is None else fold_start
                continue
            blocks.append(_Block(h.start if fold_start is None else fold_start, h.start, [s.title for s in stack]))
            fold_start = None
        return blocks

    def headings(self) -> list[_Heading]:
        """Every heading, in document order; a smaller rank is an outer level.

        Labelled headings (Phần, Chương, Mục, Điều, Phụ lục) always count. A document with
        Điều numbers its Khoản inside them, so its other numbered lines are items. Otherwise
        numbered headings ("I.", "A.", "1.", "1.2") count when they read as titles and follow
        on in sequence; failing that, markdown headings ("#", "##")."""
        labelled = self._labelled_headings()
        if self.has_articles:
            return labelled
        return sorted(labelled + (self._numbered_headings() or self._markdown_headings()), key=lambda h: h.start)

    @property
    def has_articles(self) -> bool:
        return any(c.startswith("điều") and _ARTICLE.match(c) for s, c in self.lines if s not in self.quoted)

    def _labelled_headings(self) -> list[_Heading]:
        found = []
        for i, (start, clean) in enumerate(self.lines):
            if start in self.quoted:
                continue
            title = _title(self.text[start : self.line_end(start)])
            division = _DIVISION.match(title.lower())
            if _ARTICLE.match(clean):
                rank = _LABEL_RANK["phụ lục" if clean.startswith("phụ lục") else "điều"]
            elif division and _names_a_division(title[division.end() :]):
                rank = _LABEL_RANK[division.group(1)]
            else:
                continue
            if division and _DIVISION_ONLY.fullmatch(title.lower()):  # "CHƯƠNG I", its name on the lines below
                title = f"{title.rstrip('.:')}. {self._name_below(i)}".rstrip(". ")
            found.append(_Heading(start, rank, title, self.line_end(start), division=bool(division)))
        return found

    def _name_below(self, i: int) -> str:
        """The upper-case lines after line ``i``, up to ``DIVISION_NAME_MAX_CHARS``: a
        division's name, which may wrap ("THỦ TỤC CHẤP THUẬN CHỦ TRƯƠNG ĐẦU TƯ, / LỰA CHỌN …")."""
        name = []
        for start, clean in self.lines[i + 1 :]:
            if not clean:
                continue
            line = _title(self.text[start : self.line_end(start)])
            if not line.isupper() or _label(line) or len(" ".join([*name, line])) > DIVISION_NAME_MAX_CHARS:
                break
            name.append(line)
        return " ".join(name)

    def _numbered_headings(self) -> list[_Heading]:
        """Numbered lines that read as titles and continue their sequence: the next number of
        their kind under the same parent number. A kind needs at least two, all of them
        ``MIN_NUMBERED_HEADINGS``, or none count. The first kind to appear is the outermost."""
        found, last, path, kinds = [], {}, {}, {}

        def continues(reading: tuple[str, tuple[int, ...], str]) -> bool:
            kind, number, name = reading
            under_parent = len(number) == 1 or path.get(len(number) - 1, number[:-1]) == number[:-1]
            return _reads_as_title(name) and under_parent and number[-1] == last.get((kind, number[:-1]), 0) + 1

        for start, clean in self.lines:
            if start in self.quoted or not clean:
                continue
            title = _title(self.text[start : self.line_end(start)])
            reading = next(filter(continues, _numbering(title)), None)
            if reading is None:
                continue
            kind, number, _ = reading
            depth = len(number)
            last[(kind, number[:-1])] = number[-1]
            path = {d: p for d, p in path.items() if d < depth} | {depth: number}
            base = kinds.setdefault(kind, 10 * (len(kinds) + 1))
            found.append(_Heading(start, base + depth, title, self.line_end(start)))
        counts = Counter(h.rank for h in found)
        found = [h for h in found if counts[h.rank] >= 2]
        return found if len(found) >= MIN_NUMBERED_HEADINGS else []

    def _markdown_headings(self) -> list[_Heading]:
        found = []
        for start, _ in self.lines:
            line = self.text[start : self.line_end(start)].lstrip()
            level = len(line) - len(line.lstrip("#"))
            title = _title(line)
            if 1 <= level <= 6 and start not in self.quoted and title and _reads_as_title(title):
                found.append(_Heading(start, 100 + level, title, self.line_end(start)))
        return found if len(found) >= MIN_NUMBERED_HEADINGS else []

    def block_pieces(self, span: tuple[int, int], block: _Block, item: str, child_min: int, child_max: int,
                     parent_max: int) -> list[Piece]:
        start, end = span
        title = block.path[-1] if block.path else ""
        clauses = [(s, _CLAUSE.match(c).group(1)) for s, c in self.lines
                   if max(start, block.heading) < s < end and s not in self.quoted and _CLAUSE.match(c)]
        cuts = [s for s, _ in clauses[1:]]  # the lead-in joins the first item
        segments = _merge_small(list(zip([start, *cuts], [*cuts, end])), self.count, child_min)
        children = [c for seg in segments for c in self.fit(seg, child_max, [self.points, self.paragraphs, self.sentences])
                    if self.slice(c)]

        if self.count(start, end) <= parent_max:
            groups = [(children, (start, end))]
        else:
            groups = [(g, (g[0][0], g[-1][1])) for g in _group(children, self.count, parent_max)]

        path = SECTION_SEP.join(block.path)
        pieces = []
        for group, (g_start, g_end) in groups:
            parent = self.slice((g_start, g_end))
            if g_start != start:  # a later group of a long section: repeat the section title
                parent = f"{title}\n\n{parent}"
            for child in group:
                number = _clause_of(child, clauses) if title else None  # a preamble has no items
                section = path if number is None else f"{path}{SECTION_SEP}{item.format(number)}"
                pieces.append(Piece(self.slice(child), self.page_at(child[0]), section, str(g_start), parent, path))
        return pieces

    # --- splitting ---

    def fit(self, span: tuple[int, int], limit: int, finders: list[Callable]) -> list[tuple[int, int]]:
        """``span`` cut into spans of at most ``limit`` tokens, at the first kind of boundary
        ``finders`` find inside it; token windows as the last resort."""
        start, end = span
        if self.count(start, end) <= limit:
            return [span]
        for i, find in enumerate(finders):
            cuts = find(start, end)
            if cuts:
                units = list(zip([start, *cuts], [*cuts, end]))
                return self._pack(units, limit, finders[i + 1 :], overlap=find == self.sentences)
        return self._windows(start, end, limit)

    def _pack(self, units: list[tuple[int, int]], limit: int, finer: list[Callable], overlap: bool) -> list[tuple[int, int]]:
        """Consecutive units packed greedily; with ``overlap`` a new span repeats the last unit."""
        spans, current, last = [], None, None
        for unit in units:
            if self.count(*unit) > limit:
                spans += [current] if current else []
                spans += self.fit(unit, limit, finer)
                current = last = None
            elif current is None:
                current, last = unit, unit
            elif self.count(current[0], unit[1]) <= limit:
                current, last = (current[0], unit[1]), unit
            else:
                spans.append(current)
                repeat = overlap and self.count(last[0], unit[1]) <= limit
                current, last = (last[0] if repeat else unit[0], unit[1]), unit
        return spans + ([current] if current else [])

    def _windows(self, start: int, end: int, limit: int) -> list[tuple[int, int]]:
        first, last = bisect_left(self.token_starts, start), bisect_left(self.token_starts, end)
        cuts = [self.token_starts[i] for i in range(first + limit, last, limit)]
        return list(zip([start, *cuts], [*cuts, end]))

    def points(self, start: int, end: int) -> list[int]:
        return [s for s, c in self.lines if start < s < end and s not in self.quoted and _POINT.match(c)]

    def md_headings(self, start: int, end: int) -> list[int]:
        return [s for s, _ in self.lines if start < s < end and self.text.startswith("#", s)]

    def paragraphs(self, start: int, end: int) -> list[int]:
        return [m.end() for m in _PARAGRAPH.finditer(self.text, start, end) if m.end() < end]

    def sentences(self, start: int, end: int) -> list[int]:
        return [m.end() for m in _SENTENCE.finditer(self.text, start, end) if m.end() < end]


def context_header(title: str, number: str, section: str, count_tokens: Callable[[str], int],
                   max_tokens: int) -> str:
    """R2 contextual header, embedded with the chunk (SDD 5.5):
    "[Luật đầu tư (24/2026/QH16) › Chương I. Quy định chung › Điều 2. Điều khoản thi hành › Khoản 1]".
    Over ``max_tokens`` the longest of the document title and the section names loses its last
    word, in turn, so each keeps its first words; the document number and the heading numbers
    (Chương I, Điều 2, Khoản 1, 2.1) always stay. Empty when there is nothing to name."""
    names = [title.split()] + [_split_heading(p)[1].split() for p in section.split(SECTION_SEP) if section]
    prefixes = [""] + [_split_heading(p)[0] for p in section.split(SECTION_SEP) if section]
    full = [len(n) for n in names]
    least = [1] + [0 if p else 1 for p in prefixes[1:]]  # an unnumbered name keeps a word

    def render() -> str:
        parts = []
        for i, (prefix, words) in enumerate(zip(prefixes, names)):
            part = (prefix + " ".join(words) if words else prefix.rstrip(". :")) + ("…" if len(words) < full[i] else "")
            if i == 0:
                part = f"{part} ({number})" if part and number else part or number
            parts.append(part)
        path = SECTION_SEP.join(p for p in parts if p)
        return f"[{path}]" if path else ""

    header = render()
    while count_tokens(header) > max_tokens:
        longest = max((i for i in range(len(names)) if len(names[i]) > least[i]), key=lambda i: len(names[i]), default=None)
        if longest is None:
            break
        names[longest].pop()
        header = render()
    return header


def _split_heading(part: str) -> tuple[str, str]:
    """A section part as (prefix kept whole, name that may be shortened): "Điều 2. Hiệu lực"
    → ("Điều 2. ", "Hiệu lực"); "2.1 Doanh thu" → ("2.1 ", "Doanh thu"); "Khoản 1" → ("Khoản 1", "")."""
    head, dot, name = part.partition(". ")
    if dot:
        return head + dot, name
    m = _SECTION_NUMBER.match(part)
    return (part[: m.end()], part[m.end() :]) if m else ("", part)


def _clean(line: str) -> str:
    """The line as structure patterns see it: no markdown, lower case."""
    return unicodedata.normalize("NFC", re.sub(r"[*_#]", "", line)).strip().lower()


def _title(line: str) -> str:
    """'**Điều 88** . **Hiệu lực thi hành**' → 'Điều 88. Hiệu lực thi hành'."""
    return re.sub(r"\s+([.:])", r"\1", " ".join(re.sub(r"[*_#]", "", line).split()))


def _label(title: str) -> bool:
    clean = title.lower()
    return bool(_ARTICLE.match(clean) or _DIVISION.match(clean))


def _names_a_division(rest: str) -> bool:
    """What follows "Chương II" on its line: nothing, its upper-case name, or a short title —
    not a sentence such as "Mục 6 Chương II Nghị định này quy định về mức phạt …"."""
    rest = rest.strip(" .:–-")
    return not rest or rest.isupper() or _reads_as_title(rest)


def _reads_as_title(name: str) -> bool:
    """A heading's name: short, capitalised, not ending like a sentence or a lead-in."""
    return len(name) <= HEADING_MAX_CHARS and name[0].isupper() and not name.endswith((".", ":", ";", ","))


def _numbering(title: str) -> list[tuple[str, tuple[int, ...], str]]:
    """Readings (kind, number, name) of a numbered line: "IV. Kết luận" → ("roman", (4,),
    "Kết luận"); "2.1 Doanh thu" → ("decimal", (2, 1), "Doanh thu"). "C. …" reads both as
    roman 100 and as the third letter; the sequence decides."""
    if m := _DECIMAL.fullmatch(title):
        digits, name = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        return [("decimal", tuple(int(d) for d in digits.split(".")), name)]
    readings = []
    if m := _ROMAN.fullmatch(title):
        readings.append(("roman", (_roman(m.group(1)),), m.group(2)))
    if m := _LETTER.fullmatch(title):
        readings.append(("letter", (ord(m.group(1)) - ord("A") + 1,), m.group(2)))
    return readings


def _roman(numeral: str) -> int:
    values = [_ROMAN_VALUES[c] for c in numeral]
    return sum(-v if i + 1 < len(values) and v < values[i + 1] else v for i, v in enumerate(values))


def _clause_of(child: tuple[int, int], clauses: list[tuple[int, str]]) -> str | None:
    """Numbers of the Khoản the child covers: the one it starts in and those starting inside
    it, e.g. "7, 8" for a short Khoản 7 merged with Khoản 8."""
    before = [n for s, n in clauses if s <= child[0]]
    numbers = before[-1:] + [n for s, n in clauses if child[0] < s < child[1]]
    return ", ".join(numbers) or None


def _merge_small(spans: list[tuple[int, int]], count: Callable, minimum: int) -> list[tuple[int, int]]:
    """Spans under ``minimum`` tokens joined to the next span (the last one to the previous)."""
    merged: list[tuple[int, int]] = []
    for span in spans:
        if merged and count(*merged[-1]) < minimum:
            merged[-1] = (merged[-1][0], span[1])
        else:
            merged.append(span)
    if len(merged) > 1 and count(*merged[-1]) < minimum:
        last = merged.pop()
        merged[-1] = (merged[-1][0], last[1])
    return merged


def _group(children: list[tuple[int, int]], count: Callable, limit: int) -> list[list[tuple[int, int]]]:
    """Consecutive children grouped while a group spans at most ``limit`` tokens."""
    groups: list[list[tuple[int, int]]] = []
    for child in children:
        if groups and count(groups[-1][0][0], child[1]) <= limit:
            groups[-1].append(child)
        else:
            groups.append([child])
    return groups
