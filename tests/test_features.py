import json
from pypdf import PdfWriter
from techdoc_pdf import headings, process

def test_headings():
    result = headings([{"page": 7, "text": "Chapter 2 Maintenance\nordinary text"}])
    assert result == [{"title": "Chapter 2 Maintenance", "page": 7, "method": "heuristic"}]

def test_preserve_all_blank_document(tmp_path):
    src = tmp_path / "sample.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(src)
    out = tmp_path / "out"
    process(src, out, remove_blank=True)
    data = json.loads((out / "pages.json").read_text(encoding="utf-8"))
    assert data["output_to_original_page"] == [1]
    assert data["removed_original_pages"] == []
