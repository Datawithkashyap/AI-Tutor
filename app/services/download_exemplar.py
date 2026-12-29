import re
import time
from pathlib import Path
from urllib.parse import urljoin
import requests
import urllib3
from bs4 import BeautifulSoup

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BASE_DIR = Path("app/data/pdfs")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}

ROMAN_TO_NUM = {
    "VI": "6", "VII": "7", "VIII": "8",
    "IX": "9", "X": "10", "XI": "11", "XII": "12"
}

def clean_name(text: str) -> str:
    text = re.sub(r"[^\w\s-]", "", text).strip()
    return re.sub(r"\s+", "_", text)[:80]

def fetch_url(url: str, stream: bool = False):
    try:
        return requests.get(url, headers=HEADERS, timeout=30, stream=stream)
    except requests.exceptions.SSLError:
        return requests.get(url, headers=HEADERS, timeout=30, stream=stream, verify=False)

def download_file(url: str, dest: Path) -> bool:
    if dest.exists() and dest.stat().st_size > 1000:
        print(f"  [SKIP] Exists: {dest.name}")
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    resp = fetch_url(url, stream=True)
    resp.raise_for_status()
    with dest.open("wb") as f:
        for chunk in resp.iter_content(chunk_size=8192):
            if chunk:
                f.write(chunk)
    print(f"  [OK] {dest}")
    return True

def scrape_exemplar(page_url: str, target_classes: list[str] | None = None):
    print(f"Fetching: {page_url}")
    resp = fetch_url(page_url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    pdf_links = soup.find_all("a", href=re.compile(r"\.pdf$", re.I))
    print(f"Found {len(pdf_links)} total PDF links on the page.")

    downloaded = 0
    seq_counter = {}

    for a in pdf_links:
        href = a["href"].strip()
        full_url = urljoin(page_url, href)
        label = a.get_text(" ", strip=True) or Path(href).stem

        # Match /exemplarproblem/classVI/mathematics/file.pdf
        m = re.search(r"class(VI|VII|VIII|IX|X|XI|XII)/([^/]+)/", href, re.I)
        if m:
            roman = m.group(1).upper()
            grade = ROMAN_TO_NUM.get(roman, "unknown")
            subject = clean_name(m.group(2).title())
        else:
            continue

        if target_classes and grade not in target_classes:
            continue

        key = (grade, subject)
        seq_counter[key] = seq_counter.get(key, 0) + 1
        prefix = f"{seq_counter[key]:02d}"

        filename = f"{prefix}_{clean_name(label)}.pdf"
        dest = BASE_DIR / f"class_{grade}" / subject / filename

        try:
            if download_file(full_url, dest):
                downloaded += 1
                time.sleep(0.2)
        except Exception as e:
            print(f"  [ERR] Failed {full_url}: {e}")

    print(f"\nFinished! {downloaded} new PDFs downloaded in sequence.")

if __name__ == "__main__":
    import sys
    url = sys.argv[1] if len(sys.argv) > 1 else "https://ncert.nic.in/exemplar-problems.php?ln=en"
    classes = sys.argv[2].split(",") if len(sys.argv) > 2 else None
    scrape_exemplar(url, classes)