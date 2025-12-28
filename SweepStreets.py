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

def find_streets_index(client, image_dir, max_pages=20):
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

def build_page_number_index(client, image_dir, num_pages, sample_interval=20):
    """Build index mapping PDF page numbers to original document page numbers"""
    cache_file = Path(image_dir).parent / "original_vs_pdf_page_numbers.json"
    
    # Check if already built
    if cache_file.exists():
        with open(cache_file, 'r') as f:
            print("   (using cached page number index)")
            return json.load(f)
    
    page_mapping = {}
    
    for pdf_page in range(1, num_pages + 1, sample_interval):
        print(f"   Checking page {pdf_page}/{num_pages}...", end=" ")
        img_path = Path(image_dir) / f"page_{pdf_page:04d}.png"
        
        with open(img_path, 'rb') as f:
            img_data = base64.standard_b64encode(f.read()).decode()
        
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=500,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                    {"type": "text", "text": """What is the original page number shown on this document page? 
                    Also extract any date visible (year, month, day if available).
                    Respond with JSON: {"original_page": number or null, "date": "YYYY-MM-DD" or "YYYY" or null}"""}
                ]
            }]
        )
        
        try:
            result = response.content[0].text.strip()
            
            # Debug: print what we got
            if not result:
                print(f"error: empty response")
                page_mapping[str(pdf_page)] = {"original_page": None, "date": None}
                continue
            
            # Try to extract JSON
            if result.startswith('```'):
                result = result.split('```')[1].lstrip('json').strip()
            
            # Look for JSON object anywhere in the response
            json_start = result.find('{')
            json_end = result.rfind('}') + 1
            if json_start != -1 and json_end > json_start:
                result = result[json_start:json_end]
            
            data = json.loads(result)
            page_mapping[str(pdf_page)] = {
                "original_page": data.get("original_page"),
                "date": data.get("date")
            }
            print(f"original p.{data.get('original_page', '?')}, {data.get('date', 'no date')}")
        except json.JSONDecodeError as e:
            print(f"error: JSON parse failed")
            print(f"        Response was: {response.content[0].text[:100]}")
            page_mapping[str(pdf_page)] = {"original_page": None, "date": None}
        except Exception as e:
            print(f"error: {str(e)[:80]}")
            page_mapping[str(pdf_page)] = {"original_page": None, "date": None}
        
        time.sleep(1)
    
    # Save the mapping
    with open(cache_file, 'w') as f:
        json.dump(page_mapping, f, indent=2)
    
    return page_mapping

def process_street_page(client, image_path, street_name, expected_event):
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

def process_all_streets(client, image_dir, index_entries, output_tsv):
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

def main():
    parser = argparse.ArgumentParser(description="🧹✨ The SALEM STREET SWEEPER 🏛️📜")
    parser.add_argument("pdf_path", help="Path to PDF file")
    parser.add_argument("-o", "--output", help="Output TSV file (default: files/parsed_records/<pdf_name>/streets.tsv)")
    parser.add_argument("-w", "--work-dir", help="Working directory (default: files/parsed_records/<pdf_name>/work)")
    parser.add_argument("-k", "--api-key", help="Anthropic API key")
    parser.add_argument("--index-pages", type=int, default=20, help="Pages to search for index")
    parser.add_argument("--dpi", type=int, default=300, help="DPI for conversion")
    parser.add_argument("--dry-run", action="store_true", help="Only find index")
    args = parser.parse_args()
    
    # Setup paths based on PDF filename
    pdf_path = Path(args.pdf_path)
    pdf_stem = pdf_path.stem  # e.g., "SALEM CITY COUNCIL RECORDS 1852-1865 VOLS 3-4"
    
    default_output_dir = Path("files/parsed_records") / pdf_stem
    default_output_dir.mkdir(parents=True, exist_ok=True)
    
    output_path = Path(args.output) if args.output else default_output_dir / "streets.tsv"
    work_dir = Path(args.work_dir) if args.work_dir else default_output_dir / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    
    # Setup client
    client = anthropic.Anthropic(api_key=args.api_key) if args.api_key else anthropic.Anthropic()
    images_dir = work_dir / "pages"
    
    print("🧹✨ The SALEM STREET SWEEPER 🏛️📜\n")
    
    # Convert PDF
    print("📸 Converting PDF...")
    num_pages = split_pdf_to_images(args.pdf_path, images_dir, args.dpi)
    
    # Build page number index
    print(f"📋 Building page number index...")
    page_mapping = build_page_number_index(client, images_dir, num_pages)
    
    # Find index
    print(f"🔍 Searching for index...")
    index_page, index_entries = find_streets_index(client, images_dir, args.index_pages)
    if not index_page:
        print("❌ Index not found")
        return 1
    print(f"✓ Found {len(index_entries)} entries on page {index_page}")
    
    if args.dry_run:
        return 0
    
    # Process streets
    print(f"🏙️  Processing streets...")
    results = process_all_streets(client, images_dir, index_entries, output_path)
    print(f"\n✨ Done! Saved {len(results)} records to {output_path}")
    
    return 0

if __name__ == "__main__":
    exit(main())