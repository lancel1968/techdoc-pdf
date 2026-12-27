"""Local PDF digitization CLI."""
import argparse
import json
import re
import subprocess
import shutil
from pathlib import Path
from pypdf import PdfReader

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

def process(source, output, *, ocr=False, language="eng", compress=False, remove_blank=False,
            legacy_ocr=False, cache_dir=None, qc_config=None, retry_dpi=400, jobs=4):
    qc_summary=None
    if ocr and not legacy_ocr:
        try:from techdoc_index import build
        except ModuleNotFoundError as exc:raise RuntimeError("Install the indexing dependencies: pip install 'techdoc-pdf[index]'") from exc
        qc_summary=build(source,output,language=language,cache_dir=cache_dir,qc_config=qc_config,retry_dpi=retry_dpi,jobs=jobs)
        source=output/"searchable.pdf"
        ocr=False
    else:
        output.mkdir(parents=True, exist_ok=False)
    if ocr and not shutil.which('ocrmypdf'):
        raise RuntimeError('OCR engine is missing. This preview supports compression and extraction without OCR.')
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
        import pikepdf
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
    if qc_summary is not None:
        # Preserve the richer index; legacy text consumers still receive document.md/txt.
        index=json.loads((output/"pages.json").read_text(encoding="utf-8"))
        for p in pages:
            index["pages"][p["page"]-1]["text"]=p["text"]
        index["inferred_headings"]=data["inferred_headings"]
        index["removed_original_pages"]=removed
        index["output_to_original_page"]=data["output_to_original_page"]
        data=index
    (output / "pages.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "document.md").write_text("\n\n".join(f'## PDF page {x["page"]}\n\n{x["text"]}' for x in pages), encoding="utf-8")
    (output / "document.txt").write_text("\n\n".join(f'PDF page {x["page"]}\n{x["text"]}' for x in pages), encoding="utf-8")

    return qc_summary

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--ocr", action="store_true",help="OCR with per-page QC and layout extraction")
    p.add_argument("--legacy-ocr",action="store_true",help="Explicitly use old OCRmyPDF mode (no new QC)")
    p.add_argument("--qc-config",type=Path);p.add_argument("--cache-dir",type=Path)
    p.add_argument("--retry-dpi",type=int,default=400);p.add_argument("--jobs",type=int,default=4)
    p.add_argument("--allow-qc-fail",action="store_true")
    p.add_argument("--language", default="eng")
    p.add_argument("--compress", action="store_true")
    p.add_argument("--remove-blank", action="store_true")
    a = p.parse_args(argv)
    options = dict(ocr=a.ocr or a.legacy_ocr, language=a.language, compress=a.compress, remove_blank=a.remove_blank,
                   legacy_ocr=a.legacy_ocr,cache_dir=a.cache_dir,qc_config=a.qc_config,retry_dpi=a.retry_dpi,jobs=a.jobs)
    if a.source.is_file():
        result=process(a.source, a.output, **options)
        if result and not result["qc_gate_passed"] and not a.allow_qc_fail:raise SystemExit(2)
    elif a.source.is_dir():
        sources = sorted(x for x in a.source.iterdir() if x.is_file() and x.suffix.lower()==".pdf")
        if not sources:
            p.error("No PDFs found")
        a.output.mkdir(parents=True, exist_ok=False)
        report = []
        for i, source in enumerate(sources, 1):
            try:
                result=process(source, a.output / f"{i:04d}-{source.stem}", **options)
                report.append({"file": source.name, "status": "qc_failed" if result and not result["qc_gate_passed"] else "ok"})
            except Exception as exc:
                report.append({"file": source.name, "status": "error", "error": str(exc)})
        (a.output / "batch-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        if any(x["status"] == "error" for x in report):raise SystemExit(1)
        if not a.allow_qc_fail and any(x["status"]=="qc_failed" for x in report):raise SystemExit(2)
    else:
        p.error("Source not found")

if __name__ == "__main__":
    main()

