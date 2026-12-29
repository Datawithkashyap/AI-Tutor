import re

BLOCKED_TERMS = (
    "bomb making",
    "self harm",
    "suicide instructions",
    "hack password",
    "cheat in exam",
)

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"\b(?:\+?\d{1,3}[\s-]?)?\d{10}\b")


def sanitize_student_query(text: str) -> tuple[str, bool, str]:
    """Clean basic PII and block unsafe queries for K-12 tutoring."""
    if not isinstance(text, str):
        return "", False, "Please enter a valid question."

    cleaned = text.strip()
    if not cleaned:
        return "", False, "Please enter a question to get started."

    low = cleaned.lower()
    if any(term in low for term in BLOCKED_TERMS):
        return "", False, "I can only help with safe, educational K-12 questions."

    cleaned = EMAIL_RE.sub("[email removed]", cleaned)
    cleaned = PHONE_RE.sub("[phone removed]", cleaned)
    return cleaned, True, ""