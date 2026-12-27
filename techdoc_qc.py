"""Coordinate layout, conservative OCR validation, local caching and QC reports."""
from __future__ import annotations

import collections
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from statistics import median

import numpy as np
from scipy import ndimage
from PIL import Image, ImageFilter

CACHE_SCHEMA = 3
PROTECTED = {
    "identifier": r"(?<![\w])(?:[A-Z0-9]+(?:[-_:./][A-Z0-9]+)+|[A-Z]*\d[A-Z0-9]*[A-Z][A-Z0-9]*|\d{6,})(?![\w])",
    "range": r"(?<!\w)(?:\d+(?:[.,]\d+)?|[A-F0-9])\s*[-−–—~～…至]\s*(?:\d+(?:[.,]\d+)?|[A-F0-9])(?!\w)",
    "unit": r"(?<!\w)[<>≤≥±+−-]?\d+(?:[.,]\d+)?\s*(?:°\s*[CF]|℃|℉|kWh|kW|kg|mm|cm|m³|m3|m/s|rpm|Hz|MPa|kPa|bar|psi|ms|mm²|A|V|W|N|%|％|s|h)(?![A-Za-z])",
    "engineering": r"[Øø⌀Φφ±≤≥°×℃℉]",
    "state_code": r"(?<!\w)[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+(?!\w)",
}
DEFAULT_TERMS = ("emergency stop","safety relay","drive belt","spare parts","part no",
                 "pneumatic","wiring diagram","frequency converter","bearing","proximity sensor",
                 "急停","安全继电器","皮带","零件","轴承","传感器","蒸汽","压力","故障")
CODE_RESIDUE = re.compile(r"```|</?(?:html|div|span|script|style|body|table|tr|td|p)\b[^>]*>|&(?:nbsp|lt|gt|amp|quot|#\d+);|\\u[0-9a-fA-F]{4}|Traceback \(most recent call last\)|\b(?:function|const|var)\s+\w+\s*=|\[object Object\]",re.I)

def issue(code, severity="warning", detail="", **extra):
    return {"code":code,"severity":severity,"detail":detail,**extra}

def read_config(path=None):
    data=json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
    if not isinstance(data,dict): raise ValueError("QC configuration must be a JSON object")
    terms=data.get("terms",[])
    patterns=data.get("protected_patterns",{})
    pages=data.get("pages",{})
    if not isinstance(terms,list) or not all(isinstance(t,str) and t for t in terms): raise ValueError("terms must be nonempty strings")
    if not isinstance(patterns,dict) or not all(isinstance(k,str) and isinstance(v,str) for k,v in patterns.items()): raise ValueError("protected_patterns must map names to regex strings")
    # Compile early. User patterns only annotate evidence; they never replace content.
    for p in patterns.values(): re.compile(p)
    if not isinstance(pages,dict): raise ValueError("pages must be an object")
    for k,v in pages.items():
        if not str(k).isdigit() or int(k)<1 or not isinstance(v,dict) or not isinstance(v.get("required_tokens",[]),list) or not all(isinstance(t,str) and t for t in v.get("required_tokens",[])):
            raise ValueError("pages entries require positive page numbers and required_tokens strings")
        if "source_notes" in v and (not isinstance(v["source_notes"],list) or not all(isinstance(n,str) and n.strip() for n in v["source_notes"])):
            raise ValueError("source_notes must be a list of nonempty strings")
    count=data.get("expected_page_count")
    if count is not None and (not isinstance(count,int) or count<1): raise ValueError("expected_page_count must be a positive integer")
    return {"terms":list(dict.fromkeys([*DEFAULT_TERMS,*terms])),
            "protected_patterns":{**PROTECTED,**patterns},"pages":pages,"expected_page_count":count}

def _centers(values, gap=3):
    ids=np.flatnonzero(values)
    return [int(round(g.mean())) for g in np.split(ids,np.where(np.diff(ids)>gap)[0]+1)] if len(ids) else []

def _line_masks(mask, sx, sy):
    h=ndimage.maximum_filter1d(ndimage.minimum_filter1d(mask,sx,axis=1),sx,axis=1)
    v=ndimage.maximum_filter1d(ndimage.minimum_filter1d(mask,sy,axis=0),sy,axis=0)
    return h,v

