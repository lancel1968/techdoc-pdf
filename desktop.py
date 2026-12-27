"""Desktop entry point with a synthetic smoke test."""
import sys
import tempfile
from pathlib import Path
import json
from pypdf import PdfWriter
from techdoc_pdf import process

def self_test():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "test.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.add_outline_item("Synthetic", 0)
        writer.write(source)
        output = root / "output"
        process(source, output, compress=True)
        data = json.loads((output / "pages.json").read_text(encoding="utf-8"))
        assert data["output_to_original_page"] == [1]
        assert data["outline"][0]["page"] == 1
        assert (output / "compressed.pdf").is_file()
        from techdoc_index import build
        qc=build(source,root/"qc-smoke",ocr=False,use_cache=False)
        assert qc["pages"]==1
        assert (root/"qc-smoke"/"qc_report.json").is_file()

def main():
    if "--self-test" in sys.argv:
        self_test()
    elif "--worker" in sys.argv:
        sys.argv.remove("--worker")
        from techdoc_pdf import main as cli
        cli()
    else:
        from gui import main as gui
        gui()

if __name__ == "__main__":
    main()
