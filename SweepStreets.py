#!/usr/bin/env python3
"""
🧹✨ The SALEM STREET SWEEPER 🏛️📜

A CLI tool for extracting street history from handwritten city records.
"""

import anthropic
import base64
import json
import csv
import time
import argparse
from pathlib import Path
from pdf2image import convert_from_path
import re
from collections import defaultdict

def split_pdf_to_images(pdf_path, output_dir, dpi=300):
    """Convert PDF pages to images (memory-efficient: one page at a time)"""
    from pdf2image import convert_from_path
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    
    output_dir = Path(output_dir)
    output_dir.mkdir(exist_ok=True)
    
    # Get total page count without loading all pages
    doc = fitz.open(pdf_path)
    num_pages = len(doc)
    doc.close()
    
    # Convert one page at a time to save RAM
    for page_num in range(1, num_pages + 1):
        img_path = output_dir / f"page_{page_num:04d}.png"
        
        # Skip if already exists
        if img_path.exists():
            continue
        
        # Convert single page
        images = convert_from_path(pdf_path, dpi=dpi, first_page=page_num, last_page=page_num)
        images[0].save(img_path)
    
    return num_pages

    """Locate the streets index in first N pages"""
    cache_file = Path(image_dir).parent / "index_cache.json"
    
    # Check if we already found the index
    if cache_file.exists():
        with open(cache_file, 'r') as f:
            cached = json.load(f)
            print(f"   (using cached index from page {cached['page']})")
            return cached['page'], cached['entries']
    
    for page_num in range(1, max_pages + 1):
        img_path = Path(image_dir) / f"page_{page_num:04d}.png"
        
        with open(img_path, 'rb') as f:
            img_data = base64.standard_b64encode(f.read()).decode()
        
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=2000,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                    {"type": "text", "text": """Does this page contain a streets index listing street names 
                    with events like 'created', 'renamed', or 'extended' and page references? 
                    If YES, respond: YES\n[{"street": "name", "event": "created/renamed/extended", "page": 123}, ...]
                    If NO, respond: NO"""}
                ]
            }]
        )
        
        content = response.content[0].text.strip()
        if content.startswith("YES"):
            json_start = content.find('[')
            entries = json.loads(content[json_start:]) if json_start != -1 else []
            
            # Cache the result
            with open(cache_file, 'w') as f:
                json.dump({'page': page_num, 'entries': entries}, f)
            
            return page_num, entries
        
        time.sleep(1)
    return None, []

