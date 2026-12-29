from io import BytesIO
from pypdf import PdfReader
from docx import Document


def extract_uploaded_text(filename: str, raw_bytes: bytes, max_chars: int = 8000) -> str:
    """Extracts text from PDF, DOCX, TXT, or MD uploads safely."""
    name = filename.lower()
    text = ""
    try:
        if name.endswith(".pdf"):
            reader = PdfReader(BytesIO(raw_bytes))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        elif name.endswith(".docx"):
            doc = Document(BytesIO(raw_bytes))
            text = "\n".join(p.text for p in doc.paragraphs)
        elif name.endswith((".txt", ".md")):
            text = raw_bytes.decode("utf-8", errors="replace")
    except Exception as exc:
        return f"[Could not extract text from {filename}: {type(exc).__name__}]"
    return text.strip()[:max_chars]