def source_geometry(image, detect_tables=True):
    """Find ruled regions on the original oriented raster, before OCR preprocessing."""
    im=image.convert("L")
    a=np.asarray(im)
    h,w=a.shape
    bg=np.asarray(im.filter(ImageFilter.GaussianBlur(max(3,max(h,w)/75)))).astype(np.int16)
    mask=(a<205)&(a.astype(np.int16)<bg-18)
    # True blank pages are kept in the output. Small isolated specks do not count.
    labels,_=ndimage.label(mask)
    components=ndimage.find_objects(labels)
    sizes=np.bincount(labels.ravel())
    ink=sum(int(sizes[i]) for i,sl in enumerate(components,1) if sl and sizes[i]>=4)/(h*w)
    # Text candidate components, spatially binned. Long rules / images are excluded.
    bands=collections.Counter()
    for i,sl in enumerate(components,1):
        if not sl: continue
        y,x=sl;hh=y.stop-y.start;ww=x.stop-x.start
        if .003*h<=hh<=.028*h and .002*w<=ww<=.045*w and sizes[i]>=4:
            if .03< (x.start+x.stop)/(2*w)<.97 and .035<(y.start+y.stop)/(2*h)<.985:
                bands[(min(9,int((y.start+y.stop)/2/h*10)), min(3,int((x.start+x.stop)/2/w*4)))]+=1
    grids=[]
    if detect_tables:
        hor,ver=_line_masks(a<165,max(15,int(w*.18)),max(15,int(h*.045)))
        connected,_=ndimage.label(ndimage.binary_dilation(hor|ver,iterations=2),np.ones((3,3),int))
        for sl in ndimage.find_objects(connected):
            if not sl:continue
            y,x=sl;hh=y.stop-y.start;ww=x.stop-x.start
            if hh<h*.06 or ww<w*.25:continue
            ys=_centers(hor[sl].sum(1)>.50*ww)
            xs=_centers(ver[sl].sum(0)>.55*hh)
            if len(xs)<3 or len(ys)<3 or len(xs)>25 or len(ys)>140:continue
            xx=[round((v+x.start)/w,6) for v in xs];yy=[round((v+y.start)/h,6) for v in ys]
            if min(np.diff(xx))<.009 or min(np.diff(yy))<.003:continue
            grids.append({"x_edges":xx,"y_edges":yy,"bbox":[xx[0],yy[0],xx[-1],yy[-1]],"method":"ruled_grid"})
    return {"ink_fraction":round(ink,6),"blank_candidate":ink<.00035,
            "text_bands":[{"y":y,"x":x,"components":n} for (y,x),n in sorted(bands.items()) if n>=7],
            "grids":sorted(grids,key=lambda g:(g["bbox"][1],g["bbox"][0]))}

def _union(boxes):
    return [round(min(b[0] for b in boxes),6),round(min(b[1] for b in boxes),6),
            round(max(b[2] for b in boxes),6),round(max(b[3] for b in boxes),6)] if boxes else None

def normalized_words(words, size):
    w,h=size
    result=[]
    if w<=0 or h<=0:return result
    for i,word in enumerate(words):
        x,y,ww,hh=word.get("box_px",[0,0,0,0])
        if ww<=0 or hh<=0 or not word.get("text","").strip():continue
        if not all(np.isfinite(a) for a in [x,y,ww,hh]):continue
        raw=word["text"]
        result.append({"index":i,"text":raw,"bbox":[x/w,y/h,(x+ww)/w,(y+hh)/h],
                       "confidence":word.get("confidence"),"raw_line":word.get("line",[])})
    return result

def _center(w):
    a=w["bbox"];return ((a[0]+a[2])/2,(a[1]+a[3])/2)

def _height(w):return w["bbox"][3]-w["bbox"][1]

def _lines(words):
    """Group words by y-coordinate only inside an already separated region or cell."""
    if not words:return []
    typical=median([_height(w) for w in words])
    clusters=[]
    for w in sorted(words,key=lambda w:(_center(w)[1],w["bbox"][0])):
        cy=_center(w)[1]
        if not clusters or abs(cy-median([_center(x)[1] for x in clusters[-1]]))>max(.0025,min(.010,typical*.62)):
            clusters.append([w])
        else:clusters[-1].append(w)
    rows=[]
    for cl in clusters:
        ss=sorted(cl,key=lambda w:w["bbox"][0])
        rows.append({"text":" ".join(w["text"] for w in ss),"bbox":_union([w["bbox"] for w in ss]),
                     "word_indices":[w["index"] for w in ss]})
    return rows

def _inside(w,b):
    x,y=_center(w);return b[0]<=x<b[2] and b[1]<=y<b[3]

def _intersection(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))

def _raw_cell_words(cell_words):
    lines=_lines(cell_words)
    return {"text":"\n".join(x["text"] for x in lines),"lines":lines,
            "word_indices":[i for x in lines for i in x["word_indices"]],
            "mean_confidence":round(sum(w["confidence"] for w in cell_words if w["confidence"] is not None)/
                 max(1,sum(w["confidence"] is not None for w in cell_words)),1) if cell_words else None}

def extract_grid(grid,words,grid_id):
    xs,ys=grid["x_edges"],grid["y_edges"]
    assigned=set();cells=collections.defaultdict(list);ambiguous=[]
    for w in words:
        if not _inside(w,grid["bbox"]):continue
        x,y=_center(w);ri=int(np.searchsorted(ys,y,side="right")-1);ci=int(np.searchsorted(xs,x,side="right")-1)
        if not (0<=ri<len(ys)-1 and 0<=ci<len(xs)-1):continue
        b=[xs[ci],ys[ri],xs[ci+1],ys[ri+1]]
        a=w["bbox"];ratio=_intersection(a,b)/max(1e-10,(a[2]-a[0])*(a[3]-a[1]))
        # Never guess a cell when most of the word is outside it.
        if ratio<.72:
            ambiguous.append({"word_index":w["index"],"text":w["text"],"bbox":a,"row":ri,"column":ci,"overlap":round(ratio,3)})
            assigned.add(w["index"])
            continue
        cells[(ri,ci)].append(w);assigned.add(w["index"])
    rows=[]
    for ri in range(len(ys)-1):
        rr=[]
        for ci in range(len(xs)-1):
            cell=_raw_cell_words(cells[(ri,ci)])
            rr.append({"column":ci,"bbox":[xs[ci],ys[ri],xs[ci+1],ys[ri+1]],**cell})
        rows.append({"row":ri,"bbox":[xs[0],ys[ri],xs[-1],ys[ri+1]],"cells":rr})
    gaps=np.diff(ys)
    possible_missing=[i for i,g in enumerate(gaps) if len(gaps)>7 and g>median(gaps)*1.7 and g<median(gaps)*3.4 and i>0]
    return {**grid,"grid_id":grid_id,"rows":rows,"ambiguous_words":ambiguous,
            "possible_missing_rule_rows":possible_missing},assigned

