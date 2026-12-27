"""Source-linked retrieval, table cells and original drawing tiles. No automatic corrections."""
from __future__ import annotations

from collections import defaultdict, Counter
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess

import fitz
import numpy as np
from PIL import Image
from scipy import ndimage

import techdoc_qc as qc


def clean(text):
    """Create a separate retrieval string, never a replacement for source evidence."""
    s = re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])', '', text)
    s = re.sub(r'\\(?:text|mathrm)\{([^{}\n]*)\}', r'\1', s)
    symbols = {'times': '×', 'pm': '±', 'le': '≤', 'ge': '≥',
               'leq': '≤', 'geq': '≥', 'circ': '°'}
    s = re.sub(r'\\(times|pm|leq?|geq?|circ)(?![a-zA-Z])', lambda m: symbols[m[1]], s)
    s = re.sub(r"(?<=\w)-\n(?=[a-z])", "", s)
    return re.sub(r'\$([^$\n]*\d[^$\n]*)\$', r'\1', s).strip()


def positions(words, size):
    """Extract numbered callouts on a common baseline, retaining unmatched sides."""
    ws = qc.normalized_words(words, size)
    by_index = {w["index"]: w for w in ws}
    for line in qc._lines(ws):
        line_words = [by_index[i] for i in line["word_indices"]]
        for i, w in enumerate(line_words):
            if not re.fullmatch(r'pos[.:]?', w['text'], re.I) or i+1 >= len(line_words):
                continue
            n = line_words[i+1]
            if not re.fullmatch(r'\d{1,3}[:.：]?', n['text']) or n['bbox'][0]-w['bbox'][2] > .16:
                continue
            yield dict(bbox=line['bbox'], raw=line['text'], position=n['text'],
                       left=clean(' '.join(t['text'] for t in line_words[:i])),
                       right=clean(' '.join(t['text'] for t in line_words[i+2:])))


def boundaries(mask, x0, x1, y0, y1):
    """Probe one column at a time. Partial rules delimit subcells of a merged row."""
    crop = mask[y0:y1, x0:x1]
    if min(crop.shape) < 6:
        return []
    stripe = ndimage.maximum_filter1d(crop, 5, axis=0)
    return [int(i+y0) for i in qc._centers(stripe.mean(axis=1) > .84, gap=4)]


def _verticals(mask):
    # Long slanted rules can move by several pixels between top and bottom.
    h, w = mask.shape
    seg = ndimage.minimum_filter1d(mask, max(16, int(.027*h)), axis=0)
    seg = ndimage.maximum_filter1d(seg, max(16, int(.027*h)), axis=0)
    best = (0, [], 0)
    y = np.arange(h)
    for delta in range(-int(.025*w), int(.025*w)+1, 2):
        shift = np.rint((y/h-.5)*delta).astype(int)
        a = seg[y[:, None], (np.arange(w)[None, :]+shift[:, None]) % w]
        score = ndimage.maximum_filter1d(a, 4, axis=1).mean(axis=0)
        xs = qc._centers(score > .39, gap=4)
        if len(xs) not in (8, 9, 10):
            continue
        xs = [int(i) for i in xs if .035*w < i < .97*w]
        if len(xs) < 8:
            continue
        edges = xs[:4]+xs[-4:]
        gaps = np.diff(edges)
        if min(gaps) < .008*w or not all(.10*w < gaps[j] < .16*w for j in (0,1,2,4,5,6)):
            continue
        strength = sum(score[i] for i in edges)
        if strength > best[0]:
            best = (strength, edges, delta)
    return best[1:]