def build_page_number_index(client, image_dir, num_pages, output_file):
    """OCR every page and extract page numbers, dates, and full text"""
    cache_file = output_file  # Use the file itself as the cache
    
    # Load existing cache
    cached_results = {}
    if cache_file.exists():
        with open(cache_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter='\t')
            for row in reader:
                cached_results[row['pdf_page']] = row
        print(f"   (loaded {len(cached_results)} cached pages)")
    
    results = []
    needs_update = False
    
    for pdf_page in range(1, num_pages + 1):
        page_key = str(pdf_page)
        
        # Check cache first
        if page_key in cached_results:
            print(f"   [{pdf_page}/{num_pages}] ✓ (cached)")
            results.append(cached_results[page_key])
            continue
        
        needs_update = True
        print(f"   [{pdf_page}/{num_pages}] Processing...", end=" ")
        img_path = Path(image_dir) / f"page_{pdf_page:04d}.png"
        print("Opening image ...")
        with open(img_path, 'rb') as f:
            img_data = base64.standard_b64encode(f.read()).decode()
        print("Querying claude-sonnet-4-20250514...")
        try:
            response = client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=2000,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                        {"type": "text", "text": """Read this document page and extract:
                        1. Original page number (if visible)
                        2. Any date (year, month, day if available)
                        3. Full text content of the page
                        
                        Respond with JSON:
                        {"original_page": number or null, "date": "YYYY-MM-DD" or "YYYY" or null, "text": "full page text"}"""}
                    ]
                }]
            )
            print("Logging output ...")
            
            result = response.content[0].text.strip()
            
            # Extract JSON
            if result.startswith('```'):
                result = result.split('```')[1].lstrip('json').strip()
            
            json_start = result.find('{')
            json_end = result.rfind('}') + 1
            if json_start != -1 and json_end > json_start:
                result = result[json_start:json_end]
            
            data = json.loads(result)
            
            record = {
                'pdf_page': str(pdf_page),
                'original_page': str(data.get('original_page') or 'unknown'),
                'date': data.get('date') or 'unknown',
                'text': data.get('text', '')
            }
            
            results.append(record)
            
            # Save incrementally after each page
            with open(cache_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=['pdf_page', 'original_page', 'date', 'text'], delimiter='\t')
                writer.writeheader()
                writer.writerows(results)
            
            print("✓")
            time.sleep(0.1)
            
        except Exception as e:
            print(f"error: {str(e)[:50]}")
            record = {
                'pdf_page': str(pdf_page),
                'original_page': 'unknown',
                'date': 'unknown',
                'text': ''
            }
            results.append(record)
    
    # Final write if no updates were made (just to be sure)
    if not needs_update and results:
        with open(cache_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=['pdf_page', 'original_page', 'date', 'text'], delimiter='\t')
            writer.writeheader()
            writer.writerows(results)
    
    print(f"\n✓ Saved OCR results to {cache_file}")
    return results

    """Extract details from a specific page about a street event"""
    with open(image_path, 'rb') as f:
        img_data = base64.standard_b64encode(f.read()).decode()
    
    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=1500,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                {"type": "text", "text": f"""Read this handwritten city record page. Look for '{street_name}' and '{expected_event}'.
                Return ONLY valid JSON: {{"year": "YYYY or null", "street_name": "exact name", "event_type": "created/renamed/extended", "notes": "details"}}
                If no relevant info: null"""}
            ]
        }]
    )
    return response.content[0].text.strip()

    """Process all street entries and save to TSV"""
    results = []
    processed_cache = Path(output_tsv).parent / "processed_pages.json"
    
    # Load already-processed pages
    processed = {}
    if processed_cache.exists():
        with open(processed_cache, 'r') as f:
            processed = json.load(f)
    
    for i, entry in enumerate(index_entries, 1):
        page_key = f"{entry['street']}_{entry['page']}"
        
        # Skip if already processed
        if page_key in processed:
            print(f"   [{i}/{len(index_entries)}] {entry['street']} (p.{entry['page']})... ✓ (cached)")
            results.append(processed[page_key])
            continue
        
        print(f"   [{i}/{len(index_entries)}] {entry['street']} (p.{entry['page']})...", end=" ")
        
        img_path = Path(image_dir) / f"page_{entry['page']:04d}.png"
        if not img_path.exists():
            print("⚠️  skip")
            continue
        
        try:
            result_text = process_street_page(client, img_path, entry['street'], entry['event'])
            if result_text.startswith('```'):
                result_text = result_text.split('```')[1].lstrip('json').strip()
            
            data = json.loads(result_text)
            if data:
                record = {
                    'year': data.get('year', ''),
                    'page': entry['page'],
                    'street_name': data.get('street_name', entry['street']),
                    'event_type': data.get('event_type', entry['event']),
                    'notes': data.get('notes', '')
                }
                results.append(record)
                processed[page_key] = record
                
                # Save cache after each successful parse
                with open(processed_cache, 'w') as f:
                    json.dump(processed, f, indent=2)
                
                print("✓")
            else:
                print("⚠️  no data")
            
            time.sleep(1.5)
        except Exception as e:
            print(f"error")
    
    with open(output_tsv, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=['year', 'page', 'street_name', 'event_type', 'notes'], delimiter='\t')
        writer.writeheader()
        writer.writerows(results)
    
    return results

