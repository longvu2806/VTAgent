import unicodedata

import docx
import pymupdf
import pytest

from core.ingestion.parsing import UnsupportedDocumentError, parse


def test_pdf_keeps_page_numbers_and_skips_blank_pages(tmp_path):
    path = tmp_path / "a.pdf"
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "First page")
    pdf.new_page()
    pdf.new_page().insert_text((72, 72), "Third page")
    pdf.save(path)

    pages = parse(path)

    assert [p.page for p in pages] == [1, 3]
    assert "First page" in pages[0].text
    assert "Third page" in pages[1].text


# PDF fixtures are drawn line by line in Courier: every character is equally wide, so lines of
# equal length end at the same right margin, as justified text does. (The built-in fonts have no
# Vietnamese glyphs; Vietnamese text is covered by the DOCX tests and the corpus check.)

def _pdf(path, pages):
    """``pages``: per page, (y, text) or (y, text, font size) lines, written from x = 72."""
    pdf = pymupdf.open()
    for lines in pages:
        page = pdf.new_page()
        for y, text, *size in lines:
            page.insert_text((72, y), text, fontname="cour", fontsize=size[0] if size else 10)
    pdf.save(path)
    return path


def test_pdf_lines_join_into_paragraphs_and_a_new_item_starts_its_own(tmp_path):
    path = _pdf(tmp_path / "a.pdf", [[
        (60, "SUPPLY CONTRACT", 16),
        (100, "1. The buyer pays the price of the goods within 30"),
        (112, "days after delivery, as agreed by both parties here."),  # a finished sentence, full width
        (124, "2. The seller pays a penalty for late delivery under"),
        (136, "2. of the annex: one tenth of a percent each day, up"),  # unfinished above: a continuation
        (148, "to five percent."),  # stops short: the paragraph ends
        (160, "3. This contract takes effect on signature."),
    ]])

    [page] = parse(path)

    assert page.text.split("\n\n") == [
        "# SUPPLY CONTRACT",  # a one-line paragraph set larger than the body text
        "1. The buyer pays the price of the goods within 30 days after delivery, as agreed by both parties here.",
        "2. The seller pays a penalty for late delivery under 2. of the annex: one tenth of a percent each day, "
        "up to five percent.",
        "3. This contract takes effect on signature.",
    ]


def test_pdf_ruled_table_becomes_a_markdown_table_but_a_page_border_does_not(tmp_path):
    path = tmp_path / "a.pdf"
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.draw_rect(pymupdf.Rect(40, 40, 555, 800))  # a border around the whole page
    page.insert_text((72, 80), "Price list:", fontname="cour", fontsize=10)
    for x in (72, 222, 372):  # a 2 x 2 ruled table
        page.draw_line((x, 100), (x, 160))
    for y in (100, 130, 160):
        page.draw_line((72, y), (372, y))
    for (x, y), text in [((80, 120), "Item"), ((230, 120), "Price"), ((80, 150), "Steel"), ((230, 150), "2.500.000")]:
        page.insert_text((x, y), text, fontname="cour", fontsize=10)
    page.insert_text((72, 200), "Prices exclude VAT.", fontname="cour", fontsize=10)
    pdf.save(path)

    [page] = parse(path)

    assert page.text == "Price list:\n\n| Item | Price |\n| --- | --- |\n| Steel | 2.500.000 |\n\nPrices exclude VAT."


def test_pdf_drops_running_headers_and_page_numbers_but_keeps_lines_seen_once(tmp_path):
    # As a Công báo PDF: a dated header with the page number on the outer side, a signature
    # stamp above it on page 1 and a signer's name at the foot of the last page.
    header = "GAZETTE No 713 + 714 Date 24-7-2020"
    lines = [[f"Article {n}. {name}", f"1. The {name.lower()} rules run on.", f"That ends {name.lower()}."]
             for n, name in enumerate(["Scope", "Terms", "Duties", "Effect"], start=1)]
    bodies = [f"{a}\n\n{b} {c}" for a, b, c in lines]  # the two lines of one item read as one paragraph
    pages = [[(40, f"{n} {header}" if n % 2 == 0 else f"{header} {n}")] +
             [(100 + 12 * i, line) for i, line in enumerate(page_lines)]
             for n, page_lines in zip(range(3, 7), lines)]
    pages[0].insert(0, (25, "Signed by: Government Portal"))
    pages[-1].append((700, "Nguyen Van A"))

    texts = [p.text for p in parse(_pdf(tmp_path / "a.pdf", pages))]

    assert texts == [f"Signed by: Government Portal\n\n{bodies[0]}", bodies[1], bodies[2],
                     f"{bodies[3]}\n\nNguyen Van A"]


