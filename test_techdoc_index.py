"""Synthetic tests only. No customer manuals are included."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
import fitz
from PIL import Image, ImageDraw
import techdoc_index as ti

class IndexTests(unittest.TestCase):
    def test_index_merge_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            src=p/"synthetic.pdf"
            with fitz.open() as doc:
                for text in ("Maintenance motor and belt", "Emergency stop safety relay", "Part number 12345678"):
                    page=doc.new_page()
                    page.insert_text((60,90),text,fontsize=20)
                doc.set_toc([[1,"Maintenance",1],[1,"Electrical",2]])
                doc.save(src)
            before=src.read_bytes()
            correction=p/"override.csv"
            correction.write_text("page,type,rotation\n2,electrical,90\n3,table,0\n",encoding="utf-8")
            result=ti.build(src,p/"index",ocr=False,correction_file=correction)
            self.assertEqual(result["pages"],3)
            self.assertEqual(src.read_bytes(),before)
            rows=json.loads((p/"index"/"pages.json").read_text(encoding="utf-8"))["pages"]
            self.assertEqual(rows[1]["type"],"electrical")
            self.assertEqual(rows[1]["rotation"],90)
            self.assertEqual(ti.search(p/"index","12345678")[0]["page"],3)
            self.assertEqual(ti.search(p/"index","急停")[0]["page"],2)
            self.assertEqual(ti.search(p/"index","xyz-not-present"),[])
            self.assertIn("searchable.pdf", (p/"index"/"search.html").read_text(encoding="utf-8"))
            ti.merge(p/"index",p/"index"/"classified",p/"merged.pdf")
            with fitz.open(p/"merged.pdf") as doc:
                self.assertEqual(len(doc),3)
                self.assertIn("12345678",doc[2].get_text())
                self.assertEqual(doc[1].rotation,90)
                self.assertEqual(len(doc.get_toc()),2)
            with self.assertRaises(FileExistsError):
                ti.merge(p/"index",p/"index"/"classified",p/"merged.pdf")

    def test_ocr_identifier_candidates(self):
        self.assertEqual(ti.identifier_candidates("terminal -K21:Al", "K21:A1"),["K21:Al"])
        self.assertEqual(ti.identifier_candidates("terminal K21:A2","K21:A1"),[])
        self.assertEqual(ti.identifier_candidates("SAFETY","safety"),[])

    def test_table_ruling_removal(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"table.png"
            im=Image.new("L",(1000,700),255)
            draw=ImageDraw.Draw(im)
            draw.line((100,100,900,100), fill=0,width=3)
            draw.line((100,100,100,550), fill=0,width=3)
            draw.rectangle((200,200,210,210),fill=0)
            im.save(p)
            clean=ti.remove_table_rules(p)
            with Image.open(clean) as result, Image.open(p) as original:
                self.assertEqual(result.getpixel((400,100)),255)
                self.assertEqual(result.getpixel((100,400)),255)
                self.assertEqual(result.getpixel((205,205)),0)
                self.assertEqual(original.getpixel((400,100)),0)

    @unittest.skipUnless(shutil.which("tesseract"),"Install Tesseract")
    def test_scanned_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            src=p/"scan.pdf"
            with fitz.open() as d:
                page=d.new_page(width=595,height=842)
                page.insert_text((70,100),"SAFETY RELAY 12345678",fontsize=30)
                pix=page.get_pixmap(matrix=fitz.Matrix(3,3),colorspace=fitz.csGRAY)
                # scan only, no embedded text
                with fitz.open() as scan:
                    q=scan.new_page(width=595,height=842);q.insert_image(q.rect,stream=pix.tobytes("png"));scan.save(src)
            correction=p/"override.csv";correction.write_text("page,type,rotation\n1,text,0\n")
            try: ti.check_tesseract("eng","tesseract")
            except RuntimeError: self.skipTest("English OCR pack not installed")
            summary=ti.build(src,p/"index",language="eng",jobs=1,correction_file=correction)
            self.assertEqual(summary["ocr"]["ok"],1)
            with fitz.open(src) as source, fitz.open(p/"index"/"searchable.pdf") as target:
                self.assertIn("12345678",target[0].get_text())
                self.assertEqual(source[0].get_pixmap().samples,target[0].get_pixmap().samples)
            self.assertEqual(ti.search(p/"index","12345678")[0]["page"],1)
            with fitz.open(p/"index"/"classified"/"text.pdf") as split:
                self.assertEqual(split[0].get_text().strip(),"")

    @unittest.skipUnless(shutil.which("tesseract"),"Install Tesseract")
    def test_sideways_drawing(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            src=p/"sideways.pdf"
            with fitz.open() as d:
                page=d.new_page(width=842,height=595)
                page.insert_text((90,120),"EMERGENCY STOP RELAY K42",fontsize=32)
                pix=page.get_pixmap(matrix=fitz.Matrix(3,3).prerotate(-90),colorspace=fitz.csGRAY)
                with fitz.open() as scan:
                    q=scan.new_page(width=595,height=842)
                    q.insert_image(q.rect,stream=pix.tobytes("png"));scan.save(src)
            correction=p/"override.csv";correction.write_text("page,type,rotation\n1,electrical,90\n")
            ti.check_tesseract("eng","tesseract")
            ti.build(src,p/"index",language="eng",jobs=1,correction_file=correction)
            with fitz.open(p/"index"/"searchable.pdf") as target, fitz.open(src) as source:
                self.assertGreater(target[0].rect.width,target[0].rect.height)
                self.assertIn("K42",target[0].get_text())
                # The searchable output has the same visual content in corrected orientation.
                srcpix=source[0].get_pixmap(matrix=fitz.Matrix(1,1).prerotate(90))
                self.assertEqual(srcpix.samples,target[0].get_pixmap().samples)

if __name__=="__main__": unittest.main()