def load_ocr_tsv(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for r in reader:
            rows.append(r)
    return rows

def clean_pdf_page_outliers(rows):
    """
    Fix original_page OCR errors by enforcing consecutive page numbering.
    Page numbers should follow a sequential pattern with rare skips.
    """

    def page_num(row):
        try:
            return int(row["original_page"])
        except Exception:
            return None

    pages = [page_num(r) for r in rows]

    for i in range(len(rows)):
        cur = pages[i]
        if cur is None:
            continue

        # Get surrounding context
        neighbors = []
        for j in range(max(0, i - 5), min(len(pages), i + 6)):
            if j != i and pages[j] is not None:
                neighbors.append((j - i, pages[j]))

        if len(neighbors) < 2:
            continue

        # Predict what this page should be based on neighbors
        # Each neighbor predicts: predicted_page = neighbor_page - distance
        predictions = []
        for dist, page in neighbors:
            predicted = page - dist
            predictions.append(predicted)

        # Use median prediction - robust to outliers
        median_prediction = sorted(predictions)[len(predictions) // 2]

        # If current page is more than 1 away from prediction, correct it
        # Page numbers should be consecutive (or skip by 1 occasionally)
        if abs(cur - median_prediction) > 1:
            rows[i]["original_page"] = str(median_prediction)
            rows[i]["_page_corrected"] = "true"
            pages[i] = median_prediction
        else:
            rows[i]["_page_corrected"] = "false"

    return rows


def clean_year_outliers(rows):
    """
    Fix obvious year OCR mistakes by comparing each row
    to neighboring rows. Years should be monotonically increasing
    or staying the same as pages progress.
    """

    def extract_year(row):
        date_str = row.get("date", "")
        if not date_str or date_str == "unknown":
            return None
        try:
            # Handle various date formats: YYYY, YYYY-MM, YYYY-MM-DD
            year = int(date_str.split("-")[0])
            # Sanity check: reasonable year range for historical documents
            if 1800 <= year <= 1950:
                return year
        except Exception:
            pass
        return None

    years = [extract_year(r) for r in rows]

    for i in range(len(rows)):
        cur = years[i]
        if cur is None:
            continue

        # Get neighboring years (wider window)
        neighbors = [
            years[j]
            for j in range(max(0, i - 10), min(len(years), i + 11))
            if j != i and years[j] is not None
        ]

        if not neighbors:
            continue

        # Use median of neighbors
        median_neighbor = sorted(neighbors)[len(neighbors) // 2]

        # Check for single-digit OCR errors (e.g., 1967 instead of 1867, 1855 instead of 1865)
        corrected = None
        for offset in [100, -100, 10, -10, 1, -1]:
            test_year = cur + offset
            if abs(test_year - median_neighbor) <= 3:
                corrected = test_year
                break

        if corrected and corrected != cur:
            # Update the date field
            old_date = rows[i]["date"]
            rows[i]["date"] = old_date.replace(str(cur), str(corrected), 1)
            rows[i]["_year_corrected"] = "true"
            years[i] = corrected
        else:
            rows[i]["_year_corrected"] = "false"

    return rows



STREET_EVENT_PROMPT = """
You are reading a historical city council record page.

The index suggests looking for a specific street (provided below), but you should extract ALL street-related events from this page.

For EACH street event mentioned on this page, create an entry with:
- street: name of the street as spelled in the council records
- event: one word (created, accepted, extended, widened, renamed, or mentioned_incidentally) if applicable, else null
- date: ISO format if possible, else null
- year: YYYY if inferable, else null
- quote: A direct quote from this page relevant to this street event (one or a few sentences)
- notes: Any relevant context about this event or why it may not match the expected street

Return an ARRAY of events, even if only one event is found.
If NO street events are found on this page, return an empty array: []

Respond ONLY with valid JSON array.

EXPECTED STREET FROM INDEX:
"""


def claude_json(client, prompt, text, max_tokens=2000):
    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=max_tokens,
        messages=[{
            "role": "user",
            "content": f"{prompt}\n\nTEXT:\n{text}"
        }]
    )
    raw = response.content[0].text.strip()

    # Handle code blocks
    if "```" in raw:
        raw = raw.split("```")[1].lstrip("json").strip()

    # Find JSON object or array in the text
    # Look for [ or { as the start of JSON
    json_start = -1
    for char in ['{', '[']:
        pos = raw.find(char)
        if pos != -1 and (json_start == -1 or pos < json_start):
            json_start = pos

    if json_start != -1:
        # Find matching closing bracket
        if raw[json_start] == '{':
            json_end = raw.rfind('}') + 1
        else:
            json_end = raw.rfind(']') + 1

        if json_end > json_start:
            raw = raw[json_start:json_end]

    try:
        s = json.loads(raw)
    except ValueError as e:
        print(f"Exception parsing json from the following claude output: {raw[:500]}")
        s = None

    return s


def find_index_page_text(ocr_rows):
    for r in ocr_rows:
        if "Streets of the City" in r["text"]:
            return r
    return None


INDEX_PROMPT = """
You are reading a streets index from historical city council records.

IMPORTANT CONTEXT:
- The index is probably in alphabetical order by street name
- The index may be in two-column format - read left column first (top to bottom), then right column (top to bottom)
- Quote marks (") mean "ditto" - repeat the value from the entry directly above
- If you're uncertain about a street name (due to handwriting), include multiple entries with different plausible spellings

Extract a clean list of street entries.
Each entry must include:
- street (string) - the street name as you read it
- event (ONE word: created, accepted, extended, widened, renamed)
- page (original page number or range as written)

If this appears to be only PART of the index and likely continues on another page,
or if the provided text only contains "Downloaded from City of Salem, Ma",
set "has_continuation": true.

Respond ONLY with valid JSON:
{
  "has_continuation": true/false,
  "entries": [ ... ]
}

PRIOR OCR TEXT (may have errors):
"""

def parse_streets_index(client, ocr_rows, image_dir, output_dir):
    """Parse streets index using both OCR text and re-processing with vision API"""
    index_row = find_index_page_text(ocr_rows)

    if not index_row:
        pdf_page = input("Streets index not found. Enter PDF page number: ").strip()
        index_row = next(r for r in ocr_rows if r["pdf_page"] == pdf_page)

    # Create subdirectory for index-related outputs
    import shutil
    index_output_dir = Path(output_dir) / "streets_index_ocr"
    index_output_dir.mkdir(exist_ok=True)

    # Save the index page image
    index_img_path = Path(image_dir) / f"page_{int(index_row['pdf_page']):04d}.png"
    output_index_path = index_output_dir / "original_scan_of_streets_index.png"
    if index_img_path.exists():
        shutil.copy(index_img_path, output_index_path)

    # Re-OCR the index page with both image and prior text for better accuracy
    total_pages = len(ocr_rows)
    result = reprocess_index_page(client, image_dir, index_row, total_pages)
    entries = result["entries"]

    if result.get("has_continuation"):
        next_page = str(int(index_row["pdf_page"]) + 1)
        continuation = next(r for r in ocr_rows if r["pdf_page"] == next_page)
        more = reprocess_index_page(client, image_dir, continuation, total_pages)
        entries.extend(more["entries"])

    print(f"✓ Found {len(entries)} street entries from pdf page {index_row['pdf_page']}")

    # Save index result as TSV
    index_result_path = index_output_dir / "index_result.txt"
    with open(index_result_path, "w") as f:
        f.write("street\tevent\tpage\n")
        for entry in entries:
            # Normalize page field - replace spaces and other separators with commas
            page_str = str(entry.get('page', ''))
            # Replace common separators with commas, then clean up multiple commas
            page_str = page_str.replace(' ', ',').replace(';', ',').replace(',,', ',')
            f.write(f"{entry.get('street', '')}\t{entry.get('event', '')}\t{page_str}\n")

    # Save refined index OCR as text (formatted entries)
    refined_ocr_path = index_output_dir / "refined_index_ocr.txt"
    with open(refined_ocr_path, "w") as f:
        for entry in entries:
            page_str = str(entry.get('page', ''))
            page_str = page_str.replace(' ', ',').replace(';', ',').replace(',,', ',')
            f.write(f"{entry.get('street', '')} - {entry.get('event', '')} - page {page_str}\n")

    # Save raw OCR to file
    raw_ocr_path = index_output_dir / "raw_ocr.txt"
    with open(raw_ocr_path, "w") as f:
        f.write(index_row["text"])

    print(f"✓ Saved index outputs to {index_output_dir}/")

    return entries

def reprocess_index_page(client, image_dir, ocr_row, total_pages):
    """Re-OCR an index page with both image and prior text"""
    img_path = Path(image_dir) / f"page_{int(ocr_row['pdf_page']):04d}.png"

    with open(img_path, 'rb') as f:
        img_data = base64.standard_b64encode(f.read()).decode()

    prompt = INDEX_PROMPT + f"\n\nNote: This document has {total_pages} total pages.\n\n" + ocr_row["text"]

    response = client.messages.create(
        model="claude-opus-4-5-20251101",
        max_tokens=3000,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                {"type": "text", "text": prompt}
            ]
        }]
    )

    raw = response.content[0].text.strip()

    if "```" in raw:
        raw = raw.split("```")[1].lstrip("json").strip()

    try:
        result = json.loads(raw)
    except ValueError as e:
        print(f"Exception parsing json from index reprocessing: {raw}")
        result = {"has_continuation": False, "entries": []}

    return result


