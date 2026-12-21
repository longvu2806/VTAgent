"""Title and number read from a document's opening lines (SDD 5.4); layouts as the parsers emit them."""

from core.ingestion.metadata import document_label, extract_metadata
from core.models import PageText

DOCX_LAW = """| QUỐC HỘI | CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM Độc lập - Tự do - Hạnh phúc |
| --- | --- |
| Luật số: 24/2026/QH16 |  |

LUẬT

SỬA ĐỔI, BỔ SUNG MỘT SỐ ĐIỀU CỦA LUẬT ĐẦU TƯ

Căn cứ Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam;

Điều 1. Sửa đổi, bổ sung một số điều của Luật Đầu tư"""

DECREE = """| CHÍNH PHỦ _______  Số: 389/2026/NĐ-CP | CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM |
| --- | --- |

NGHỊ ĐỊNH

Quy định về xử phạt vi phạm hành chính trong lĩnh vực kinh doanh xổ số

Căn cứ Luật Tổ chức Chính phủ số 63/2025/QH15;"""

PDF_LAW = """**QUỐC HỘI CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM** Luật số: 23/2008/QH12 **Độc lập - Tự do - Hạnh phúc**

# **LUẬT**

# **GIAO THÔNG ĐƯỜNG BỘ**

_Căn cứ Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 1992;_

CHƯƠNG I"""


def _read(text):
    return extract_metadata([PageText(1, text)])


def test_a_law_in_a_docx_table_header():
    assert _read(DOCX_LAW) == ("Luật sửa đổi, bổ sung một số điều của luật đầu tư", "24/2026/QH16")


def test_a_decree_whose_name_line_is_not_upper_case():
    assert _read(DECREE) == ("Nghị định quy định về xử phạt vi phạm hành chính trong lĩnh vực kinh doanh xổ số",
                             "389/2026/NĐ-CP")


def test_a_pdf_law_with_markdown_emphasis():
    assert _read(PDF_LAW) == ("Luật giao thông đường bộ", "23/2008/QH12")


def test_a_document_without_the_legal_layout_gets_empty_fields():
    assert _read("Báo cáo tình hình tháng 5\n\nDoanh thu tăng 10%.") == ("", "")


def test_the_label_names_the_document_by_title_and_number():
    assert document_label("Luật chuyển đổi số", "148/2025/QH15") == "Luật chuyển đổi số (148/2025/QH15)"
    assert document_label("", "148/2025/QH15") == "148/2025/QH15"
    assert document_label("", "") == ""


def test_a_title_that_names_its_type_and_subject_in_one_line():
    text = """CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM
Độc lập - Tự do - Hạnh phúc

**CÔNG TY TNHH AN BÌNH**

**HỢP ĐỒNG THUÊ VĂN PHÒNG**
Số: 03/2025/HĐTVP/AB-CD

Căn cứ Bộ luật Dân sự;

ĐIỀU 1. ĐỐI TƯỢNG THUÊ"""
    assert _read(text) == ("Hợp đồng thuê văn phòng", "03/2025/HĐTVP/AB-CD")


def test_an_upper_case_title_that_wraps_over_two_lines():
    text = "TRƯỜNG ĐẠI HỌC X\n\nQUY CHẾ TỔ CHỨC VÀ HOẠT ĐỘNG\nCỦA PHÒNG THÍ NGHIỆM\n\nChương I. Quy định chung"
    assert _read(text) == ("Quy chế tổ chức và hoạt động của phòng thí nghiệm", "")


def test_a_document_titled_by_a_markdown_heading():
    assert _read("# Hướng dẫn cài đặt **máy chủ**\n\n## Chuẩn bị\n\nTải bộ cài.") == ("Hướng dẫn cài đặt máy chủ", "")


def test_an_upper_case_title_may_hold_a_unit_or_a_product_name():
    assert _read("HỢP ĐỒNG THUÊ BAO PHẦN MỀM KẾ TOÁN (SaaS)\n\nCăn cứ Luật Thương mại;")[0] == "Hợp đồng thuê bao phần mềm kế toán (SaaS)"


def test_upper_case_headings_of_the_body_are_not_the_title():
    assert _read("Căn cứ Bộ luật Dân sự;\n\nCÁC BÊN THỎA THUẬN NHƯ SAU") == ("", "")
