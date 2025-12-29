# 🧹✨ The SALEM STREET SWEEPER 🏛️📜

## What it does
OCRs handwritten Salem city council records (850-page PDFs) and extracts structured data about street history by intelligently parsing the index and cross-referencing meeting minutes.

## How it works
1. **Splits PDF** into individual PNG images (memory-efficient, one page at a time)
2. **OCRs every page** using Claude's vision API, extracting:
   - Original page number (documents were scanned, so PDF page ≠ original page)
   - Date (if visible on the page)
   - Full text content
3. **Outputs OCR TSV** with columns: `pdf_page | original_page | date | text`
4. **Cleans page numbers** by detecting and fixing outliers using neighbor-based validation
5. **Finds streets index** by searching for "Streets of the City" header (with continuation support across pages)
6. **Extracts index entries** listing street names, events (created/accepted/extended/widened/renamed), and page references
7. **Cross-references minutes** by looking up each indexed street on its referenced pages and extracting detailed event info with quotes

## Key features
- **Incremental caching**: TSV is the cache - rerun after crashes, picks up where it left off
- **Smart index parsing**: Automatically detects multi-page indexes and combines them
- **Page number correction**: Fixes OCR mistakes by comparing to neighboring pages
- **Structured extraction**: Gets dates, event types, direct quotes, and notes for each street
- **Cost**: ~$5-8 per 500-page document (Claude Sonnet 4 API)
- **Dependencies**: `anthropic`, `pdf2image`, `PyMuPDF`

## Usage
```bash
# Set API key
export ANTHROPIC_API_KEY="sk-ant-..."

# Process document (OCR + street extraction in one run)
python SweepStreets.py "files/raw_records/SALEM 1852-1865.pdf"
```

## Output
- **OCR data**: `files/parsed_records/<pdf_name>/streets.tsv`
- **Street events**: `files/parsed_records/<pdf_name>/street_changes.tsv`
  - Columns: `street (index) | street (minutes) | event | date | year | notes | quote | original_pages | pdf_pages`
- **Working files**: `files/parsed_records/<pdf_name>/work/pages/` (PNG images)