def test_docx_keeps_paragraphs_and_tables_in_order(tmp_path):
    path = tmp_path / "a.docx"
    document = docx.Document()
    document.add_paragraph("Điều 1. Giá trị hợp đồng")
    table = document.add_table(rows=2, cols=2)
    for row, values in zip(table.rows, [("Hạng mục", "Giá"), ("Thép", "2.500.000")]):
        for cell, value in zip(row.cells, values):
            cell.text = value
    document.add_paragraph("Điều 2. Phạt vi phạm")
    document.save(path)

    [page] = parse(path)

    assert page.page is None
    assert "| Hạng mục | Giá |\n| --- | --- |\n| Thép | 2.500.000 |" in page.text
    assert page.text.index("Điều 1") < page.text.index("| Thép") < page.text.index("Điều 2")


def test_text_comes_out_in_composed_unicode(tmp_path):
    path = tmp_path / "a.docx"
    document = docx.Document()
    document.add_paragraph(unicodedata.normalize("NFD", "Điều 5. Trách nhiệm bồi thường"))  # as Word stores some files
    document.save(path)

    [page] = parse(path)

    assert page.text == "Điều 5. Trách nhiệm bồi thường" and unicodedata.is_normalized("NFC", page.text)


def test_docx_outline_styles_become_markdown_headings(tmp_path):
    path = tmp_path / "a.docx"
    document = docx.Document()
    document.add_heading("Báo cáo kết quả kinh doanh", level=0)  # the Title style
    document.add_heading("1. Tổng quan", level=1)
    document.add_paragraph("Doanh thu tăng 12%.")
    document.add_heading("1.1 Doanh thu theo vùng", level=2)
    document.save(path)

    [page] = parse(path)

    assert page.text == ("# Báo cáo kết quả kinh doanh\n\n# 1. Tổng quan\n\nDoanh thu tăng 12%.\n\n"
                         "## 1.1 Doanh thu theo vùng")


def test_docx_whose_archive_uses_backslashes_is_read(tmp_path):
    import zipfile

    plain = tmp_path / "plain.docx"
    document = docx.Document()
    document.add_paragraph("Điều 1. Phạm vi điều chỉnh")
    document.save(plain)
    # As digitally signed DOCX from government portals: part names with '\' (only Linux
    # Python keeps them as written, so the failure shows on the server, not on Windows).
    signed = tmp_path / "signed.docx"
    with zipfile.ZipFile(plain) as src, zipfile.ZipFile(signed, "w") as out:
        for info in src.infolist():
            data = src.read(info)
            info.filename = info.filename.replace("/", "\\") if info.filename.startswith("docProps") else info.filename
            out.writestr(info, data)

    [page] = parse(signed)

    assert "Điều 1. Phạm vi điều chỉnh" in page.text


def test_pdf_without_text_layer_is_rejected(tmp_path):
    path = tmp_path / "scan.pdf"
    pdf = pymupdf.open()
    pdf.new_page()
    pdf.save(path)

    with pytest.raises(UnsupportedDocumentError, match="no text layer"):
        parse(path)


def test_unsupported_format_is_rejected(tmp_path):
    path = tmp_path / "a.xlsx"
    path.write_bytes(b"x")

    with pytest.raises(UnsupportedDocumentError, match="unsupported format"):
        parse(path)


def test_a_long_pdf_read_by_several_processes_is_read_as_by_one(tmp_path, monkeypatch):
    from core.ingestion import parsing

    words = ["giao hàng", "bảo hành", "thanh toán", "nghiệm thu", "bồi thường", "bảo mật", "chấm dứt"]
    pages = [[(72, "CÔNG BÁO"), *[(200 + 30 * i, f"Khoản về {w} số {i} của trang {w}.") for i in range(6)], (760, "Trang")]
             for w in words]  # a running header and footer, then a body of its own on each page
    path = _pdf(tmp_path / "long.pdf", pages)
    monkeypatch.setattr(parsing, "PAGES_PER_TASK", 2)  # 7 pages: 4 ranges

    one = parse(path, workers=1)
    assert len(one) == 7 and "CÔNG BÁO" not in one[0].text and parse(path, workers=3) == one
