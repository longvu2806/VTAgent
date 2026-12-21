import pytest

from core.ingestion.chunkers.fixed import split_fixed
from core.ingestion.chunkers.headers import context_header
from core.ingestion.chunkers.structured import split_structured
from core.models import PageText

WORDS = " ".join(f"w{i}" for i in range(10))


def _structured(texts, tokenizer, pages=None, child_min=1, child_max=400, parent_max=1200, fallback_max=300):
    pages = pages or [None] * len(texts)
    return split_structured([PageText(p, t) for p, t in zip(pages, texts)], tokenizer, child_min=child_min,
                            child_max=child_max, parent_max=parent_max, fallback_max=fallback_max)


def test_windows_overlap_by_given_tokens(word_tokenizer):
    chunks = split_fixed(WORDS, word_tokenizer, chunk_size=4, overlap=1)
    assert chunks == ["w0 w1 w2 w3", "w3 w4 w5 w6", "w6 w7 w8 w9"]


def test_no_overlap(word_tokenizer):
    chunks = split_fixed(WORDS, word_tokenizer, chunk_size=5, overlap=0)
    assert chunks == ["w0 w1 w2 w3 w4", "w5 w6 w7 w8 w9"]


def test_chunks_are_verbatim_slices(word_tokenizer):
    text = "Điều 5.\n\n1.  Bên B   chịu phạt"
    assert split_fixed(text, word_tokenizer, chunk_size=400, overlap=50) == [text]


def test_blank_text_gives_no_chunks(word_tokenizer):
    assert split_fixed("  \n ", word_tokenizer, chunk_size=400, overlap=50) == []


def test_overlap_must_be_smaller_than_chunk(word_tokenizer):
    with pytest.raises(ValueError):
        split_fixed(WORDS, word_tokenizer, chunk_size=4, overlap=4)


# --- structured (R1) ---

LAW_PAGE_5 = """CHƯƠNG I
QUY ĐỊNH CHUNG

**Điều 1. Phạm vi điều chỉnh**

Luật này quy định về quy tắc giao thông.

## **Điều 8. Các hành vi bị nghiêm cấm**

5
"""
LAW_PAGE_6 = """1. Phá hoại đường, cầu.

2. Điều khiển xe ô tô mà trong máu có nồng độ cồn. Điều khiển xe mô tô vượt quá 50 miligam.

6
"""


def test_law_articles_are_parents_and_clauses_children_across_pages(word_tokenizer):
    pieces = _structured([LAW_PAGE_5, LAW_PAGE_6], word_tokenizer, pages=[5, 6])

    chapter_path = "CHƯƠNG I. QUY ĐỊNH CHUNG"  # its name, on the next line, joins the label
    assert [(p.section, p.page) for p in pieces] == [
        (f"{chapter_path} › Điều 1. Phạm vi điều chỉnh", 5),  # the Chương heading opens the article's block
        (f"{chapter_path} › Điều 8. Các hành vi bị nghiêm cấm › Khoản 1", 5),  # lead-in joins Khoản 1
        (f"{chapter_path} › Điều 8. Các hành vi bị nghiêm cấm › Khoản 2", 6),
    ]
    chapter, clause1, clause2 = pieces
    assert clause1.parent_section == f"{chapter_path} › Điều 8. Các hành vi bị nghiêm cấm"
    assert chapter.text.startswith("CHƯƠNG I") and chapter.parent_text == chapter.text
    assert clause2.text == ("2. Điều khiển xe ô tô mà trong máu có nồng độ cồn. "
                            "Điều khiển xe mô tô vượt quá 50 miligam.")  # verbatim; page number "6" dropped
    assert clause1.parent_key == clause2.parent_key != chapter.parent_key
    assert clause1.parent_text.startswith("## **Điều 8.") and clause1.parent_text.endswith("50 miligam.")
    assert "\n5\n" not in clause1.parent_text  # page number dropped where the pages join


