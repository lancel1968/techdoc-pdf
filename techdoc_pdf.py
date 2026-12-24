"""Local PDF digitization CLI."""
import argparse
import json
import re
import subprocess
import shutil
from pathlib import Path
from pypdf import PdfReader
import pikepdf

def blank(page):
    # Only remove structurally empty pages; preserve scans, forms and drawings.
    obj = page.obj
    if any(key in obj for key in ("/Annots", "/Resources", "/AA")):
        return False
    return "/Contents" not in obj

def headings(pages):
    result = []
    for page in pages:
        for line in page["text"].splitlines():
            line = line.strip()
            if len(line) <= 100 and re.match(r"^(?:Chapter\s+\d+\b|第[一二三四五六七八九十\d]+[章节]|\d+(?:\.\d+)*[.)]?\s+[^\d\W])", line, re.I):
                result.append({"title": line, "page": page["page"], "method": "heuristic"})
    return result

def process(source, output, *, ocr=False, language="eng", compress=False, remove_blank=False):
    if ocr and not shutil.which('ocrmypdf'):
        raise RuntimeError('OCR engine is missing. This preview supports compression and extraction without OCR.')
    output.mkdir(parents=True, exist_ok=False)
    original = source
    if ocr:
        target = output / "searchable.pdf"
        subprocess.run(["ocrmypdf", "--skip-text", "--output-type", "pdf", "-l", language, str(source.resolve()), str(target.resolve())], check=True)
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
    removed = []
    if compress or remove_blank:
        target = output / ("cleaned.pdf" if remove_blank else "compressed.pdf")
        with pikepdf.open(source) as pdf:
            if remove_blank:
                candidates = [i for i, page in enumerate(pdf.pages) if blank(page)]
                # Never produce an empty PDF or remove pages from bookmarked documents.
                if not toc and len(candidates) < len(pdf.pages):
                    for i in reversed(candidates):
                        del pdf.pages[i]
                    removed = [i+1 for i in candidates]
            pdf.save(target, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    pages = [p for p in pages if p["page"] not in removed]
    data = {"pages": pages, "outline": toc, "inferred_headings": headings(pages),
            "removed_original_pages": removed, "output_to_original_page": [p["page"] for p in pages]}
    (output / "pages.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "document.md").write_text("\n\n".join(f'## PDF page {x["page"]}\n\n{x["text"]}' for x in pages), encoding="utf-8")
    (output / "document.txt").write_text("\n\n".join(f'PDF page {x["page"]}\n{x["text"]}' for x in pages), encoding="utf-8")

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--ocr", action="store_true")
    p.add_argument("--language", default="eng")
    p.add_argument("--compress", action="store_true")
    p.add_argument("--remove-blank", action="store_true")
    a = p.parse_args(argv)
    options = dict(ocr=a.ocr, language=a.language, compress=a.compress, remove_blank=a.remove_blank)
    if a.source.is_file():
        process(a.source, a.output, **options)
    elif a.source.is_dir():
        sources = sorted(x for x in a.source.iterdir() if x.is_file() and x.suffix.lower()==".pdf")
        if not sources:
            p.error("No PDFs found")
        a.output.mkdir(parents=True, exist_ok=False)
        report = []
        for i, source in enumerate(sources, 1):
            try:
                process(source, a.output / f"{i:04d}-{source.stem}", **options)
                report.append({"file": source.name, "status": "ok"})
            except Exception as exc:
                report.append({"file": source.name, "status": "error", "error": str(exc)})
        (a.output / "batch-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        if any(x["status"] == "error" for x in report):
            raise SystemExit(1)
    else:
        p.error("Source not found")

if __name__ == "__main__":
    main()
