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


## Technical manual indexing (experimental)

Install the optional page-indexing tools:

```sh
python -m pip install ".[index]"
```

Install Tesseract separately with the desired language packs. The new workflow does not
require OCRmyPDF. On Windows, add the Tesseract installation directory to PATH.
Use `tesseract --list-langs` to verify `eng` and `chi_sim` are installed.

```sh
techdoc-index build manual.pdf new-index --language eng+chi_sim --jobs 4
techdoc-index search new-index "emergency stop"
techdoc-index search new-index "急停" --type electrical
```

Open `new-index/search.html` in a browser for offline search with thumbnail and page links.
Optional OCR-confusable identifier candidates (e.g. I/1 and O/0) can be enabled via the checkbox
or `--ocr-candidates` in CLI search. Candidates are explicitly unverified and ranked below exact hits.
The original PDF remains unchanged. The output includes:

- `searchable.pdf`: original visual content with a text-only OCR layer, in original page order;
  likely sideways engineering sheets are rotated via a page transform.
- `classified/*.pdf`: suggested classes of original pages, with orientation corrections.
  Suitable for separate ABBYY workflows.
- `pages.json`: source page, OCR text and word locations/confidences, classifications and optional AI descriptions.
  Word coordinates are in OCR-rendered pixels (see the corresponding image size and rotation).
- `page_map.csv`: original-page/class-file mapping, classification reason and review status.
- `summary.json`, `thumbs/`, `search.html`: an offline review and retrieval interface.

Classification uses image geometry and recognized headings, not a trained page classifier.
Check the map and thumbnails, especially diagrams, photos, sparse pages and table-heavy pages.
Technical sheets default to 300 DPI and other pages to 220 DPI; override with
`--technical-dpi` and `--dpi`. The table path removes long ruling lines from its
temporary OCR raster while preserving the source graphic. The image is retained even when OCR fails. OCR is not verified transcription. Do not infer
wire connections, electrical safety, part interchangeability or dimensions solely from OCR
or generated descriptions. A table category is not structured row/column extraction.

For a classification-only run, use `--no-ocr`. To correct prior suggestions, edit a copy of
`page_map.csv` (the relevant columns are page, type, rotation), then build into a **new** directory:

```sh
techdoc-index build manual.pdf corrected-index --overrides reviewed.csv --language eng+chi_sim
```

After separately processing the classified PDFs (e.g. in ABBYY), keep filenames and page order
within each group unchanged. Restore original order with:

```sh
techdoc-index merge new-index processed-groups merged.pdf
```

The merger checks each group page count and restores the original outline if available.
It cannot detect a reorder within a group. Retain original files; verify the result.

### Optional local AI

The default search uses exact text, known Chinese/English technical synonyms and optional
vision descriptions. It is not an embedding model. To enable semantic search, install
`python -m pip install ".[index,semantic]"` and supply an **existing local** multilingual
Sentence Transformers model directory (no automatic model download):

```sh
techdoc-index build manual.pdf new-index --semantic-model /path/to/local/model
techdoc-index search new-index "how to check the safety relay" --semantic
```

For visual understanding, explicitly opt in with `--vision-model <installed-local-model>`.
The optional adapter sends non-text page images to a local Ollama instance at
127.0.0.1:11434 and records unverified descriptions and visible labels separately from OCR.
It requests JSON and rejects redirects. Install a vision-capable local model yourself, keep
Ollama in local-only/offline mode, and do not use cloud models with confidential documents.
Provider documentation: https://docs.ollama.com/capabilities/vision.
Vision results are suggestions and do not alter the original drawings. The optional
semantic and vision paths require model-specific validation; no model is bundled.

The Tkinter GUI offers a separate single-document classification/OCR workflow and
optional local model fields. Batch CLI workflows remain unchanged.

PyMuPDF is an optional dependency with AGPL/commercial licensing. Review dependency
licensing and distribution obligations before bundling Windows executables.