def test_contract_layouts_are_recognised(word_tokenizer):
    contract = """HỢP ĐỒNG MUA BÁN
Số 15/2026

ĐIỀU 1: ĐỊNH NGHĨA
Hàng hóa là máy bơm.

Điều 2 – Giá trị hợp đồng
2.1. Giá là 100 triệu đồng.
2.2. Thanh toán trong 30 ngày.

**Điều 3** . **Hiệu lực**
Hợp đồng có hiệu lực từ ngày ký.
Phụ lục 01 là bộ phận không tách rời của hợp đồng.
Điều 2.1 nêu giá.

PHỤ LỤC 01
Danh mục hàng hóa."""

    pieces = _structured([contract], word_tokenizer)

    assert [p.section for p in pieces] == [
        "",  # preamble
        "ĐIỀU 1: ĐỊNH NGHĨA",
        "Điều 2 – Giá trị hợp đồng › Khoản 2.1",
        "Điều 2 – Giá trị hợp đồng › Khoản 2.2",
        "Điều 3. Hiệu lực",  # body lines naming "Phụ lục 01" or "Điều 2.1" start no new block
        "PHỤ LỤC 01",
    ]
    assert pieces[0].text == "HỢP ĐỒNG MUA BÁN\nSố 15/2026" and pieces[0].page is None


def test_regulation_parts_and_an_annex_outside_the_last_chapter(word_tokenizer):
    regulation = """QUY CHẾ CHI TIÊU NỘI BỘ

PHẦN THỨ NHẤT
QUY ĐỊNH CHUNG

Chương I
PHẠM VI

Điều 1. Đối tượng áp dụng
Người lao động của công ty.

Mục 2
Điều 2. Công tác phí
1. Phụ cấp lưu trú 200.000 đồng/ngày.
2. Tiền phòng tối đa 800.000 đồng/đêm.

Phụ lục 01. Mẫu giấy đề nghị
Họ tên, bộ phận, số tiền."""

    pieces = _structured([regulation], word_tokenizer)

    path = "PHẦN THỨ NHẤT. QUY ĐỊNH CHUNG › Chương I. PHẠM VI"
    assert [p.section for p in pieces] == [
        "",
        f"{path} › Điều 1. Đối tượng áp dụng",
        f"{path} › Mục 2 › Điều 2. Công tác phí › Khoản 1",
        f"{path} › Mục 2 › Điều 2. Công tác phí › Khoản 2",
        "Phụ lục 01. Mẫu giấy đề nghị",  # beside the body, not inside its last Chương
    ]
    assert pieces[1].text.startswith("PHẦN THỨ NHẤT")  # the headings above open the first article


NUMBERED_CONTRACT = """HỢP ĐỒNG VẬN CHUYỂN

1. ĐỊNH NGHĨA
1.1. Hàng hóa là thép cuộn.
1.2. Ngày làm việc là thứ Hai đến thứ Sáu.

2. CƯỚC VÀ THANH TOÁN
2.1. Cước là 450.000 đồng/tấn.
2.2. Bên A có quyền:
a) kiểm tra hóa đơn;
b) từ chối thanh toán khoản sai.

3. Giải quyết tranh chấp
Tranh chấp do Tòa án giải quyết."""


def test_numbered_headings_of_a_contract_without_articles(word_tokenizer):
    pieces = _structured([NUMBERED_CONTRACT], word_tokenizer)

    assert [p.section for p in pieces] == [
        "",
        "1. ĐỊNH NGHĨA › 1.1", "1. ĐỊNH NGHĨA › 1.2",
        "2. CƯỚC VÀ THANH TOÁN › 2.1", "2. CƯỚC VÀ THANH TOÁN › 2.2",  # "2.2. Bên A có quyền:" is an item
        "3. Giải quyết tranh chấp",
    ]
    assert pieces[4].text.startswith("2.2. Bên A có quyền:") and pieces[4].text.endswith("khoản sai.")
    assert pieces[4].parent_section == "2. CƯỚC VÀ THANH TOÁN"


