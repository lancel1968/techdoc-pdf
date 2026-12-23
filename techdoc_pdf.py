"""Local PDF digitization CLI."""
import argparse
import json
import subprocess
from pathlib import Path
from pypdf import PdfReader
import pikepdf

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--ocr", action="store_true")
    p.add_argument("--language", default="eng")
    p.add_argument("--compress", action="store_true")
    a = p.parse_args()
    if not a.source.is_file():
        p.error("Source not found")
    a.output.mkdir(parents=True, exist_ok=False)
    source = a.source
    if a.ocr:
        target = a.output / "searchable.pdf"
        subprocess.run(["ocrmypdf", "--skip-text", "--output-type", "pdf", "-l", a.language, str(source.resolve()), str(target.resolve())], check=True)
        source = target
    if a.compress:
        target = a.output / "compressed.pdf"
        with pikepdf.open(source) as pdf:
            pdf.save(target, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
        source = target
    reader = PdfReader(source)
    pages = [{"page": i, "text": page.extract_text() or ""} for i, page in enumerate(reader.pages, 1)]
    def outline(items, level=1):
        for item in items:
            if isinstance(item, list):
                yield from outline(item, level+1)
            else:
                n = reader.get_destination_page_number(item)
                yield {"title": item.title, "level": level, "page": n+1 if n is not None and n >= 0 else None}
    toc = list(outline(reader.outline))
    (a.output / "pages.json").write_text(json.dumps({"pages": pages, "outline": toc}, ensure_ascii=False, indent=2), encoding="utf-8")
    (a.output / "document.md").write_text("\n\n".join(f'## PDF page {x["page"]}\n\n{x["text"]}' for x in pages), encoding="utf-8")
    (a.output / "document.txt").write_text("\n\n".join(f'PDF page {x["page"]}\n{x["text"]}' for x in pages), encoding="utf-8")

if __name__ == "__main__":
    main()