def extract_street_events(client, ocr_rows, index_entries):
    by_original = defaultdict(list)
    for r in ocr_rows:
        by_original[r["original_page"]].append(r)

    results = []

    for entry in index_entries:
        pages = [p.strip() for p in entry["page"].split(",")]
        pages = [by_original.get(p, None) for p in pages]
        pages = [p for p in pages if p is not None]
        if len(pages)==0:
            print(f"No pages found for entry {entry}")
            continue
        combined_text = "\n\n".join(p[0]["text"] for p in pages)
        events_array = claude_json(
            client,
            STREET_EVENT_PROMPT + f"{entry['street']}",
            combined_text,
            max_tokens=2000
        )

        # Handle case where LLM returns null or invalid data
        if not events_array or not isinstance(events_array, list):
            events_array = [{
                "street": "",
                "event": "",
                "quote": None,
                "notes": "The LLM could not extract events from this page.",
                "date": None,
                "year": None
            }]

        # Create a result entry for each event found
        for event_data in events_array:
            results.append({
                "street (index)": entry["street"],
                "street (minutes)": event_data.get("street", ""),
                "event": event_data.get("event", ""),
                "date": event_data.get("date") or "",
                "year": event_data.get("year") or "",
                "notes": event_data.get("notes") or "",
                "quote": event_data.get("quote") or "",
                "original_pages": entry["page"],
                "pdf_pages": ",".join(str(p[0]["pdf_page"]) for p in pages)
            })

    return results