def table_geometry(row, im):
    """Identify paired ruled panels. Do not extrapolate the missing half of a table."""
    mask = np.asarray(im) < 165
    h, w = mask.shape
    grids = []
    for g in row["source_geometry"]["grids"]:
        xs = g['x_edges']
        if len(xs)==8 and xs[4]-xs[3]<.055:
            halves = [xs[:4],xs[4:]]
        else:
            halves = [xs]
        for x in halves:
            if len(x)==4 and .28 < x[-1]-x[0] < .49:
                grids.append((x,g['y_edges']))
    pairs = [(a,b) for a in grids for b in grids if 0 < b[0][0]-a[0][-1] < .08
             and max(abs(a[1][i]-b[1][i]) for i in (0,-1)) < .02]
    shift = 0
    if pairs:
        halves = max(pairs, key=lambda ab: ab[0][1][-1]-ab[0][1][0])
    elif re.search(r'\b(?:remedy|alarm list|fault cause)\b|报警列表|补救', clean(row['ocr_text']), re.I):
        xs, shift = _verticals(mask)
        if len(xs)!=8:
            return []
        y = np.arange(h)
        mask = mask[y[:, None], (np.arange(w)[None, :]+np.rint((y/h-.5)*shift).astype(int)[:,None])%w]
        halves = []
        for xx in (xs[:4],xs[4:]):
            lines = boundaries(mask,xx[0]+3,xx[3]-3,int(.12*h),int(.88*h))
            if len(lines)<3:
                return []
            halves.append(([v/w for v in xx],[v/h for v in lines]))
    else:
        return []
    panels = []
    for xs, ys in halves:
        cols = []
        for x0,x1 in zip(xs,xs[1:]):
            y0,y1 = round(ys[0]*h),round(ys[-1]*h)
            cuts = boundaries(mask,round(x0*w)+4,round(x1*w)-4,max(0,y0-6),min(h,y1+7))
            if len(cuts)<3 or abs(cuts[0]-y0)>7 or abs(cuts[-1]-y1)>7:
                return []
            cols.append([v/h for v in cuts])
        # Narrow position columns can mistake the heading glyphs for a rule.
        if xs[1]-xs[0] < .10:
            cols[0] = [v for v in cols[0] if any(abs(v-u)<.004 for u in cols[1])]
            if len(cols[0])<3:
                return []
        panels.append(dict(xs=xs, cuts=cols, shear=shift/w))
    if not pairs:
        # Exclude running title rules spanning the full page above both panels.
        for panel in panels:
            for cuts in panel['cuts']:
                while len(cuts)>3 and cuts[1]-cuts[0]<.019:
                    cuts.pop(0)
    return panels


