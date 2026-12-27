"""Synthetic regression analogues of review, table and text problem pages."""
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import fitz
from PIL import Image,ImageDraw
import techdoc_qc as qc
import techdoc_index as ti

def word(text,x,y,width=.05,height=.018,line=(1,1,1),conf=95):
    return {"text":text,"confidence":conf,"box_px":[round(x*1000),round(y*1000),round(width*1000),round(height*1000)],"line":list(line)}

def grid(x0,x1):
    return {"x_edges":[x0,x0+.065,x1-.10,x1],"y_edges":[.2,.25,.30,.35],"bbox":[x0,.2,x1,.35],"method":"ruled_grid"}

class QCLayoutTests(unittest.TestCase):
    def test_review_blank_missing_and_markup(self):
        conf=qc.read_config();row={"page":355,"type":"review","native_text":""}
        empty={"ocr_status":"no_text","ocr_words":[],"ocr_text":""}
        blank=qc.assess(row,empty,{"blank_candidate":True,"ink_fraction":0},conf,"eng")
        self.assertEqual(blank["status"],"review")
        self.assertIn("blank_source_candidate",[i["code"] for i in blank["issues"]])
        nonblank=qc.assess(row,empty,{"blank_candidate":False,"ink_fraction":.12},conf,"eng")
        self.assertEqual(nonblank["status"],"fail")
        self.assertIn("nonblank_no_text",[i["code"] for i in nonblank["issues"]])
        raw="NMT_GS_READY <div> unexpected &nbsp; 5–10 kg 0~F"
        q=qc.assess(row,{"ocr_status":"ok","ocr_text":raw,"ocr_words":[],"ocr_confidence":90},
                    {"blank_candidate":False,"ink_fraction":.12},conf,"eng")
        self.assertIn("code_residue_candidate",[i["code"] for i in q["issues"]])
        self.assertTrue(any(t["raw"]=="NMT_GS_READY" for t in q["protected_tokens"]))
        self.assertTrue(any(t["raw"]=="5–10" for t in q["protected_tokens"]))
        self.assertTrue(any(t["raw"]=="10 kg" for t in q["protected_tokens"]))
        self.assertTrue(any(t["raw"]=="0~F" for t in q["protected_tokens"]))

    def test_table_geometry_and_mismatched_bilingual_parts(self):
        g1,g2=grid(.08,.48),grid(.52,.92)
        words=[word("Pos.",.09,.215,.03),word("no",.12,.215,.015),word("Description",.17,.215,.105),
               word("Part no.",.395,.215,.065),word("位置",.53,.215,.04),word("描述",.61,.215,.04),word("料号",.84,.215,.04),
               word("1",.10,.264,.01),word("Drive",.16,.264),word("AB-12001",.392,.264,.075),
               word("1",.54,.264,.01),word("传动",.61,.264),word("AB-12001",.832,.264,.075),
               word("2",.10,.315,.01),word("Roller",.16,.315),word("AB-12002",.392,.315,.075),
               word("2",.54,.315,.01),word("滚筒",.61,.315),word("AB-12O02",.832,.315,.075),
               word("CROSSING",.35,.315,.08)]
        result={"ocr_status":"ok","ocr_confidence":95,"ocr_text":" ".join(w["text"] for w in words),"ocr_words":words,"ocr_image_size":[1000,1000]}
        info=qc.assess({"page":1,"type":"table"},result,{"grids":[g1,g2],"blank_candidate":False,"ink_fraction":.2},qc.read_config(),"eng+chi_sim")
        self.assertEqual(info["status"],"fail")
        self.assertIn("part_number_mismatch",[x["code"] for x in info["issues"]])
        self.assertIn("table_column_or_row_crossing",[x["code"] for x in info["issues"]])
        pair=info["layout"]["paired_tables"][0]
        self.assertEqual(pair["kind"],"bilingual_parts")
        parts=[x["part"] for x in pair["rows"] if "part" in x]
        self.assertEqual(parts[0]["left_part_number_raw"],"AB-12001")
        self.assertEqual(parts[1]["right_part_number_raw"],"AB-12O02")
        self.assertEqual(parts[1]["status"],"mismatch")
        self.assertNotIn("CROSSING",parts[1]["left_part_number_raw"])
        self.assertEqual(result["ocr_text"]," ".join(w["text"] for w in words))

    def test_text_columns_and_translation_warning(self):
        words=[]
        for i in range(10):
            y=.20+i*.04
            words.extend([word("Check",.09,y,line=(1,i,1)),word("motor",.17,y,line=(1,i,1)),word("at",.23,y,.02,line=(1,i,1)),
                          word("10 kg",.30,y,line=(1,i,1)),word("检查",.58,y,line=(1,i,1)),word("电机",.66,y,line=(1,i,1)),
                          word("20 kg" if i==2 else "10 kg",.76,y,line=(1,i,1))])
        layout=qc.layout_words(words,[1000,1000],{"grids":[]})
        self.assertIsNotNone(layout["gutter"])
        self.assertEqual(len(layout["bilingual_rows"]),10)
        self.assertTrue(any(p.get("translation_check") for p in layout["bilingual_rows"]))
        self.assertTrue(all("检查" not in p["left"]["text"] and "motor" not in p["right"]["text"] for p in layout["bilingual_rows"]))
        self.assertIn("bilingual_raw_line_mixed",[i["code"] for i in layout["issues"]])
        self.assertIn("possible_translation_difference",[i["code"] for i in layout["issues"]])
        # A missing right line must not shift subsequent rows.
        filtered=[w for w in words if not (w["box_px"][1]==280 and w["box_px"][0]>=500)]
        q=qc.layout_words(filtered,[1000,1000],{"grids":[]})
        self.assertEqual(sum(p["status"]=="unpaired" for p in q["bilingual_rows"]),1)

    def test_unruled_state_code_candidates_preserve_fragments(self):
        words=[]
        for i in range(8):
            y=.20+i*.05
            words.extend([word("LED",.10,y),word("on",.18,y),word("STATE_CODE_"+str(i),.32,y,.12),
                          word("指示",.55,y),word("灯",.64,y),word("STATE_CODE_"+str(i),.76,y,.12)])
        layout=qc.layout_words(words,[1000,1000],{"grids":[]})
        result=qc.unruled_column_candidates(words,[1000,1000],layout)
        self.assertEqual(len(result),2)
        self.assertEqual(result[0]["code_lines"][0]["text"],"STATE_CODE_0")
        self.assertEqual(result[1]["code_lines"][7]["text"],"STATE_CODE_7")

    def test_grid_from_original_pixels(self):
        im=Image.new("L",(1000,1000),255);d=ImageDraw.Draw(im)
        for x in (80,150,380,480,520,590,820,920):
            d.line((x,200,x,500),fill=0,width=3)
        for y in (200,250,300,350,400,450,500):
            d.line((80,y,480,y),fill=0,width=3);d.line((520,y,920,y),fill=0,width=3)
        geometry=qc.source_geometry(im)
        self.assertEqual(len(geometry["grids"]),2)
        self.assertEqual(len(geometry["grids"][0]["x_edges"]),4)
        self.assertFalse(geometry["blank_candidate"])

    def test_source_band_missing_and_reference(self):
        row={"page":2,"type":"text"}
        r={"ocr_status":"ok","ocr_text":"header","ocr_words":[word("header",.1,.1)],"ocr_confidence":90,"ocr_image_size":[1000,1000]}
        config=qc.read_config();config["pages"]["2"]={"required_tokens":["ABC-456"]}
        info=qc.assess(row,r,{"text_bands":[{"x":1,"y":8,"components":20}],"blank_candidate":False},config,"eng")
        self.assertIn("source_text_band_uncovered",[i["code"] for i in info["issues"]])
        self.assertIn("required_token_missing",[i["code"] for i in info["issues"]])

    def test_retry_cannot_discard_parts_semantics(self):
        evidence={"status":"fail","issues":[qc.issue("part_number_mismatch","fail")],
                  "metrics":{"table_count":2,"bilingual_part_tables":1,"matched_part_rows":10,"confidence":74,"words":120},
                  "protected_tokens":[{"raw":"AC-1002"}]}
        degraded={"status":"pass","issues":[],
                  "metrics":{"table_count":2,"bilingual_part_tables":0,"matched_part_rows":0,"confidence":90,"words":125},
                  "protected_tokens":[{"raw":"AC-100Z"}]}
        chosen,warning=qc.choose_attempt(evidence,degraded)
        self.assertEqual(chosen,0)
        self.assertEqual(warning["code"],"protected_token_attempt_disagreement")

    def test_graphic_marks_are_not_bilingual_columns(self):
        words=[]
        for i in range(10):
            y=.2+i*.055
            words.extend([word("K10",.12,y,conf=50),word("X2",.7,y,conf=50)])
        r={"ocr_status":"ok","ocr_confidence":50,"ocr_words":words,"ocr_image_size":[1000,1000],"ocr_text":"K10 X2"}
        q=qc.assess({"page":1,"type":"electrical"},r,{"blank_candidate":False,"ink_fraction":.15,"grids":[]},qc.read_config(),"eng")
        self.assertIsNone(q["layout"]["gutter"])
        self.assertEqual(q["status"],"review")
        self.assertFalse(any(i["severity"]=="fail" for i in q["issues"]))

    def test_cache_settings_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);image=p/"image.png";Image.new("L",(100,100),255).save(image)
            key=qc.cache_key(image,{"engine":"a","dpi":220})
            self.assertNotEqual(key,qc.cache_key(image,{"engine":"a","dpi":400}))
            self.assertNotEqual(key,qc.cache_key(image,{"engine":"b","dpi":220}))
            base=p/"attempt"
            with fitz.open() as d:
                q=d.new_page();q.insert_text((40,50),"SAMPLE");d.save(base.with_suffix(".pdf"))
            result={"ocr_status":"ok","ocr_words":[word("SAMPLE",.1,.1)],"ocr_text":"SAMPLE"}
            qc.cache_save(p/"cache",key,base,result)
            self.assertTrue(qc.cache_load(p/"cache",key,p/"loaded")["cache_hit"])
            (p/"cache"/key/"layer.pdf").write_bytes(b"corrupt")
            self.assertIsNone(qc.cache_load(p/"cache",key,p/"loaded2"))