def write_street_changes(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "street (index)",
                "street (minutes)",
                "event",
                "date",
                "year",
                "original_pages",
                "pdf_pages",
                "notes",
                "quote"
            ],
            delimiter="\t"
        )
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description="🧹✨ The SALEM STREET SWEEPER 🏛️📜")
    parser.add_argument("pdf_path", help="Path to PDF file")
    parser.add_argument("-o", "--output", help="Output file (default: files/parsed_records/<pdf_name>/council_records.tsv)")
    parser.add_argument("-w", "--work-dir", help="Working directory (default: files/parsed_records/<pdf_name>/work)")
    parser.add_argument("-k", "--api-key", help="Anthropic API key")
    parser.add_argument("--index-pages", type=int, default=20, help="Pages to search for index")
    parser.add_argument("--dpi", type=int, default=300, help="DPI for conversion")
    parser.add_argument("--dry-run", action="store_true", help="Only OCR, don't process streets")
    parser.add_argument("--streets", action="store_true", help="Also extract street history (requires OCR first)")
    args = parser.parse_args()
    
    # Setup paths based on PDF filename
    pdf_path = Path(args.pdf_path)
    pdf_stem = pdf_path.stem  # e.g., "SALEM CITY COUNCIL RECORDS 1852-1865 VOLS 3-4"
    
    default_output_dir = Path("files/parsed_records") / pdf_stem
    default_output_dir.mkdir(parents=True, exist_ok=True)
    
    output_path = Path(args.output) if args.output else default_output_dir / "council_records.tsv"
    work_dir = Path(args.work_dir) if args.work_dir else default_output_dir / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    
    # Setup client
    client = anthropic.Anthropic(api_key=args.api_key) if args.api_key else anthropic.Anthropic()
    images_dir = work_dir / "pages"
    
    print("🧹✨ The SALEM STREET SWEEPER 🏛️📜\n")
    
    # Convert PDF
    print("📸 Converting PDF...")
    num_pages = split_pdf_to_images(args.pdf_path, images_dir, args.dpi)
    
    # OCR all pages
    print(f"📝 OCR-ing all {num_pages} pages...")
    ocr_results = build_page_number_index(client, images_dir, num_pages, output_path)
    
    print(f"\n✨ Done! Saved {len(ocr_results)} pages to {output_path}")
    

    # Load all the records and look for the index listing changes to specific streets
    ocr_rows = load_ocr_tsv(output_path)

    # Apply corrections
    print("🔧 Correcting OCR errors...")
    ocr_rows = clean_pdf_page_outliers(ocr_rows)
    ocr_rows = clean_year_outliers(ocr_rows)

    # Save corrected version (including correction flags)
    corrected_path = output_path.parent / "council_records_corrected.tsv"
    with open(corrected_path, 'w', newline='', encoding='utf-8') as f:
        # Get all unique fieldnames from all rows after corrections
        all_fields = set()
        for row in ocr_rows:
            all_fields.update(row.keys())
        fieldnames = sorted(list(all_fields))  # Sort for consistent ordering
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter='\t')
        writer.writeheader()
        writer.writerows(ocr_rows)
    print(f"✓ Saved corrected OCR to {corrected_path}")

    print("🔍 Parsing streets index...")
    index_entries = parse_streets_index(client, ocr_rows, images_dir, default_output_dir)

    # Look at the pages referred to in the index and compile a clean list
    print("🏙️ Extracting street events...")
    street_events = extract_street_events(client, ocr_rows, index_entries)

    # Save the results
    street_changes_path = output_path.parent / "street_changes.tsv"
    write_street_changes(street_events, street_changes_path)

    print(f"✨ Saved street changes to {street_changes_path}")

if __name__ == "__main__":
    exit(main())