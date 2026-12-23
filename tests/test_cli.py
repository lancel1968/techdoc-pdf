import json
import subprocess
import sys
from pypdf import PdfWriter

def test_extract(tmp_path):
    src = tmp_path / "sample.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_outline_item("Example", 0)
    writer.write(src)
    out = tmp_path / "out"
    subprocess.run([sys.executable, "-m", "techdoc_pdf", str(src), str(out), "--compress"], check=True)
    result = json.loads((out / "pages.json").read_text(encoding="utf-8"))
    assert result["pages"] == [{"page": 1, "text": ""}]
    assert result["outline"][0]["page"] == 1
    assert (out / "compressed.pdf").exists()
    assert (out / "document.md").exists()
    assert (out / "document.txt").exists()
    assert src.exists()
