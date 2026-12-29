import os
from pathlib import Path
from pypdf import PdfReader
import psycopg2
from dotenv import load_dotenv
from google import genai

load_dotenv()
DB_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/pla_db")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

def chunk_text(text: str, max_chars: int = 800, overlap: int = 120) -> list[str]:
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

def get_embedding(text: str) -> list[float] | None:
    if not client:
        return None
    resp = client.models.embed_content(model="text-embedding-004", contents=text)
    return resp.embeddings[0].values

def ingest_all_pdfs(base_dir: str = "app/data/pdfs"):
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    count = 0

    for pdf_path in Path(base_dir).rglob("*.pdf"):
        # Expected path: app/data/pdfs/class_10/Science/ChapterName.pdf
        parts = pdf_path.parts
        try:
            idx = parts.index("pdfs")
            grade = parts[idx + 1].replace("class_", "")
            subject = parts[idx + 2]
            chapter = pdf_path.stem.replace("_", " ")
        except (ValueError, IndexError):
            print(f"Skipping unexpected path: {pdf_path}")
            continue

        reader = PdfReader(str(pdf_path))
        full_text = "\n\n".join(page.extract_text() or "" for page in reader.pages)
        chunks = chunk_text(full_text)

        for chunk in chunks:
            emb = get_embedding(chunk)
            emb_str = f"[{','.join(str(x) for x in emb)}]" if emb else None
            cur.execute(
                """
                INSERT INTO ncert_chunks (grade, subject, chapter, source_file, chunk_text, embedding)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (grade, subject, chapter, pdf_path.name, chunk, emb_str)
            )
            count += 1

    conn.commit()
    cur.close()
    conn.close()
    print(f"Ingestion complete: {count} chunks inserted into ncert_chunks.")

if __name__ == "__main__":
    ingest_all_pdfs()