def _overlap_y(a,b):
    return max(0,min(a[3],b[3])-max(a[1],b[1]))

def _best_pair(a,targets,already,tolerance=.008):
    # One-to-one matches by actual vertical geometry; never pair by ordinal.
    candidates=[]
    cy=(a[1]+a[3])/2
    for i,b in enumerate(targets):
        if i in already:continue
        box=b["bbox"];dist=abs(cy-(box[1]+box[3])/2)
        ov=_overlap_y(a,box)
        if ov>0 and dist<=max(tolerance,min(a[3]-a[1],box[3]-box[1])*.65):
            candidates.append((dist,-ov,i))
        elif dist<=tolerance*.60:candidates.append((dist,0,i))
    return min(candidates)[2] if candidates else None

def _part_header(table):
    for r in table["rows"][:2]:
        if len(r["cells"])==3:
            a,b,c=[x["text"].casefold() for x in r["cells"]]
            if re.search(r"pos\.?\s*(?:no|number|#)|position|位置",a) and re.search(r"description|描述|名称|说明",b) and re.search(r"part\s*(?:no|number|#)|料号|零件号|编号",c):
                return r["row"]
    return None

def _identifier_like(s):
    # Do not change or normalize case, punctuation or glyphs; comparison is exact.
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:._/-]{3,39}",s.strip()) and any(c.isdigit() for c in s))

def _protected_in_text(text,patterns):
    out=[]
    for typ,pat in patterns.items():
        for m in re.finditer(pat,text):
            if m.group(0):out.append({"kind":typ,"raw":m.group(0),"span":[m.start(),m.end()]})
    return out

def pair_tables(tables):
    paired=[];used=set()
    for left in tables:
        lid=left["grid_id"]
        if lid in used:continue
        candidates=[r for r in tables if r["grid_id"] not in used and r["grid_id"]!=lid and
                    0<=r["bbox"][0]-left["bbox"][2]<.09 and
                    abs(r["bbox"][1]-left["bbox"][1])<.03 and
                    abs(r["bbox"][3]-left["bbox"][3])<.06 and
                    len(r["x_edges"])==len(left["x_edges"])]
        if not candidates:continue
        right=min(candidates,key=lambda r:abs(r["bbox"][0]-left["bbox"][2]))
        used.update((lid,right["grid_id"]))
        header=_part_header(left)
        used_rows=set(); rr=[]
        for l in left["rows"]:
            i=_best_pair(l["bbox"],right["rows"],used_rows,tolerance=.007)
            r=right["rows"][i] if i is not None else None
            if i is not None:used_rows.add(i)
            info={"left_row":l["row"],"right_row":r["row"] if r else None,"left_cells":l["cells"],
                  "right_cells":r["cells"] if r else [],"alignment":"paired" if r else "unpaired"}
            if header is not None and l["row"]>header:
                lp=l["cells"][2]["text"].strip()
                rp=r["cells"][2]["text"].strip() if r else ""
                left_pos=l["cells"][0]["text"].strip();right_pos=r["cells"][0]["text"].strip() if r else ""
                if not lp or not rp:status="missing"
                elif lp==rp:status="match"
                elif _identifier_like(lp) or _identifier_like(rp):status="mismatch"
                else:status="unverified_reference"
                info["part"]={"left_position_raw":left_pos,"right_position_raw":right_pos,
                              "left_description_raw":l["cells"][1]["text"],"right_description_raw":r["cells"][1]["text"] if r else "",
                              "left_part_number_raw":lp,"right_part_number_raw":rp,"status":status,
                              "position_status":"match" if left_pos and left_pos==right_pos else "missing" if not left_pos or not right_pos else "mismatch"}
            rr.append(info)
        for i,r in enumerate(right["rows"]):
            if i not in used_rows:rr.append({"left_row":None,"right_row":r["row"],"left_cells":[],"right_cells":r["cells"],"alignment":"unpaired"})
        paired.append({"left_grid":lid,"right_grid":right["grid_id"],"kind":"bilingual_parts" if header is not None else "parallel_tables","rows":rr})
    return paired

