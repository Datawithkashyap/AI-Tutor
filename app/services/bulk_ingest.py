import os, hashlib, requests, psycopg2
from pathlib import Path
from pypdf import PdfReader
from dotenv import load_dotenv

load_dotenv()
DB_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/pla_db")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text")

def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()

def extract_text(path: Path) -> str:
    try:
        if path.suffix.lower() == ".pdf":
            reader = PdfReader(str(path))
            return "\n\n".join(page.extract_text() or "" for page in reader.pages)
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception as e:
        print(f"  [SKIP BAD FILE] {path.name}: {e}")
        return ""

def chunk_text(text: str, max_chars: int = 850) -> list[str]:
    paragraphs = [p.strip() for p in text.split("\n\n") if len(p.strip()) > 30]
    chunks, current = [], ""
    for para in paragraphs:
        if len(current) + len(para) <= max_chars:
            current = f"{current}\n{para}".strip()
        else:
            if current:
                chunks.append(current)
            current = para[:max_chars]
    if current:
        chunks.append(current)
    return chunks

def get_embedding(text: str) -> str:
    resp = requests.post(
        f"{OLLAMA_URL}/api/embed",
        json={"model": EMBED_MODEL, "input": f"search_document: {text}"},
        timeout=60,
    )
    resp.raise_for_status()
    emb = resp.json()["embeddings"][0]
    return "[" + ",".join(str(x) for x in emb) + "]"

def run_bulk_ingest(base_dir: str = "app/data/pdfs"):
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT file_hash FROM ncert_chunks WHERE file_hash IS NOT NULL;")
    existing_hashes = {r[0] for r in cur.fetchall()}
    added_files, skipped_files, added_chunks = 0, 0, 0
    for file_path in Path(base_dir).rglob("*"):
        if file_path.suffix.lower() not in {".pdf", ".txt", ".md"}:
            continue
        f_hash = file_sha256(file_path)
        if f_hash in existing_hashes:
            skipped_files += 1
            continue
        parts = file_path.parts
        try:
            idx = parts.index("pdfs")
            grade = parts[idx + 1].replace("class_", "")
            subject = parts[idx + 2].replace("_", " ")
            chapter = file_path.stem.replace("_", " ")
        except (ValueError, IndexError):
            continue
        print(f"Ingesting Class {grade} | {subject} | {chapter}...")
        chunks = chunk_text(extract_text(file_path))
        if not chunks:
            print(f"  [SKIP] No extractable text in {file_path.name}")
            continue
        for chunk in chunks:
            emb_str = get_embedding(chunk)
            cur.execute(
                "INSERT INTO ncert_chunks (grade, subject, chapter, source_file, chunk_text, embedding, file_hash) VALUES (%s, %s, %s, %s, %s, %s::vector, %s)",
                (grade, subject, chapter, file_path.name, chunk, emb_str, f_hash),
            )
            added_chunks += 1
        conn.commit()
        existing_hashes.add(f_hash)
        added_files += 1
        print(f"  [OK] Saved {len(chunks)} chunks for {file_path.name}")
    cur.close()
    conn.close()
    print(f"\nDone: {added_files} new files ingested ({added_chunks} chunks), {skipped_files} skipped.")

if __name__ == "__main__":
    run_bulk_ingest()