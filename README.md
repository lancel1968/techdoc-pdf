# TechDoc PDF

Local-first, open-source PDF digitization for technical documents. Early development (0.1.0); not yet a validated release.

## Features

- Optional OCR via OCRmyPDF and Tesseract.
- Lossless PDF stream compression via pikepdf (size reduction is not guaranteed).
- Page-indexed text extraction to Markdown, TXT and JSON.
- Existing PDF bookmark extraction into JSON.
- No application-level document uploads.

## Installation

Python 3.10+ is required.

```sh
git clone https://github.com/lancel1968/techdoc-pdf.git
cd techdoc-pdf
python -m pip install .
```

For OCR, install OCRmyPDF and its system dependencies using the [official instructions](https://ocrmypdf.readthedocs.io/en/latest/installation.html). Install the Tesseract language packs you need.

## Usage

```sh
techdoc-pdf manual.pdf output
techdoc-pdf manual.pdf output-ocr --ocr --language eng+chi_sim --compress
```

Use a new output directory for each run. Original PDFs are not overwritten.

Outputs: pages.json (1-based PDF page references and bookmarks), document.md, document.txt, and optional searchable.pdf / compressed.pdf.

## Limitations

OCR accuracy varies with scan quality. Existing text pages are skipped by OCR. Tables and engineering drawings are not semantically reconstructed. Bookmark extraction is not automatic heading recognition. Compression may not reduce scanned image size significantly. Verify extracted values against the original document before engineering use.

## 中文说明

本项目用于本地处理工业技术 PDF，支持调用 OCRmyPDF 识别扫描件、无损压缩、提取原有书签目录，以及导出带原始页码的 Markdown、TXT、JSON 文件。安装和运行命令见上方。中文 OCR 需安装 chi_sim 语言包。当前为开发版，尚未验证所有平台；不保证表格、图纸和技术参数识别准确性。

## Roadmap

Conservative blank-page detection, batch processing, heading inference, GUI, cross-platform testing and reproducible releases.

## Privacy and license

See PRIVACY.md and LICENSE. Only synthetic or appropriately licensed test data may be contributed.

## Experimental features

```sh
techdoc-pdf input-folder new-output-folder --compress
techdoc-pdf manual.pdf cleaned-output --remove-blank
python gui.py
```

Batch mode processes immediate PDF files and writes batch-report.json. The GUI requires Tkinter. Heading inference uses simple numbering and chapter patterns, not AI. Blank removal is deliberately conservative: it only considers pages without content streams, annotations or local resources; it skips bookmarked documents and never removes all pages. Scanned white pages are not detected. JSON records original page numbers and removed pages. These features are experimental and require validation.

中文：支持文件夹批处理、基础章节推断、保守空白页清理和桌面界面。请先使用副本测试，核对页码及图纸完整性。
