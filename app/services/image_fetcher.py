import json
import urllib.parse
import urllib.request


def fetch_topic_images(keywords: list[str], limit: int = 3) -> list[dict]:
    """Fetches free educational image URLs from Wikimedia Commons (no API key needed)."""
    results = []
    for kw in keywords[:limit]:
        q = urllib.parse.quote(kw)
        url = (
            "https://commons.wikimedia.org/w/api.php"
            f"?action=query&generator=search&gsrnamespace=6&gsrlimit=1"
            f"&gsrsearch={q}&prop=imageinfo&iiprop=url&iiurlwidth=640&format=json"
        )
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AI-Tutor-K12/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                pages = data.get("query", {}).get("pages", {})
                for page in pages.values():
                    info = page.get("imageinfo", [{}])[0]
                    img_url = info.get("thumburl") or info.get("url")
                    if img_url and not img_url.lower().endswith((".svg", ".pdf", ".tif")):
                        results.append({"title": kw, "url": img_url})
                        break
        except Exception:
            continue
    return results