@unittest.skipUnless(shutil.which("tesseract"),"Tesseract required")
class PipelineTests(unittest.TestCase):
    def scan(self,path,pages):
        with fitz.open() as doc:
            for text in pages:
                with fitz.open() as v:
                    pg=v.new_page(width=595,height=842)
                    pg.insert_text((60,100),text,fontsize=26)
                    pg.insert_text((60,650),"Footer reference 12345678",fontsize=20)
                    pix=pg.get_pixmap(matrix=fitz.Matrix(3,3),colorspace=fitz.csGRAY)
                    target=doc.new_page(width=595,height=842);target.insert_image(target.rect,stream=pix.tobytes("png"))
            doc.save(path)

    def test_retry_last_page_cache_and_step_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);src=p/"scan.pdf";self.scan(src,["MOTOR 12345678","LAST PAGE ABC-456"])
            cfg=p/"config.json";cfg.write_text(json.dumps({"expected_page_count":2,"pages":{"2":{"required_tokens":["ABC-456"]}}}))
            override=p/"override.csv";override.write_text("page,type,rotation\n1,text,0\n2,text,0\n")
            real=ti.ocr_one
            def missing_initial(task):
                if task[0]==2 and task[6]<400:
                    return 2,{"ocr_status":"no_text","ocr_text":"","ocr_words":[]}
                return real(task)
            summary=p/"step.md"
            with patch.object(ti,"ocr_one",side_effect=missing_initial),patch.dict(os.environ,{"GITHUB_STEP_SUMMARY":str(summary)}):
                r=ti.build(src,p/"first",jobs=2,cache_dir=p/"cache",correction_file=override,qc_config=cfg)
            self.assertIn(2,r["qc_retried_pages"])
            rr=json.loads((p/"first"/"qc_report.json").read_text())["pages"][1]
            self.assertEqual([x["dpi"] for x in rr["attempts"]],[220,400])
            self.assertEqual(rr["selected_attempt"],2)
            self.assertTrue(rr["output_text_verified"])
            self.assertIn("| 2 |",summary.read_text())
            self.assertIn("nonblank_no_text",summary.read_text())
            self.assertTrue((p/"first"/"paired_table_rows.csv").exists())
            with fitz.open(p/"first"/"searchable.pdf") as d:
                self.assertEqual(len(d),2)
                self.assertIn("ABC-456",d[1].get_text())
            with patch.object(ti,"ocr_one",side_effect=missing_initial):
                second=ti.build(src,p/"second",jobs=2,cache_dir=p/"cache",correction_file=override,qc_config=cfg)
            self.assertGreaterEqual(second["cache_hits"],2)

    def test_unresolved_missing_page_is_gate_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);src=p/"scan.pdf";self.scan(src,["MOTOR 12345678"])
            cfg=p/"config.json";cfg.write_text(json.dumps({"expected_page_count":2,"pages":{"2":{"required_tokens":["MISSING"]}}}))
            with self.assertRaises(SystemExit) as exc:
                ti.main(["build",str(src),str(p/"out"),"--qc-config",str(cfg),"--no-cache"])
            self.assertEqual(exc.exception.code,2)
            report=json.loads((p/"out"/"qc_report.json").read_text())
            self.assertTrue(any(i["code"]=="source_page_count_mismatch" for i in report["document_issues"]))
            self.assertTrue((p/"out"/"searchable.pdf").exists())

    def test_output_assembly_late_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);src=p/"scan.pdf";self.scan(src,["FIRST MOTOR","LAST PAGE 87654321"])
            real=ti._save_searchable
            calls=[0]
            def omit(source,target,rows):
                calls[0]+=1
                if calls[0]==1:real(source,target,rows)
                else:real(source,target,rows)
                if calls[0]==1:
                    # Remove actual output text from the last page, retaining its source scan.
                    with fitz.open(target) as d,fitz.open(source) as original:
                        d.delete_page(len(d)-1);d.insert_pdf(original,from_page=1,to_page=1)
                        d.save(target.with_suffix(".tmp.pdf"))
                    os.replace(target.with_suffix(".tmp.pdf"),target)
            with patch.object(ti,"_save_searchable",side_effect=omit):
                result=ti.build(src,p/"out",jobs=1,use_cache=False)
            self.assertIn(2,result["qc_retried_pages"])
            with fitz.open(p/"out"/"searchable.pdf") as d:self.assertIn("87654321",d[1].get_text())