def test_report_sections_nest_by_their_numbers(word_tokenizer):
    report = """# Báo cáo kết quả kinh doanh năm 2026

1. Tổng quan
Doanh thu tăng 12%.

1.1 Doanh thu theo vùng
Miền Bắc chiếm 60%.

1.2 Chi phí
Chi phí tăng 5%.

2. Kết luận
Hoàn thành kế hoạch."""

    pieces = _structured([report], word_tokenizer)

    assert [p.section for p in pieces] == ["", "1. Tổng quan", "1. Tổng quan › 1.1 Doanh thu theo vùng",
                                           "1. Tổng quan › 1.2 Chi phí", "2. Kết luận"]
    assert pieces[1].text == "1. Tổng quan\nDoanh thu tăng 12%."  # its own text before 1.1: its own block


def test_minutes_with_roman_and_letter_headings(word_tokenizer):
    minutes = """BIÊN BẢN HỌP HỘI ĐỒNG QUẢN TRỊ

I. THÀNH PHẦN
Năm thành viên dự họp.

II. NỘI DUNG
A. Kế hoạch năm
1. Ông Nam báo cáo doanh thu quý.
2. Bà Lan báo cáo chi phí.
B. Nhân sự
Bổ nhiệm kế toán trưởng.
C. Đầu tư
Mua thêm hai xe tải.

III. KẾT LUẬN
Thông qua toàn bộ nội dung."""

    pieces = _structured([minutes], word_tokenizer)

    assert [p.section for p in pieces] == [
        "", "I. THÀNH PHẦN",
        "II. NỘI DUNG › A. Kế hoạch năm › 1", "II. NỘI DUNG › A. Kế hoạch năm › 2",
        "II. NỘI DUNG › B. Nhân sự", "II. NỘI DUNG › C. Đầu tư",  # "C." is the third letter, not roman 100
        "III. KẾT LUẬN",
    ]


def test_markdown_headings_when_nothing_is_numbered(word_tokenizer):
    manual = """# Hướng dẫn cài đặt

## Yêu cầu
Windows 11 và 8 GB RAM.

## Cài đặt
Chạy tệp cài đặt.

### Trên máy chủ
Mở cổng 8080."""

    pieces = _structured([manual], word_tokenizer)

    assert [p.section for p in pieces] == ["Hướng dẫn cài đặt › Yêu cầu", "Hướng dẫn cài đặt › Cài đặt",
                                           "Hướng dẫn cài đặt › Cài đặt › Trên máy chủ"]
    assert pieces[0].text.startswith("# Hướng dẫn cài đặt")


def test_numbered_list_items_are_not_headings(word_tokenizer):
    letter = """Kính gửi Phòng Nhân sự,

Tôi đề nghị:
1. Nghỉ phép từ ngày 05/12.
2. Bàn giao công việc cho anh Minh.
3. Thanh toán phép năm còn lại.

Trân trọng."""

    pieces = _structured([letter], word_tokenizer)

    assert all(p.section == "" and p.parent_key is None for p in pieces)  # sentences, not titles


def test_small_children_merge_with_the_next(word_tokenizer):
    article = "Điều 5. Phạt\n1. x x\n2. y\n3. z z z z z z"

    pieces = _structured([article], word_tokenizer, child_min=5)

    assert [p.text for p in pieces] == ["Điều 5. Phạt\n1. x x", "2. y\n3. z z z z z z"]
    assert [p.section for p in pieces] == ["Điều 5. Phạt › Khoản 1", "Điều 5. Phạt › Khoản 2, 3"]


def test_long_clause_is_split_at_points(word_tokenizer):
    article = "Điều 6. Cấm\n1. Không được:\na) w w w w\nb) w w w w\nc) w w w w"

    pieces = _structured([article], word_tokenizer, child_max=10)

    assert [p.text for p in pieces] == ["Điều 6. Cấm\n1. Không được:", "a) w w w w\nb) w w w w", "c) w w w w"]
    assert {p.section for p in pieces} == {"Điều 6. Cấm › Khoản 1"}
    assert {p.parent_text for p in pieces} == {article}