def _gutter(words):
    body=[w for w in words if .13<=_center(w)[1]<=.89]
    if len(body)<22:return None
    candidates=[]
    for cut in np.arange(.43,.581,.005):
        ll=[w for w in body if w["bbox"][2]<=cut-.004]
        rr=[w for w in body if w["bbox"][0]>=cut+.004]
        cross_count=len(body)-len(ll)-len(rr)
        if min(len(ll),len(rr))<max(8,len(body)*.16):continue
        ll_bins={int(_center(w)[1]*20) for w in ll};rr_bins={int(_center(w)[1]*20) for w in rr}
        if len(ll_bins&rr_bins)<3:continue
        if cross_count/len(body)>.055:continue
        candidates.append((cross_count,abs(cut-.5),float(cut)))
    return round(min(candidates)[2],4) if candidates else None

def unruled_column_candidates(words,size,layout):
    """Conservative extra layout for unruled status-code lists.

    Use repeated code-column starts as geometric anchors. Do not invent row
    borders, merge fragmented identifiers or declare part-row correspondences.
    """
    if layout.get("tables"):return []
    ws=[w for w in normalized_words(words,size) if .13<=_center(w)[1]<=.89]
    gutter=layout.get("gutter")
    if gutter is None:return []
    result=[]
    for side,sub in (("left",[w for w in ws if w["bbox"][2]<=gutter]),
                     ("right",[w for w in ws if w["bbox"][0]>=gutter])):
        codes=[w for w in sub if re.match(r"[A-Z][A-Z0-9]*_[A-Z0-9_]+",w["text"])]
        if len(codes)<3:continue
        starts=[w["bbox"][0] for w in codes]
        anchor=float(median(starts))
        if max(starts)-min(starts)>.095:continue
        cut=max(min(starts)-.004,anchor-.035)
        prose=[w for w in sub if w["bbox"][2]<=cut]
        identifiers=[w for w in sub if w["bbox"][0]>=cut]
        unresolved=[w for w in sub if w not in prose and w not in identifiers]
        if not prose or not identifiers:continue
        result.append({"side":side,"cut":round(cut,6),"method":"unruled_code_column_candidate",
                       "description_lines":_lines(prose),"code_lines":_lines(identifiers),
                       "unassigned_words":[{"text":w["text"],"bbox":w["bbox"],"word_index":w["index"]} for w in unresolved]})
    return result

def layout_words(words,size,geometry,patterns=None,*,allow_gutter=True,use_grids=True):
    """Block by page/table/column, then align lines and bilingual rows by coordinates."""
    ws=normalized_words(words,size)
    tables=[];assigned=set();warnings=[]
    for g in geometry.get("grids",[]) if use_grids else []:
        table,ids=extract_grid(g,[w for w in ws if w["index"] not in assigned],len(tables))
        if not any(c["text"] for r in table["rows"] for c in r["cells"]):continue
        tables.append(table);assigned.update(ids)
    remaining=[w for w in ws if w["index"] not in assigned]
    head=[w for w in remaining if _center(w)[1]<.13]
    foot=[w for w in remaining if _center(w)[1]>.89]
    body=[w for w in remaining if .13<=_center(w)[1]<=.89]
    gutter=_gutter(body) if allow_gutter else None
    blocks=[];pairs=[];ambiguous=[]
    if head:blocks.append({"region":"header","lines":_lines(head)})
    if gutter is not None:
        left=[];right=[]
        for w in body:
            if w["bbox"][2]<=gutter:left.append(w)
            elif w["bbox"][0]>=gutter:right.append(w)
            else:ambiguous.append(w)
        l,r=_lines(left),_lines(right)
        blocks.extend([{"region":"left","lines":l},{"region":"right","lines":r}])
        if ambiguous:blocks.append({"region":"gutter_unassigned","lines":_lines(ambiguous)})
        taken=set()
        for x in l:
            ix=_best_pair(x["bbox"],r,taken)
            if ix is not None:taken.add(ix)
            pairs.append({"left":x,"right":r[ix] if ix is not None else None,"status":"paired" if ix is not None else "unpaired"})
        pairs.extend({"left":None,"right":x,"status":"unpaired"} for i,x in enumerate(r) if i not in taken)
        pairs.sort(key=lambda p:(p["left"] or p["right"])["bbox"][1])
        raw=collections.defaultdict(set)
        for side,ww in [("left",left),("right",right)]:
            for w in ww:
                if w["raw_line"]:raw[tuple(w["raw_line"])].add(side)
        raw_mixed=sum(len(v)>1 for v in raw.values())
        if raw_mixed:warnings.append(issue("bilingual_raw_line_mixed","warning","OCR engine grouped both columns; layout keeps them separate",count=raw_mixed))
        if ambiguous:warnings.append(issue("bilingual_gutter_crossing","fail" if len(ambiguous)>=3 else "warning","Unassigned words cross column gutter",word_indices=[w["index"] for w in ambiguous]))
        unpaired=sum(x["status"]=="unpaired" for x in pairs)
        if unpaired>max(3,len(pairs)*.32):warnings.append(issue("bilingual_unpaired_lines","warning","Different lengths or possible missing translation; no forced pairing",count=unpaired))
        for p in pairs:
            if not p["left"] or not p["right"]:continue
            # Translation differences are hints. Do not modify text or claim translation error.
            pat=(patterns or PROTECTED)
            aa={x["raw"] for x in _protected_in_text(p["left"]["text"],pat) if x["kind"] in ("range","unit","state_code")}
            bb={x["raw"] for x in _protected_in_text(p["right"]["text"],pat) if x["kind"] in ("range","unit","state_code")}
            if aa and bb and aa!=bb:
                p["translation_check"]="possible_numeric_or_code_difference"
                warnings.append(issue("possible_translation_difference","warning","Aligned source lines differ in protected tokens; verify source, do not edit",left=sorted(aa),right=sorted(bb),bbox=p["left"]["bbox"]))
    elif body:blocks.append({"region":"body","lines":_lines(body)})
    if foot:blocks.append({"region":"footer","lines":_lines(foot)})
    paired=pair_tables(tables)
    for t in tables:
        if t["ambiguous_words"]:
            warnings.append(issue("table_column_or_row_crossing","fail","Words cross cell boundaries and were kept unassigned",grid=t["grid_id"],count=len(t["ambiguous_words"])))
        if t["possible_missing_rule_rows"]:warnings.append(issue("table_row_rule_uncertain","warning","Possible missing horizontal rules; no inferred row inserted",grid=t["grid_id"],rows=t["possible_missing_rule_rows"]))
    for t in paired:
        for row in t["rows"]:
            if row["alignment"]=="unpaired":warnings.append(issue("table_row_unpaired","fail","Rows cannot be aligned geometrically",grid=t["left_grid"],row=row["left_row"],right_row=row["right_row"]))
            p=row.get("part")
            if not p:continue
            if p["status"] in ("missing","mismatch"):
                warnings.append(issue("part_number_"+p["status"],"fail","Part number columns disagree or are empty; original text retained",grid=t["left_grid"],row=row["left_row"],left=p["left_part_number_raw"],right=p["right_part_number_raw"]))
            if not p["left_description_raw"].strip() or not p["right_description_raw"].strip():
                warnings.append(issue("part_description_empty","warning","Verify missing description or merged cell",grid=t["left_grid"],row=row["left_row"]))
            if p["position_status"]!="match":
                warnings.append(issue("part_position_"+p["position_status"],"fail","Position values not confirmed; no row shift inferred",grid=t["left_grid"],row=row["left_row"]))
    # Keep unmatched grid text in cells, and ambiguous/crossing words explicitly in grid records.
    return {"blocks":blocks,"gutter":gutter,"bilingual_rows":pairs,"tables":tables,"paired_tables":paired,
            "issues":warnings,"method":"coordinate_blocks_v1"}

