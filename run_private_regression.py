"""Run user-provided regression cases on private classified PDFs; never upload them."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import fitz
import techdoc_index as ti

def image_streams(doc,page):
    return sorted(hashlib.sha256(doc.xref_stream_raw(x[0]) or b"").hexdigest() for x in page.get_images(full=True))

def run(group_dir, manifest, output, *, language="eng", jobs=4, cache_dir=None):
    groups=Path(group_dir);output=Path(output)
    cases=json.loads(Path(manifest).read_text(encoding="utf-8"))["cases"]
    if not cases:raise ValueError("No regression cases")
    with tempfile.TemporaryDirectory(prefix="techdoc-private-regression-") as root:
        root=Path(root);source=root/"cases.pdf";config=root/"config.json";mapping=[];expected={};overrides=root/"overrides.csv"
        with fitz.open() as combined:
            for i,c in enumerate(cases,1):
                filename=c["file"];page=int(c["page"])
                if filename not in ("review.pdf","table.pdf","text.pdf","illustrated.pdf","mechanical.pdf","electrical.pdf"):
                    raise ValueError("Expected a classified PDF filename")
                with fitz.open(groups/filename) as doc:
                    if not 1<=page<=len(doc):raise ValueError("Fixture page unavailable")
                    combined.insert_pdf(doc,from_page=page-1,to_page=page-1)
                mapping.append({"page":i,"group":filename,"group_page":page,"case":c.get("case","")})
                expected[str(i)]={k:c[k] for k in ("required_tokens","layout") if k in c}
            combined.save(source)
        # Group files are already rotated. Use explicit overrides for reproducible cases.
        with overrides.open("w",encoding="utf-8",newline="") as fp:
            w=csv.DictWriter(fp,fieldnames=["page","type","rotation"]);w.writeheader()
            w.writerows({"page":m["page"],"type":m["group"].split(".")[0],"rotation":0} for m in mapping)
        config.write_text(json.dumps({"expected_page_count":len(cases),"pages":expected},ensure_ascii=False),encoding="utf-8")
        summary=ti.build(source,output,language=language,jobs=jobs,cache_dir=cache_dir,correction_file=overrides,qc_config=config)
        rows=json.loads((output/"pages.json").read_text(encoding="utf-8"))["pages"]
        results=[]
        with fitz.open(source) as src,fitz.open(output/"searchable.pdf") as result:
            for c,m,r in zip(cases,mapping,rows):
                i=m["page"]
                ips=image_streams(src,src[i-1])==image_streams(result,result[i-1])
                codes={q["code"] for q in r["qc"]["issues"]}
                codes.update(q["code"] for a in r["attempts"] for q in a["issues"])
                checks={"image_streams_preserved":ips,"page_present":i<=len(result),
                        "expected_issue_codes":set(c.get("expected_issue_codes",[])).issubset(codes),
                        "expected_retry":len(r["attempts"])>=2 if c.get("expect_retry") else True,
                        "expected_table":bool(r["layout"]["tables"]) if c.get("layout")=="table" else True,
                        "expected_bilingual":bool(r["layout"]["gutter"] is not None or r["layout"]["paired_tables"]) if c.get("layout")=="bilingual" else True,
                        "required_tokens":all(t in (r.get("ocr_text","")+" "+r.get("native_text","")) for t in c.get("required_tokens",[])),
                        "text_layer":bool(result[i-1].get_text().strip()) if c.get("expect_text",True) else True}
                results.append({**m,"qc_status":r["qc"]["status"],"checks":checks,"passed":all(checks.values()),
                                "issues":sorted(codes),"attempt_dpi":[a["dpi"] for a in r["attempts"]]})
        report={"cases":results,"checks_passed":sum(x["passed"] for x in results),"case_count":len(results),"pipeline_qc":summary["qc"]}
        (output/"private_regression.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        return report

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("groups",type=Path);p.add_argument("manifest",type=Path);p.add_argument("output",type=Path)
    p.add_argument("--language",default="eng");p.add_argument("--jobs",type=int,default=4);p.add_argument("--cache-dir",type=Path)
    a=p.parse_args();r=run(a.groups,a.manifest,a.output,language=a.language,jobs=a.jobs,cache_dir=a.cache_dir)
    print(json.dumps(r,ensure_ascii=False,indent=2))
    if r["checks_passed"]!=r["case_count"]:raise SystemExit(2)
if __name__=="__main__":main()