def test_long_text_without_points_is_split_at_sentences_with_one_sentence_overlap(word_tokenizer):
    article = "Điều 7. Tiêu đề\nA a a. B b b. C c c."

    pieces = _structured([article], word_tokenizer, child_max=8)

    assert [p.text for p in pieces] == ["Điều 7. Tiêu đề\nA a a.", "Tiêu đề\nA a a. B b b.", "B b b. C c c."]


def test_long_article_is_split_into_several_parents(word_tokenizer):
    article = "Điều 9. X\n1. a a a\n2. b b b\n3. c c c"

    first, second, third = _structured([article], word_tokenizer, parent_max=8)

    assert first.parent_text == first.text == "Điều 9. X\n1. a a a"
    assert second.parent_key == third.parent_key != first.parent_key
    assert second.parent_text == "Điều 9. X\n\n2. b b b\n3. c c c"  # later groups repeat the article title


def test_document_without_articles_falls_back_to_paragraph_chunks(word_tokenizer):
    minutes = "Biên bản họp\n\nĐoạn một a b c.\n\nĐoạn hai d e."

    pieces = _structured([minutes], word_tokenizer, fallback_max=4)

    assert [p.text for p in pieces] == ["Biên bản họp", "Đoạn một a b", "c.", "Đoạn hai d e."]
    assert all(p.parent_key is None and p.section == "" for p in pieces)


AMENDING_LAW = """Điều 2. Điều khoản thi hành
1. Luật này có hiệu lực từ ngày 01 tháng 3 năm 2027.
2. Sửa đổi khoản 1 và khoản 2 Điều 88 của Luật Xây dựng như sau:
“1. Cá nhân đảm nhận chức danh phải có chứng chỉ.
2. Tổ chức tham gia hoạt động xây dựng phải có năng lực.
Điều 89. Điều kiện của tổ chức.”.
3. Bãi bỏ điểm a khoản 1 Điều 90 của Luật Xây dựng."""


def test_text_an_amending_law_quotes_opens_no_article_or_clause(word_tokenizer):
    pieces = _structured([AMENDING_LAW], word_tokenizer)

    assert [p.section for p in pieces] == [f"Điều 2. Điều khoản thi hành › Khoản {n}" for n in (1, 2, 3)]
    assert pieces[1].text.endswith("Điều 89. Điều kiện của tổ chức.”.")  # the quote stays inside Khoản 2


def test_a_quote_that_never_closes_quotes_its_own_line_only(word_tokenizer):
    law = "Điều 2. X\n1. a\n2. Sửa đổi như sau:\n“1. b\n3. c"

    assert [p.section for p in _structured([law], word_tokenizer)] == ["Điều 2. X › Khoản 1", "Điều 2. X › Khoản 2",
                                                                       "Điều 2. X › Khoản 3"]


# --- contextual headers (R2) ---

def _words(text):
    return len(text.split())


def test_the_header_names_the_document_and_the_section():
    header = context_header("Luật đầu tư", "24/2026/QH16", "Điều 2. Điều khoản thi hành › Khoản 1", _words, 40)

    assert header == "[Luật đầu tư (24/2026/QH16) › Điều 2. Điều khoản thi hành › Khoản 1]"


def test_a_long_header_trims_title_and_article_name_in_turn_but_keeps_the_numbers():
    title = "Luật sửa đổi, bổ sung một số điều của luật thuế thu nhập cá nhân và luật thuế giá trị gia tăng"
    section = "Điều 1. Sửa đổi, bổ sung khoản 1 Điều 7 của Luật Thuế thu nhập cá nhân › Khoản 1"

    short = context_header(title, "09/2026/QH16", section, _words, 14)
    shorter = context_header(title, "09/2026/QH16", section, _words, 6)

    assert short == "[Luật sửa đổi,… (09/2026/QH16) › Điều 1. Sửa đổi, bổ sung… › Khoản 1]"
    assert shorter == "[Luật… (09/2026/QH16) › Điều 1… › Khoản 1]"


def test_without_document_metadata_the_header_is_the_section_or_nothing():
    assert context_header("", "", "Điều 5. Phạt vi phạm", _words, 40) == "[Điều 5. Phạt vi phạm]"
    assert context_header("", "", "", _words, 40) == ""