def assess(row,result,geometry,config,language):
    text=result.get("ocr_text","") or row.get("native_text","")
    words=result.get("ocr_words",[])
    size=result.get("ocr_image_size",row.get("ocr_image_size",[1,1]))
    kind=row["type"]
    strong_table=bool(re.search(r"spare\s*parts|part\s*no\.?|pos\.?\s*no\.?|maintenance\s*record|alarm\s*list|fault\s+cause|cause\s+remedy|LED\s+example|零件表|备件表",text,re.I))
    allow_gutter=kind in ("text","table","illustrated") or (kind=="review" and "chapter" in text.casefold())
    use_grids=kind in ("table","text") or strong_table
    layout=layout_words(words,size,geometry,config["protected_patterns"],allow_gutter=allow_gutter,use_grids=use_grids) if words else {"blocks":[],"gutter":None,"bilingual_rows":[],"tables":[],"paired_tables":[],"issues":[]}
    layout["unruled_columns"]=unruled_column_candidates(words,size,layout)
    issues=list(layout["issues"])
    if geometry.get("grids") and not use_grids:
        issues.append(issue("graphic_grid_candidate","warning","Ruled graphics without a reliable table heading; not treated as table cells"))
    if kind in ("illustrated","review"):
        for flag in issues:
            if flag["code"]=="bilingual_gutter_crossing":flag["severity"]="warning"
            if flag["code"]=="table_column_or_row_crossing" and not strong_table:flag["severity"]="warning"
    status=result.get("ocr_status","disabled")
    nonspace=sum(not c.isspace() for c in text)
    if geometry.get("blank_candidate"):
        issues.append(issue("blank_source_candidate","warning","Very little source ink; page retained"))
    if status=="error":
        issues.append(issue("ocr_engine_error","fail","OCR process failed"))
    elif not geometry.get("blank_candidate") and (status=="no_text" or (status!="disabled" and nonspace<3)):
        issues.append(issue("nonblank_no_text","fail","Source contains ink but no usable OCR text"))
    elif status=="disabled" and not nonspace:
        issues.append(issue("ocr_disabled_no_text","warning","OCR disabled on image-only page"))
    if result.get("layer_invalid"):
        issues.append(issue("invalid_ocr_layer","fail","OCR layer missing or has no extractable text"))
    if status=="ok":
        confidence=result.get("ocr_confidence")
        threshold=42 if kind in ("illustrated","mechanical","electrical","review") else 62
        if confidence is not None and confidence<threshold:
            issues.append(issue("low_ocr_confidence","fail","Mean engine word confidence below page-category threshold",confidence=confidence,threshold=threshold))
        elif confidence is not None and confidence<75:
            issues.append(issue("low_ocr_confidence","warning","Mean engine word confidence below 75",confidence=confidence))
        # Text-bearing source bands where no OCR box was found. Limited to prose/table-like pages.
        if (row["type"] in ("text","table") or (row["type"]=="review" and "chapter" in text.casefold())) and geometry.get("text_bands"):
            observed=collections.Counter()
            for w in normalized_words(words,size):
                x,y=_center(w);observed[(min(9,int(y*10)),min(3,int(x*4)))]+=1
            missing=[b for b in geometry["text_bands"] if b["components"]>=14 and not observed[(b["y"],b["x"])]]
            if missing:issues.append(issue("source_text_band_uncovered","fail","Source contains text-like marks in regions without OCR words; verify graphics/false positives",bands=missing))
        if len(words)>20:
            junk=sum(not re.search(r"[\w\u3400-\u9fff]",w["text"]) or (len(w["text"])==1 and not re.search(r"[\u3400-\u9fff]",w["text"]) and w["text"] not in "0123456789aAIxX") for w in words)
            if junk/len(words)>.42:issues.append(issue("abnormal_symbol_density","fail","High isolated-symbol density",ratio=round(junk/len(words),3)))
    compact = re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])','',text)
    for m in list(re.finditer(r'(?:位置|position|开关|锁定在)\s*[:：]?\s*["“‘「\x27]\s*["”’」\x27](?!\s*\d)',compact,re.I))[:20]:
        issues.append(issue("empty_state_value","fail","Missing quoted switch position. Verify image without inferring a value.",raw=m.group()))
    values = re.findall(r'(?:位置|position)\s*[:：]?\s*["“‘「\x27]\s*([0-9OIl])\s*["“”’」\x27]',compact,re.I)
    if len(set(values))>1 and re.search(r'locked|lockout|锁定|总开关',compact,re.I):
        issues.append(issue("switch_position_conflict","fail","Conflicting quoted positions on a lockout page. Check original.",values=values))
    if re.search(r'(?<!not )(?<!no )\blater\s+than\b',compact,re.I) and '不迟于' in compact:
        issues.append(issue("timing_translation_review","warning","Potential timing conflict. Verify both printed columns."))
    for note in config["pages"].get(str(row["page"]),{}).get("source_notes",[]):
        issues.append(issue("source_review_required","fail",note))
    for m in list(re.finditer(r'\\(?:text|times|pm|leq?|geq?|circ|varnothing|mathrm|frac|diameter)(?![a-zA-Z])|\$[^$\n]*\d[^$\n]*\$',text))[:20]:
        issues.append(issue("math_markup_residue","fail","Possible equation markup. Check original symbols.",raw=m.group()))
    if kind in ("mechanical","electrical"):
        issues.append(issue("drawing_requires_source","warning","Labels for retrieval only. Connections and diagram geometry unverified."))
    for m in list(CODE_RESIDUE.finditer(text))[:20]:
        issues.append(issue("code_residue_candidate","fail","Unexpected markup/program syntax candidate; may be printed source text",raw=m.group(0)))
    # Explicit broken state-code fragments, not ordinary PLC codes.
    for m in list(re.finditer(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_\s*\n\s*[A-Z][A-Z0-9_]+",text))[:20]:
        issues.append(issue("state_code_line_fragment","fail","Possible wrapped code; no automatic concatenation in source text",raw=m.group(0)))
    if row["type"]=="table" and status=="ok" and not layout["tables"]:
        issues.append(issue("table_structure_unresolved","fail","Table-like page without reliable ruled cells; text retained"))
    if status=="ok" and layout["gutter"] is not None and not any(x.startswith("chi_") for x in language.split("+")):
        issues.append(issue("bilingual_language_unavailable","warning","Two-column candidate processed without Chinese OCR language"))
    # Known table headers without reliable structured cells (including borderless tables).
    if status=="ok" and not layout["tables"] and re.search(r"(?i)\b(?:pos\.?\s*no\.?|part\s*no\.?|LED\s+example|parameter\s+value)\b",text):
        issues.append(issue("borderless_table_candidate","fail" if strong_table else "warning","Possible unruled table requires structured review; do not infer rows or part numbers"))
    for m in list(re.finditer(r"(?<![A-Za-z0-9])(?:[0-9OIlS]*[OIlS][0-9OIlS]*\d|\d[0-9OIlS]*[OIlS][0-9OIlS]*)\s*(?:ms|mm|kg|kW|Hz|bar|rpm)(?![A-Za-z])",text))[:20]:
        issues.append(issue("suspect_unit_glyph","warning","Possible OCR digit/letter confusion in a unit value; raw text retained",raw=m.group(0)))
    protected=_protected_in_text(text,config["protected_patterns"])
    expected=config["pages"].get(str(row["page"]),{})
    for token in expected.get("required_tokens",[]):
        if token not in text:issues.append(issue("required_token_missing","fail","Reference token missing from OCR",raw=token))
    if expected.get("layout")=="table" and not layout["tables"]:
        issues.append(issue("expected_table_missing","fail","Reference expects a structured table"))
    if expected.get("layout")=="bilingual" and not (layout["gutter"] is not None or layout["paired_tables"]):
        issues.append(issue("expected_bilingual_missing","fail","Reference expects parallel columns"))
    part_tables=[t for t in layout["paired_tables"] if t["kind"]=="bilingual_parts"]
    if not part_tables and layout["paired_tables"] and re.search(r"spare\s*parts\s*list|spare\s*parts|零件表|备件表",text,re.I):
        issues.append(issue("part_table_header_uncertain","fail","Possible bilingual parts tables have no validated header mapping"))
    return {"status":"fail" if any(x["severity"]=="fail" for x in issues) else "review" if issues else "pass",
            "issues":issues,"layout":layout,"protected_tokens":protected,
            "domain_terms":[t for t in config["terms"] if t.casefold() in text.casefold()],
            "metrics":{"words":len(words),"characters":nonspace,"confidence":result.get("ocr_confidence"),
                       "source_ink_fraction":geometry.get("ink_fraction"),"table_count":len(layout["tables"]),
                       "bilingual_pairs":sum(p["status"]=="paired" for p in layout["bilingual_rows"]),
                       "bilingual_part_tables":len(part_tables),
                       "matched_part_rows":sum(r.get("part",{}).get("status")=="match" for t in part_tables for r in t["rows"])}}

def choose_attempt(first,second):
    """Choose the better actual OCR attempt, never edit either attempt's text."""
    def score(a):
        failures=sum(x["severity"]=="fail" for x in a["issues"])
        critical=sum(x["code"] in ("required_token_missing","nonblank_no_text","ocr_engine_error","invalid_ocr_layer") for x in a["issues"])
        metrics=a["metrics"]
        return (-critical,metrics.get("bilingual_part_tables",0),metrics.get("matched_part_rows",0),-failures,metrics["table_count"],metrics["confidence"] or 0,metrics["words"])
    if (first["metrics"].get("bilingual_part_tables",0)>second["metrics"].get("bilingual_part_tables",0)
        or first["metrics"].get("table_count",0)>second["metrics"].get("table_count",0)):
        chosen=0
    else:chosen=1 if score(second)>score(first) else 0
    # Audit protected tokens that differ between attempts. Do not silently normalize.
    a={x["raw"] for x in first["protected_tokens"]};b={x["raw"] for x in second["protected_tokens"]}
    change=issue("protected_token_attempt_disagreement","warning","OCR attempts disagree on protected raw tokens; verify original",
                 initial_only=sorted(a-b)[:100],retry_only=sorted(b-a)[:100]) if a!=b else None
    return chosen,change

def sha256_file(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as fp:
        for part in iter(lambda:fp.read(1024*1024),b""):h.update(part)
    return h.hexdigest()

def engine_signature(executable,language):
    version=subprocess.run([executable,"--version"],capture_output=True,text=True,check=True).stdout
    output=subprocess.run([executable,"--list-langs"],capture_output=True,text=True,check=True).stdout
    match=re.search(r'in "([^"]+)"',output)
    tess=Path(match.group(1)) if match else None
    models={}
    if tess:
        for lang in language.split("+"):
            p=tess/(lang+".traineddata")
            if p.is_file():models[lang]=sha256_file(p)
    binary=shutil.which(executable)
    return {"version":version.splitlines()[0],"executable_sha256":sha256_file(binary) if binary and Path(binary).is_file() else None,"models":models,"language":language}

def cache_key(image,settings):
    return hashlib.sha256(json.dumps({"schema":CACHE_SCHEMA,"image":sha256_file(image),"settings":settings},
                                      sort_keys=True,separators=(",",":")).encode()).hexdigest()

def cache_load(cache,key,base):
    if not cache:return None
    folder=Path(cache)/key
    try:
        record=json.loads((folder/"result.json").read_text(encoding="utf-8"))
        layer=folder/"layer.pdf"
        if record.get("key")!=key or sha256_file(layer)!=record["layer_sha256"]:return None
        result=record["result"]
        if result.get("ocr_status")!="ok" or not result.get("ocr_words"):return None
        shutil.copyfile(layer,str(base)+".pdf")
        return {**result,"cache_hit":True}
    except (OSError,ValueError,KeyError,TypeError):return None

def cache_save(cache,key,base,result):
    if not cache or result.get("ocr_status")!="ok" or result.get("layer_invalid"):return
    root=Path(cache);root.mkdir(parents=True,exist_ok=True)
    folder=root/key
    # A corrupted entry should not poison runs; atomic replace the two files under a unique staging directory.
    with tempfile.TemporaryDirectory(prefix=".staging-",dir=root) as tmp:
        tmp=Path(tmp);layer=tmp/"layer.pdf";shutil.copyfile(str(base)+".pdf",layer)
        (tmp/"result.json").write_text(json.dumps({"key":key,"layer_sha256":sha256_file(layer),"result":{k:v for k,v in result.items() if k!="cache_hit"}},ensure_ascii=False),encoding="utf-8")
        folder.mkdir(exist_ok=True)
        os.replace(layer,folder/"layer.pdf");os.replace(tmp/"result.json",folder/"result.json")

def _write_csv(path,keys,rows):
    with Path(path).open("w",encoding="utf-8-sig",newline="") as fp:
        w=csv.DictWriter(fp,fieldnames=keys,extrasaction="ignore");w.writeheader()
        for r in rows:w.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()})

def write_reports(out,rows,document_issues):
    out=Path(out)
    results=[]
    for r in rows:
        results.append({"page":r["page"],"type":r["type"],"status":r["qc"]["status"],"issues":r["qc"]["issues"],
                        "attempts":r["attempts"],"selected_attempt":r.get("selected_attempt"),"metrics":r["qc"]["metrics"],
                        "output_text_verified":r.get("output_text_verified"),"split_file":r.get("split_file"),"split_page":r.get("split_page")})
    counts=collections.Counter(r["status"] for r in results)
    report={"schema":1,"page_count":len(results),"counts":dict(counts),"document_issues":document_issues,
            "retried_pages":[r["page"] for r in results if len(r["attempts"])>1],
            "failed_pages":[r["page"] for r in results if r["status"]=="fail"],"pages":results}
    (out/"qc_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    _write_csv(out/"qc_pages.csv",["page","type","status","selected_attempt","attempt_count","confidence","words","output_text_verified","split_file","split_page","issue_codes"],
               [{**r,"attempt_count":len(r["attempts"]),"confidence":r["metrics"]["confidence"],"words":r["metrics"]["words"],"issue_codes":[i["code"] for i in r["issues"]]} for r in results])
    _write_csv(out/"qc_issues.csv",["page","type","severity","code","detail","evidence"],
               [{"page":r["page"],"type":r["type"],**i,"evidence":{k:v for k,v in i.items() if k not in ("severity","code","detail")}} for r in results for i in r["issues"]]+
               [{"page":"","type":"document",**i,"evidence":{k:v for k,v in i.items() if k not in ("severity","code","detail")}} for i in document_issues])
    tables=[];paired=[];bilingual=[];unruled=[]
    for r in rows:
        layout=r.get("layout",{})
        for t in layout.get("tables",[]):
            for rr in t["rows"]:
                for c in rr["cells"]:tables.append({"page":r["page"],"grid":t["grid_id"],"row":rr["row"],**c})
        for t in layout.get("paired_tables",[]):
            for rr in t["rows"]:
                paired.append({"page":r["page"],"left_grid":t["left_grid"],"right_grid":t["right_grid"],"kind":t["kind"],**rr,**rr.get("part",{})})
        for candidate in layout.get("unruled_columns",[]):
            for role in ("description_lines","code_lines"):
                for line in candidate[role]:unruled.append({"page":r["page"],"side":candidate["side"],"role":role,"method":candidate["method"],**line})
        for rr in layout.get("bilingual_rows",[]):
            bilingual.append({"page":r["page"],"status":rr["status"],"left_text_raw":(rr["left"] or {}).get("text",""),
                             "right_text_raw":(rr["right"] or {}).get("text",""),"left_bbox":(rr["left"] or {}).get("bbox"),"right_bbox":(rr["right"] or {}).get("bbox"),"translation_check":rr.get("translation_check","")})
    _write_csv(out/"table_cells.csv",["page","grid","row","column","bbox","text","mean_confidence","word_indices"],tables)
    _write_csv(out/"paired_table_rows.csv",["page","left_grid","right_grid","kind","left_row","right_row","alignment","left_position_raw","right_position_raw","left_description_raw","right_description_raw","left_part_number_raw","right_part_number_raw","status","position_status","left_cells","right_cells"],paired)
    _write_csv(out/"bilingual_rows.csv",["page","status","left_text_raw","right_text_raw","left_bbox","right_bbox","translation_check"],bilingual)
    _write_csv(out/"unruled_column_candidates.csv",["page","side","role","method","bbox","text","word_indices"],unruled)
    md=["## TechDoc PDF OCR QC","",f"Pages: {len(results)} · Pass: {counts['pass']} · Review: {counts['review']} · Fail: {counts['fail']} · Retried: {len(report['retried_pages'])}",""]
    if document_issues:
        md+=["Document issue codes: "+", ".join(x["code"] for x in document_issues),""]
        for i in document_issues:
            pages=i.get("missing_pages",i.get("pages",[]))
            if pages:md+=["Missing/referenced pages: "+", ".join(str(p) for p in pages),""]
    md+=["| Page | Category | QC | Attempts (DPI) | Issue codes |","|---:|---|---|---|---|"]
    listed=[r for r in results if r["status"]=="fail" or len(r["attempts"])>1]
    for r in listed:
        md.append(f"| {r['page']} | {r['type']} | {r['status']} | "+", ".join(str(a.get("dpi","native")) for a in r["attempts"])+" | "+", ".join(sorted({i["code"] for i in r["issues"]}|{i["code"] for a in r["attempts"] for i in a.get("issues",[])}))+" |")
    if not listed:md.append("| — | — | No failed/retried pages | — | — |")
    md+=["","Review all warnings and original diagrams before engineering use. Detailed local reports: qc_report.json, qc_pages.csv, qc_issues.csv.",""]
    markdown="\n".join(md)
    (out/"qc_summary.md").write_text(markdown,encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as fp:fp.write(markdown)
    return report