def crop_cells(im, panel, column):
    """Stack the individual cell images with padding to prevent cross-column reads."""
    w,h = im.size
    x0,x1 = panel['xs'][column:column+2]
    cuts = panel['cuts'][column]
    crops = []
    for lo,hi in zip(cuts,cuts[1:]):
        dx = ((lo+hi)/2-.5)*panel['shear']
        box = [x0+dx,lo,x1+dx,hi]
        a,b,c,d = [round(v*m) for v,m in zip(box,(w,h,w,h))]
        # Remove ruled borders only on the OCR copy.
        src = np.asarray(im.crop((a,b,c,d))).copy()
        for arr in (src,src.T):
            k = min(9,len(arr)//5)
            for end in (arr, arr[::-1]):
                bars = np.flatnonzero((end[:k]<170).mean(axis=1)>.55)
                end[:(int(bars[-1])+1 if len(bars) else min(k,2))] = 255
        if column == 0 and x1-x0 < .1 and lo != cuts[0]:
            margin = int(.19*src.shape[1])
            src = src[:,margin:-margin]
        # Remove surviving scan borders in the margin, keep a raw reference.
        if x1-x0 > .1 and hi-lo>.03:
            src[:,:6] = 255
            src[:,-6:] = 255
        crops.append((box,Image.fromarray(src)))
    strip = Image.new("L",(max(c.width for _,c in crops)+36,sum(c.height+24 for _,c in crops)+12),255)
    idx = []
    y = 12
    for box, c in crops:
        strip.paste(c,(18,y))
        idx.append(dict(bbox=box,top=y,bottom=y+c.height,raw='',confidence=None))
        y += c.height+24
    return strip,idx


def recognize(strip, idx, lang, exe, signature, cache):
    buf = io.BytesIO()
    strip.save(buf,format="PNG")
    data = buf.getvalue()
    key = hashlib.sha256(data+json.dumps([signature,lang,"cell-strip-2"],sort_keys=True).encode()).hexdigest()
    path = cache/(key+'.tsv') if cache is not None else None
    if path and path.is_file():
        tsv = path.read_text(encoding='utf-8')
    else:
        command = [exe,'stdin','stdout','--dpi','300','-l',lang,'--psm','6','tsv']
        run = subprocess.run(command, input=data, capture_output=True, timeout=120,
                             env=dict(os.environ,OMP_THREAD_LIMIT='1'),check=True)
        tsv = run.stdout.decode('utf-8')
        if path:
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(tsv,encoding='utf-8')
    words = defaultdict(list)
    for w in csv.DictReader(io.StringIO(tsv),delimiter='\t',quoting=csv.QUOTE_NONE):
        if w['level']!='5' or not (w['text'] or '').strip():
            continue
        y = int(w['top'])
        end = y+int(w['height'])
        for i,cell in enumerate(idx):
            if cell['top']<= (y+end)/2 <cell['bottom']:
                if y < cell['top']-4 or end > cell['bottom']+4:
                    cell['crossing'] = True
                words[i].append(w)
                break
    for i,cell in enumerate(idx):
        lines = defaultdict(list)
        for w in words[i]:
            lines[(w['block_num'],w['par_num'],w['line_num'])].append(w['text'])
        cell['raw'] = '\n'.join(' '.join(line) for line in lines.values())
        cell['text'] = clean(cell['raw']).replace('\n',' ')
        if words[i]:
            cell['confidence'] = round(sum(float(w['conf']) for w in words[i])/len(words[i]),1)
        del cell['top'],cell['bottom']
    return idx


def cell_tables(im, panels, language, exe, signature, cache):
    result = []
    for side,panel in enumerate(panels):
        cols = []
        for col in range(3):
            # Mixed-language recognition is kept for every column that may contain prose.
            lang = language
            if set(language.split('+'))=={'chi_sim','eng'} and (side==0 or (col in (0,2) and panel['xs'][1]-panel['xs'][0]<.1)):
                lang = 'eng'
            elif side==1 and set(language.split('+'))=={'chi_sim','eng'}:
                lang = 'chi_sim+eng'
            strip,idx = crop_cells(im,panel,col)
            cols.append(recognize(strip,idx,lang,exe,signature,cache))
        result.append(cols)
    return result


def table_records(tables):
    """Associate cells by geometric containment. Keep ambiguous subdivisions unpaired."""
    if len(tables)!=2:
        return
    header = ' '.join(col[0]['text'] for col in tables[0]).casefold()
    kind = 'parallel'
    if re.search(r'\bpos',header) and 'part' in header and 'desc' in header:
        kind = 'parts'
    elif 'cause' in header and 'remedy' in header:
        kind = 'alarm' if 'alarm' in header else 'fault'
    for side,cols in enumerate(tables):
        for i,anchor in enumerate(cols[0][1:],1):
            lo,hi = anchor['bbox'][1::2]
            group = [[anchor]]
            for col in cols[1:]:
                group.append([c for c in col[1:] if lo-.004<=c['bbox'][1] and c['bbox'][3]<=hi+.004])
            flags = []
            if any(not col or any(not c['text'] or c.get('crossing') for c in col) for col in group):
                flags.append('incomplete_or_ambiguous')
            if any(len(col)>1 for col in group):
                flags.append('multiple_subcells')
            if kind=='parts' and len(group[2])==1:
                other = [c for c in tables[1-side][2][1:] if abs(c['bbox'][1]-lo)<.005 and abs(c['bbox'][3]-hi)<.005]
                other_pos = [c for c in tables[1-side][0][1:] if abs(c['bbox'][1]-lo)<.005 and abs(c['bbox'][3]-hi)<.005]
                if len(other_pos)!=1 or not anchor['text'].isdigit() or other_pos[0]['text']!=anchor['text']:
                    flags.append('position_unconfirmed')
                value = group[2][0]['text']
                if not re.fullmatch(r'[0-9A-Za-z./_-]{4,40}',value) or not any(c.isdigit() for c in value):
                    flags.append('reference_or_uncertain')
                elif len(other)!=1 or value!=other[0]['text']:
                    flags.append('part_unconfirmed')
                else:
                    flags.append('same_text_both_sides')
            yield dict(kind=kind,side=side,row=i,columns=group,flags=flags,
                       bbox=[anchor['bbox'][0],lo,cols[2][0]['bbox'][2],hi])


def retrieval_blocks(row):
    """Keep each column and each ruled row separate, with links to its original boxes."""
    if row['type']=='electrical':
        return
    for block in row['layout']['blocks']:
        region = block['region']
        if region in ('header','footer','gutter_unassigned'):
            continue
        group = []
        for line in block['lines']+[None]:
            if line and line['text'].strip() in {'A','>','|','。'} and row['type'] in ('text','illustrated'):
                continue
            if group and (not line or line['bbox'][1]-group[-1]['bbox'][3]>.013 or
                          len(group)>=7 or re.search(r'[。！？.!?]$',group[-1]['text'])):
                txt = clean('\n'.join(g['text'] for g in group)).replace('\n',' ')
                yield dict(region=region,text=txt,bbox=qc._union([g['bbox'] for g in group]))
                group = []
            if line:
                group.append(line)
    for tbl in row['layout']['tables']:
        for rr in tbl['rows']:
            yield dict(region='grid',text=' | '.join(clean(c['text']) for c in rr['cells']),
                       bbox=rr['bbox'],grid=tbl['grid_id'],row=rr['row'])


def tiles(doc, target, rows):
    """Copy original PDF artwork, preserving full sheets and overlapping detail crops."""
    links = {}
    with fitz.open() as dest:
        toc = []
        for r in rows:
            if r['type'] not in ('electrical','mechanical'):
                continue
            n = r['page']
            src = doc[n-1]
            if src.rotation:
                src.remove_rotation()
            rect = src.rect
            links[n] = []
            toc.append([1,f"Source p. {n}",len(dest)+1])
            for label,coords in [('NW',(0,0,.54,.54)),('NE',(.46,0,1,.54)),
                                 ('SW',(0,.46,.54,1)),('SE',(.46,.46,1,1)),
                                 ('Bottom',(0,.81,1,1))]:
                clip = fitz.Rect(*[v*m for v,m in zip(coords,[rect.width,rect.height]*2)])
                p = dest.new_page(width=clip.width,height=clip.height)
                p.show_pdf_page(p.rect,doc,n-1,clip=clip)
                toc.append([2,label,len(dest)])
                links[n].append(dict(region=label,page=len(dest),bbox=coords))
        if len(dest):
            dest.set_toc(toc)
            dest.save(target,garbage=3,deflate=True)
    return links


def _jsonl(path, items):
    with path.open('w',encoding='utf-8') as stream:
        for item in items:
            print(json.dumps(item,ensure_ascii=False),file=stream)


def _csv(path, rows, keys):
    with path.open('w',encoding='utf-8-sig',newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(keys)
        for item in rows:
            values = []
            for key in keys:
                v = item.get(key,'')
                if isinstance(v,(list,dict)):
                    v = json.dumps(v,ensure_ascii=False)
                if isinstance(v,str) and v.lstrip().startswith(('=', '+', '-', '@')):
                    v = "'"+v
                values.append(v)
            writer.writerow(values)


def _render(page, longest):
    scale = longest/max(page.rect.width,page.rect.height)
    pix = page.get_pixmap(matrix=fitz.Matrix(scale,scale),colorspace=fitz.csGRAY,alpha=False)
    return Image.frombytes('L',(pix.width,pix.height),pix.samples)


def _risk_tokens(r):
    patterns = {
        'drawing_label':r'(?<![A-Za-z0-9])[-+]?(?:[A-Z]{1,3}\d{1,4})(?:[:.][A-Z0-9]{1,5})?(?![A-Za-z0-9])',
        'identifier':r'(?<![A-Za-z0-9])(?=[A-Za-z0-9]{6,30}(?![A-Za-z0-9]))(?=[A-Za-z0-9]*\d{3})[A-Za-z0-9]+',
        'state_code':qc.PROTECTED['state_code'],
        'unit':qc.PROTECTED['unit'],
        'range':r'\d+(?:[.,]\d+)?\s*[-−–—~～…至]\s*\d+(?:[.,]\d+)?\s*(?:mm|kg|°C|V|s|Hz|bar|%)',
        'engineering':r'[Øø⌀Φφ±≤≥°×]\s*\d+(?:[.,]\d+)?',
        'switch_position':r'(?:位置|锁定在|position)\s*["“‘「\x27][^"”’」\x27\n]{0,5}["”’」\x27]',
    }
    seen = set()
    for line in qc._lines(qc.normalized_words(r['ocr_words'],r['ocr_image_size'])):
        s = clean(line['text'])
        for kind,pat in patterns.items():
            if kind=='drawing_label' and r['type'] not in ('mechanical','electrical'):
                continue
            for m in re.finditer(pat,s):
                value = m.group()
                if (kind,value) not in seen:
                    seen.add((kind,value))
                    yield dict(category=kind,value=value,bbox=line['bbox'],context=line['text'])


def export(out, meta, *, deep=False, exe='tesseract', cache=None, draw=False):
    """Generate derived files only. Preserve all original evidence, including failed OCR."""
    out = Path(out)
    rows = meta['pages']
    language = meta['language']
    signature = qc.engine_signature(exe,language) if deep else None
    chunks, risks, tables, calls, raw, problems = [],[],[],[],[],[]
    last = {}
    with fitz.open(out/'searchable.pdf') as doc:
        if len(doc)!=len(rows):
            raise ValueError('Index and PDF page count differ')
        links = tiles(doc,out/'drawing_tiles.pdf',rows) if draw else {}
        for r in rows:
            n = r['page']
            ref = dict(source=meta['source'],source_sha256=meta['source_sha256'],page=n,
                       pdf=f'searchable.pdf#page={n}',qc=r['qc']['status'],verified=False)
            def append_chunk(block):
                if block['text'].strip(' |\n'):
                    chunks.append({**ref,**block,'use':'retrieval_only'})
            for item in _risk_tokens(r):
                risks.append({**ref,**item})
            for issue in r['qc']['issues']:
                if issue['code'] in ('source_review_required','switch_position_conflict','timing_translation_review','empty_state_value','math_markup_residue','part_position_mismatch',
                                     'part_description_empty','part_number_mismatch','possible_translation_difference',
                                     'part_number_missing','state_code_line_fragment'):
                    risks.append({**ref,'category':issue['code'],'value':issue.get('raw',''),'context':issue})
            for call in positions(r['ocr_words'],r['ocr_image_size']) if r['type']!='electrical' else ():
                calls.append({**ref,**call})
                append_chunk(dict(region='position',text=f"{call['left']} | Pos. {call['position']} | {call['right']}",bbox=call['bbox']))
            if deep and r['type']!='electrical' and len(re.findall(r'\bpos\b',r['ocr_text'],re.I))>=2:
                try:
                    extracted = reread_positions(r,_render(doc[n-1],3500),language,exe,signature,cache)
                    for c in extracted:
                        calls.append({**ref,**c})
                        risks.append({**ref,'category':'position','value':c['position'],'context':c,'bbox':c['bbox']})
                        append_chunk(dict(region='anchor_crop',text=f"{c['left']} | {c['position_ocr']} | {c['right']}",bbox=c['bbox']))
                except (subprocess.SubprocessError,OSError,ValueError) as e:
                    problems.append(dict(page=n,error=str(e)))
            if r['type'] in ('mechanical','electrical'):
                risks.append({**ref,'category':'drawing','value':r['type'],'tiles':links.get(n,[]),
                              'context':'Check original diagram. Topology not extracted.'})
            if r['type']=='electrical':
                append_chunk(dict(region='drawing_labels',text=r['ocr_text'],bbox=[0,0,1,1]))
            records = []
            if deep and r['type']!='electrical' and (r['source_geometry']['grids'] or
                    re.search(r'\bremedy\b|报警列表|补救',clean(r['ocr_text']),re.I)):
                p = doc[n-1]
                panels = table_geometry(r,_render(p,1600))
                if panels:
                    try:
                        cells = cell_tables(_render(p,3500),panels,language,exe,signature,cache)
                        raw.append({**ref,'panels':panels,'cells':cells})
                        records = list(table_records(cells))
                    except (subprocess.SubprocessError,OSError,ValueError) as e:
                        problems.append(dict(page=n,error=str(e)))
            for rec in records:
                item = {**ref,**rec}
                key = (rec['side'],rec['kind'])
                prev = last.get(key)
                if rec['kind']!='parallel' and prev and prev[0]==n-1 and abs(prev[1]-rec['bbox'][0])<.08:
                    item['possible_previous_page'] = n-1
                tables.append(item)
                cols = [' / '.join(c['text'] for c in col) for col in rec['columns']]
                append_chunk(dict(region=rec['kind'],bbox=rec['bbox'],text=' | '.join(cols),
                                  side=rec['side'],row=rec['row']))
                risks.append({**ref,'category':rec['kind']+'_row','value':cols[2] if rec['kind']=='parts' else cols[0],
                              'context':cols,'bbox':rec['bbox'],'flags':rec['flags']})
            for rec in records:
                last[(rec['side'],rec['kind'])] = (n,rec['bbox'][0])
            for b in retrieval_blocks(r):
                if records and b['region']=='grid' and any(qc._intersection(b['bbox'],rec['bbox'])>0 for rec in records):
                    continue
                append_chunk(b)
    groups = defaultdict(set)
    for item in risks:
        if item["category"]=="identifier":
            groups[item["value"].translate(str.maketrans("DOIl","0011"))].add(item["value"])
    for item in risks:
        if item["category"]=="identifier":
            variants = groups[item["value"].translate(str.maketrans("DOIl","0011"))]
            if len(variants)>1:
                item["flags"]=["confusable_identifiers", *sorted(variants)]
    _jsonl(out/'retrieval.jsonl',chunks)
    _jsonl(out/'critical_fields.jsonl',risks)
    _jsonl(out/'cell_evidence.jsonl',raw)
    _jsonl(out/'table_records.jsonl',tables)
    _csv(out/'critical_fields.csv',risks,['page','category','value','context','flags','bbox','pdf','qc','verified'])
    _csv(out/'table_records.csv',[{**t,**{f'column_{i+1}':[c['text'] for c in col] for i,col in enumerate(t['columns'])}} for t in tables],
         ['page','kind','side','row','column_1','column_2','column_3','flags','possible_previous_page','pdf','verified'])
    _csv(out/'positions.csv' ,calls,['page','position','left','right','raw','method','position_ocr','right_ocr','bbox','pdf','verified'])
    _csv(out/'drawing_map.csv',[dict(page=n,**{'tile_page':t['page'],'region':t['region'],'bbox':t['bbox']})
         for n,v in links.items() for t in v],['page','tile_page','region','bbox'])
    report = dict(retrieval_chunks=len(chunks),field_reviews=len(risks),categories=dict(Counter(r['category'] for r in risks)),
                  table_pages=[x['page'] for x in raw],position_candidates=len(calls),drawings=len(links),
                  tiles=sum(map(len,links.values())),errors=problems)
    (out/'evidence_summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report


def reread_positions(row, im, language, exe, signature, cache):
    """Only use repeated, aligned Pos. anchors. Never fill missing numbers by sequence."""
    ws = qc.normalized_words(row['ocr_words'],row['ocr_image_size'])
    by_id = {w['index']:w for w in ws}
    anchors = []
    for line in qc._lines(ws):
        words = [by_id[i] for i in line['word_indices']]
        for i,w in enumerate(words):
            if re.fullmatch(r'pos[.:]?',w['text'],re.I) and .2<w['bbox'][0]<.75:
                anchors.append((w,line,words[:i]))
    out = []
    for a,line,left in anchors:
        x,y = a['bbox'][0],qc._center(a)[1]
        close = [abs(qc._center(b)[1]-y) for b,_,_ in anchors
                 if b is not a and abs(b['bbox'][0]-x)<.015 and .011<abs(qc._center(b)[1]-y)<.035]
        if not close:
            continue
        half = min(.014,min(close)*.49)
        out.append(dict(bbox=[0,y-half,1,y+half],raw=line['text'],x=x,
                        left=clean(' '.join(w['text'] for w in left)),method='anchor_crop'))
    if not out:
        return []
    for key in ['position','right']:
        lang = 'eng' if key=='position' else 'chi_sim'
        if lang not in language.split('+'):
            lang = language
        crops = []
        for c in out:
            x = c['x']
            x0,x1 = (x-.01,x+.166) if key=='position' else (x+.166,.96)
            lo,hi = c['bbox'][1::2]
            crops.append(im.crop((int(x0*im.width),int(lo*im.height),int(x1*im.width),int(hi*im.height))))
        strip = Image.new('L',(max(p.width for p in crops)+24,sum(p.height+10 for p in crops)+10),255)
        y,idx = 10,[]
        for p in crops:
            strip.paste(p,(12,y))
            idx.append(dict(top=y,bottom=y+p.height))
            y += p.height+10
        for c,result in zip(out,recognize(strip,idx,lang,exe,signature,cache)):
            val = result['text']
            c[key+'_ocr'] = val
            if key=='position':
                m = re.fullmatch(r'(?i)pos[.:]?\s*(\d{1,3})[:.：]?',val)
                c[key] = m[1] if m and not result.get('crossing') else ''
            else:
                c[key] = val
    return out