class EvidenceTests(unittest.TestCase):
    def test_clean_view_preserves_evidence(self):
        import techdoc_evidence as ev
        raw = r'维 护 $0.2-0.25\text{ mm}$ $3\times230V$ 锁定在位置“ ”'
        self.assertIn('维护',ev.clean(raw))
        self.assertIn('0.2-0.25 mm',ev.clean(raw))
        self.assertIn('3×230V',ev.clean(raw))
        self.assertIn('“ ”',ev.clean(raw))
        result = dict(ocr_text=raw,ocr_words=[],ocr_status='ok')
        q = qc.assess(dict(type='text',page=1),result,{},qc.read_config(),'chi_sim+eng')
        self.assertTrue({'empty_state_value','math_markup_residue'} <= {i['code'] for i in q['issues']})
        self.assertEqual(raw,result['ocr_text'])

    def test_lockout_disagreement_never_corrected(self):
        raw='locked in position "0" 锁定 在 位 置 "9“'
        config=qc.read_config()
        config["pages"]={"1":{"source_notes":["Check source timing"]}}
        raw_result=dict(ocr_text=raw,ocr_status='ok',ocr_words=[])
        info=qc.assess(dict(type='text',page=1),raw_result,{},config,'eng+chi_sim')
        self.assertEqual(info['status'],'fail')
        self.assertTrue({'switch_position_conflict','source_review_required'} <= {i['code'] for i in info['issues']})
        self.assertEqual(raw_result['ocr_text'],raw)

    def test_callout_alignment(self):
        import techdoc_evidence as ev
        ws=[word('Screen',.1,.37),word('Pos.',.42,.37),word('1:',.55,.37),word('信息显示区',.65,.37)]
        row=list(ev.positions(ws,[1000,1000]))[0]
        self.assertEqual((row['left'],row['position'],row['right']),('Screen','1:','信息显示区'))
        self.assertEqual(ti.identifier_candidates('9876543D00100','9876543000100'),['9876543D00100'])

    def test_partial_rules(self):
        import techdoc_evidence as ev
        im=Image.new('L',(1000,1000),255)
        draw=ImageDraw.Draw(im)
        gs=[]
        for x in [60,500]:
            edges=[x,x+130,x+260,x+390]
            for k in edges:draw.line((k,200,k,800),0,2)
            for y in [200,250,800]:draw.line((x,y,x+390,y),0,2)
            for y in [360,480,600]:draw.line((x+260,y,x+390,y),0,2)
            gs.append({'x_edges':[z/1000 for z in edges],'y_edges':[.2,.25,.8]})
        panels=ev.table_geometry({'source_geometry':{'grids':gs}},im)
        self.assertEqual([[len(v)-1 for v in t['cuts']] for t in panels],[[2,2,5],[2,2,5]])
        tables=[]
        for p in panels:
            table=[]
            for i,cuts in enumerate(p['cuts']):
                table.append([dict(bbox=[0,a,1,b],text=['Alarm','Cause','Remedy'][i] if j==0 else 'entry')
                              for j,(a,b) in enumerate(zip(cuts,cuts[1:]))])
            tables.append(table)
        rec=list(ev.table_records(tables))
        self.assertEqual(len(rec),2)
        self.assertEqual([len(c) for c in rec[0]['columns']],[1,1,4])
        self.assertIn('multiple_subcells',rec[0]['flags'])

    def test_drawing_links(self):
        import techdoc_evidence as ev
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            with fitz.open() as d:
                page=d.new_page()
                page.insert_text((40,60),'RELAY XY99')
                d.save(p/'source.pdf')
            with fitz.open(p/'source.pdf') as d:
                refs=ev.tiles(d,p/'tiles.pdf',[dict(page=1,type='electrical')])
                self.assertEqual(len(refs[1]),5)
            with fitz.open(p/'tiles.pdf') as d:
                self.assertIn('XY99',d[0].get_text())
                self.assertEqual(len(d),5)

if __name__=="__main__":unittest.main()
