# Privacy

TechDoc PDF is designed for local document processing. Never commit proprietary manuals, customer data, credentials, or extracted private documents. Use synthetic documents for public tests and bug reports.


The incremental OCR cache, private regression fixtures, extracted text layers,
JSON and CSV reports can all contain proprietary manual content. Keep them
local and outside version control. CI only uses the synthetic fixtures and
uploads only synthetic QA reports.
