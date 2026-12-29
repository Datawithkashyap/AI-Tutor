import json
import requests
import streamlit as st

API_BASE = "http://127.0.0.1:8015"


def render_source_badge(source_badge: str, latency_s: float | None = None) -> None:
    label = source_badge or "AI Tutor"
    low = label.lower()
    if "ncert" in low and "web" not in low:
        bg, fg = "#DCFCE7", "#166534"
    elif "web" in low:
        bg, fg = "#DBEAFE", "#1E40AF"
    elif "safety" in low:
        bg, fg = "#FEE2E2", "#991B1B"
    else:
        bg, fg = "#FEF3C7", "#92400E"

    lat = f" · {latency_s:.2f}s" if isinstance(latency_s, (int, float)) else ""
    st.markdown(
        f'<span style="background:{bg};color:{fg};padding:3px 9px;'
        f'border-radius:12px;font-size:12px;font-weight:600;">{label}{lat}</span>',
        unsafe_allow_html=True,
    )


def render_v3_sidebar_controls() -> tuple[int, bool]:
    st.sidebar.markdown("---")
    st.sidebar.subheader("V3 Tutor Controls")
    hint_level = st.sidebar.select_slider(
        "Socratic Hint Ladder",
        options=[0, 1, 2, 3],
        value=0,
        format_func=lambda x: {
            0: "0 — Direct Answer",
            1: "1 — Concept Hint Only",
            2: "2 — First Step Only",
            3: "3 — Full Solution + Mistake",
        }[x],
    )
    use_web = st.sidebar.toggle("Live Web Sources", value=False)
    return hint_level, use_web


def render_photo_doubt_widget(grade: str, subject: str, chapter: str, language: str) -> None:
    with st.expander("Upload Photo Doubt (Homework / Question Image)"):
        img = st.file_uploader("Upload JPG/PNG", type=["png", "jpg", "jpeg"])
        note = st.text_input("Optional question note", value="Solve this step by step.")
        if img and st.button("Solve Photo Doubt"):
            with st.spinner("Analyzing image..."):
                files = {"file": (img.name, img.getvalue(), img.type or "image/png")}
                data = {"grade": str(grade), "subject": subject, "chapter": chapter, "language": language, "question": note}
                r = requests.post(f"{API_BASE}/api/v1/tutor/image", files=files, data=data, timeout=60)
                if r.ok:
                    res = r.json()
                    render_source_badge(res.get("source_badge", "Image Tutor"), res.get("latency_s"))
                    st.markdown(res.get("answer", ""))
                else:
                    st.error(f"Photo doubt failed ({r.status_code}): {r.text[:200]}")


def stream_tutor_reply(payload: dict) -> str:
    """Stream tokens from /api/v1/tutor/stream using Server-Sent Events."""
    placeholder = st.empty()
    full_text = ""
    with requests.post(f"{API_BASE}/api/v1/tutor/stream", json=payload, stream=True, timeout=60) as r:
        r.raise_for_status()
        for raw_line in r.iter_lines(decode_unicode=True):
            if not raw_line:
                continue
            line = raw_line[5:].strip() if raw_line.startswith("data:") else raw_line.strip()
            if line == "[DONE]":
                break
            try:
                chunk = json.loads(line)
                token = chunk.get("token") or chunk.get("delta") or chunk.get("text") or ""
            except Exception:
                token = line
            full_text += token
            placeholder.markdown(full_text + "▌")
    placeholder.markdown(full_text)
    return full_text