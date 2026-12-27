# TechDoc PDF

Local-first, open-source PDF digitization for technical documents. Early development (0.1.0); not yet a validated release.

## Features

- Page-level QC OCR via Tesseract; optional legacy OCRmyPDF mode.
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

For QC OCR, install the indexing extras and Tesseract language packs. The explicit legacy OCRmyPDF mode uses its [official installation instructions](https://ocrmypdf.readthedocs.io/en/latest/installation.html).

## Usage

```sh
techdoc-pdf manual.pdf output
techdoc-pdf manual.pdf output-ocr --ocr --language eng+chi_sim --compress
```

Use a new output directory for each run. Original PDFs are not overwritten.

Outputs: pages.json (1-based PDF page references and bookmarks), document.md, document.txt, and optional searchable.pdf / compressed.pdf.

## Limitations

OCR accuracy varies with scan quality. Image-heavy pages with partial text are OCRed; native digital pages are validated. Ruled tables have coordinate-based extraction; engineering drawings are not semantically reconstructed. Bookmark extraction is not automatic heading recognition. Compression may not reduce scanned image size significantly. Verify extracted values against the original document before engineering use.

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

## Page-level QC, incremental OCR and coordinate layout

The new OCR path is enabled by both `techdoc-index build` and the normal
`techdoc-pdf ... --ocr` command. Install `.[index]` and Tesseract with the
required language packs. The prior OCRmyPDF route is available only when
explicitly requested through `techdoc-pdf ... --legacy-ocr`; it does not
provide the new QC reports.

```sh
techdoc-index build manual.pdf output --language eng+chi_sim --jobs 4 \
  --dpi 220 --technical-dpi 300 --retry-dpi 400 --cache-dir ./local-ocr-cache
techdoc-pdf manual.pdf output2 --ocr --language eng+chi_sim
```

The default QC gate exits with code 2 if a page or document fails validation;
the searchable PDF and reports are still written. `--allow-qc-fail` retains a
zero exit status for workflows that deliberately accept review queues. A true
blank-source candidate is retained and flagged for review. Source and output
page counts are independently checked; an original page that is absent from
the input can only be detected against a supplied expected count/reference.
A nonblank page with empty or missing extracted text, suspicious markup,
uncovered text-like regions, ambiguous layout, unexplained part/position
disagreement, missing reference tokens, or very low engine confidence can
trigger a single higher-DPI retry. The final assembled PDF is also checked.
Both attempts, selected result, reasons and protected-token disagreements are
recorded. A retry that loses recognized parts-table semantics cannot silently
turn a failed page into a pass. Graphic pages use a lower confidence failure threshold because schematic symbols and panel graphics can resemble letters; unconfirmed graphic grids are warnings. QC is conservative and heuristic; a fail
requests human verification and does not establish actual source error.

### Structured results

- `pages.json` retains raw OCR and native text, normalized coordinates,
  source geometry, raw words, layout blocks, aligned bilingual rows, ruled
  table cells, parallel tables, protected tokens and both attempts.
- `table_cells.csv` contains grid, row, column, bounding box, raw cell text
  and word references.
- `paired_table_rows.csv` pairs adjacent tables by vertical geometry.
  Position/part number/description roles are only assigned when a recognizable
  left table header supports them. Both sides stay separate and disagreements
  are flagged. Words crossing a cell boundary stay unassigned.
- `unruled_column_candidates.csv` preserves coordinate-separated status-code and description line candidates for suitable unruled lists; these are not verified cells.
- `bilingual_rows.csv` groups columns before aligning rows. Lines that do not
  align remain unpaired. Differences in protected numeric/unit/code strings
  are possible translation or OCR issues, never silent corrections.
- `qc_report.json`, `qc_pages.csv`, `qc_issues.csv` and `qc_summary.md`
  show page-level QA results, attempt DPI, failure codes and evidence.
  When `GITHUB_STEP_SUMMARY` is defined, the same compact list is appended to
  the GitHub Actions job summary, without extracted private text.
- `searchable.pdf` preserves the original visible graphic and the selected
  actual OCR text layer. The structured outputs provide a separate
  coordinate reading order; PDF viewers can still copy the underlying
  Tesseract ordering. Table structure is inferred from ruled grids; borderless
  and irregular tables are flagged instead of guessing cell or wire relations.

OCR text, source translation, model numbers, part numbers, state codes,
range punctuation and values/units are never rewritten using a dictionary,
regex, fuzzy search, or cross-language comparison. The raw JSON is the
authoritative recognized evidence; import CSV columns as text when using a
spreadsheet to avoid automatic number/date conversion. OCR and generated
descriptions must be checked against original drawings before engineering use.

### Reference expectations and glossary

Supply a local JSON file with `--qc-config`:

```json
{
  "expected_page_count": 12,
  "terms": ["example conveyor", "安全继电器"],
  "protected_patterns": {"site_model": "\\bMODEL-[A-Z0-9]+\\b"},
  "pages": {
    "12": {"required_tokens": ["MODEL-X123"], "layout": "table"},
    "5": {"layout": "bilingual"}
  }
}
```

Do not put proprietary expectations, manuals, or extracted content into this
public repository. The dictionary/regex are used for literal evidence and
validation, never replacement. Required tokens are literal, case-sensitive
reference evidence and are not produced from a guess. Chinese recognition
requires the appropriate Tesseract language pack; English-only runs cannot
validate Chinese transcription.

The default incremental cache is a local `.techdoc-ocr-cache` directory
beside the output directory. `--cache-dir` selects a shared local cache and
`techdoc-index ... --no-cache` disables it. Keys fingerprint the actual
rendered page, DPI, segmentation mode, preprocessing, OCR engine executable
and installed model data when discoverable. Cache entries retain text and
the OCR layer and are checksum-checked before reuse. QC rules are always
reevaluated even when OCR is reused. Treat caches/reports as confidential.

### Regression

Public CI uses synthetic scans and tests for missed last pages, failed text
layers, high-DPI retry, blank pages, code residues, coordinate-based bilingual
alignment, table offsets, paired part IDs, protected tokens, cache corruption
and step-summary output. The workflow runs both a passing and an intentionally
failing synthetic scan. It uploads only synthetic QC reports.

To run **private** regression tests against local classified manuals, provide
a manifest such as the following (example page numbers only):

```json
{"cases":[
  {"file":"review.pdf","page":1,"case":"poor scan","expect_retry":true},
  {"file":"table.pdf","page":2,"layout":"table","required_tokens":["MODEL-X123"]},
  {"file":"text.pdf","page":3,"layout":"bilingual"}
]}
```

```sh
python run_private_regression.py /local/classified /local/cases.json /local/regression-output --language eng+chi_sim
```

The runner records original group/page, QA status and attempts, source-image
stream preservation, required-token and layout checks. It fails if a regression
assertion fails, independently of whether a deliberately difficult page is
correctly flagged by QC. The actual private sample files stay off GitHub.
