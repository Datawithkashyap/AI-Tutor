import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mermaid_utils import render_mermaid_safe

import re
import requests

def safe_post_json(*args, **kwargs):
    resp = safe_post_json(*args, **kwargs)
    if not resp.ok:
        st.error(f"Backend error {resp.status_code}: {resp.text}")
        st.stop()
    try:
        return resp.json()
    except ValueError:
        st.error(f"Backend did not return JSON: {resp.text[:300]}")
        st.stop()

import streamlit as st

def render_file_uploader(key_prefix: str, label: str = "Upload notes or worksheet (PDF, DOCX, TXT, MD)"):
    """Renders a Streamlit file uploader and returns (filename, extracted_text) or (None, '')."""
    up = st.file_uploader(
        label,
        type=["pdf", "docx", "txt", "md"],
        key=f"uploader_{key_prefix}",
    )
    if up is not None:
        from app.services.file_reader import extract_uploaded_text
        raw = up.getvalue()
        content = extract_uploaded_text(up.name, raw)
        st.caption(f"Loaded **{up.name}** ({len(content)} characters extracted)")
        return up.name, content
    return None, ""

import streamlit.components.v1 as components

import os
_secret_url = None
try:
    if hasattr(st, "secrets") and "API_URL" in st.secrets:
        _secret_url = st.secrets.get("API_URL")
except Exception:
    _secret_url = None
API_URL = (_secret_url or os.getenv("API_URL", "http://127.0.0.1:8015")).rstrip("/")
st.set_page_config(page_title="Class 6–12 AI Tutor", page_icon="🎓", layout="wide")

def render_mermaid(code: str, height: int = 280):
    render_mermaid_safe(code, height=height)

try:
    _resp = requests.get(f"{API_URL}/api/v1/curriculum", timeout=10)
    _resp.raise_for_status()
    curriculum = _resp.json()
except Exception as e:
    st.error(f"Backend error at {API_URL}/api/v1/curriculum: {type(e).__name__}: {e}")
    st.stop()

with st.sidebar:
    st.header("?? Study Controls")
    grade = st.selectbox("Class", list(curriculum.keys()), format_func=lambda g: f"Class {g}")
    subjects_data = curriculum.get(grade) if isinstance(curriculum, dict) else None
    if not isinstance(subjects_data, dict) or not subjects_data:
        st.error(f"Unexpected curriculum format from backend for grade '{grade}': {curriculum}")
        st.stop()
    subject = st.selectbox("Subject", list(subjects_data.keys()))
    chapter = st.selectbox("Chapter", subjects_data[subject])
    language = st.radio("Language Mode", ["English", "Hinglish", "Hindi"], horizontal=True)
    mode = st.selectbox("Learning Mode", [
        "Concise Notes + Diagram",
        "Simple Explanation (ELI12)",
        "Step-by-Step Numericals",
        "5-Question Quick Quiz",
        "1-Minute Exam Revision",
    ])
    if st.button("Clear Chat"):
        st.session_state.messages = []
        st.rerun()

st.title(f"🎓 AI Tutor — Class {grade} • {subject}")
st.caption(f"Chapter: {chapter} | Language: {language} | Mode: {mode}")

tab_chat, tab_rev = st.tabs(["💬 AI Tutor Chat", "📄 Formula Sheet, Mind Map & PYQs"])

with tab_rev:
    rev = requests.get(f"{API_URL}/api/v1/revision/{grade}/{subject}/{chapter}", timeout=10).json()
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("⚡ High-Yield Formulas & Facts")
        for f in rev.get("formulas", []):
            st.info(f)
        st.subheader("📝 Board PYQ Templates")
        for q in rev.get("pyq_templates", []):
            st.markdown(f"- {q}")
    with col2:
        with st.expander("\U0001F4C4 Upload Notes for Formula Sheet / Mind Map / PYQs", expanded=False):
            rev_file_name, rev_file_text = render_file_uploader("revision", "Upload chapter PDF, DOCX, TXT, or MD")
            if rev_file_text and st.button("Summarize Uploaded File", key="btn_sum_rev"):
                with st.spinner("Generating custom formulas, Mind Map & PYQs from uploaded file..."):
                    try:
                        rr = requests.post(
                            f"{API_URL}/api/v1/tutor/api/v1/revision/from-text",
                            json={
                                "text": rev_file_text,
                                "grade": "8",
                                "subject": "Science",
                                "language": language,
                            },
                            timeout=120,
                        )
                        if rr.ok:
                            custom_rev = rr.json()
                            st.markdown("### Custom Formulas & Key Notes")
                            st.markdown(custom_rev.get("formulas", ""))
                            st.markdown("### Custom Mind Map")
                            render_mermaid(custom_rev.get("mindmap", "graph TD; A[Notes]-->B[Key Points];"), height=360)
                            st.markdown("### Custom PYQs")
                            st.markdown(custom_rev.get("pyqs", ""))
                        else:
                            st.error(f"Failed ({rr.status_code}): {rr.text}")
                    except requests.exceptions.ReadTimeout:
                        st.error("Generation timed out. Try a shorter document or retry.")
                st.text_area("Extracted Preview", rev_file_text[:1500], height=180)
        st.subheader("🧠 Chapter Mind Map")
        render_mermaid(rev.get("mindmap", "graph TD; A[Chapter]-->B[Concepts];"), height=360)

with tab_chat:
    if "messages" not in st.session_state:
        st.session_state.messages = []

    for i, msg in enumerate(st.session_state.messages):
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            for block in re.findall(r"```mermaid\s*(.*?)```", msg["content"], re.S):
                render_mermaid(block)
            if msg["role"] == "assistant":
                if st.button("🔊 Read Aloud", key=f"tts_{i}"):
                    audio_bytes = requests.post(
                        f"{API_URL}/api/v1/tutor/voice",
                        json={"text": msg["content"], "language": language},
                        timeout=120
                    ).content
                    st.audio(audio_bytes, format="audio/mp3")
                if st.button("\U0001F3AC Generate Animated Video Explanation", key=f"vid_msg_{i}"):
                    prev_q = st.session_state.messages[i-1]["content"] if i > 0 else "Explain this topic"
                    with st.spinner("Rendering animated slides & voiceover..."):
                        try:
                            vr = requests.post(
                                f"{API_URL}/api/v1/tutor/video",
                                json={"question": prev_q, "answer": msg["content"], "language": language},
                                timeout=120,
                            )
                            if vr.ok:
                                st.video(vr.content)
                            else:
                                st.error(f"Video generation failed ({vr.status_code}): {vr.text}")
                        except requests.exceptions.ReadTimeout:
                            st.error("Video generation timed out. Try again.")

    with st.expander("\U0001F4CE Attach Notes / PDF to Chat", expanded=False):
        chat_file_name, chat_file_text = render_file_uploader("chat", "Upload notes for this question")
    if prompt := st.chat_input("Ask any doubt from your chapter..."):
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            with st.spinner(f"Preparing {language} answer..."):
                res = requests.post(f"{API_URL}/api/v1/tutor/ask", json={
                    "grade": grade, "subject": subject, "chapter": chapter,
                    "mode": mode, "language": language, "question": prompt
                }, timeout=150)
                if hasattr(res, "json"):
                    if not res.ok:
                        st.error(f"Backend error {res.status_code}: {res.text}")
                        st.stop()
                    try:
                        res = res.json()
                    except ValueError:
                        st.error(f"Backend did not return JSON: {res.text[:300]}")
                        st.stop()
                answer = res.get("answer", "No response.")
                st.markdown(answer)
                for block in re.findall(r"```mermaid\s*(.*?)```", answer, re.S):
                    render_mermaid(block)
                ver = res.get("verification", {})
                status = ver.get("status", "Needs Review")
                reason = ver.get("reason", "")
                score = ver.get("score", 0)
                if status == "Verified":
                    st.success(f"✅ Verified Answer ({score}/5): {reason}")
                elif status == "Off-Topic":
                    st.error(f"? Off-Topic Alert ({score}/5): {reason}")
                else:
                    st.warning(f"⚠️ Needs Review ({score}/5): {reason}")
                st.session_state.messages.append({"role": "assistant", "content": answer})


def show_example_images(question_text: str):
    """Shows up to 3 relevant educational images for the topic using Wikimedia Commons."""
    try:
        from app.services.image_fetcher import fetch_topic_images
        # Extract meaningful topic words or use the question directly
        imgs = fetch_topic_images([question_text[:60]], limit=1)
        if imgs:
            cols = st.columns(len(imgs))
            for col, img in zip(cols, imgs):
                with col:
                    st.image(img["url"], caption=img["title"], use_container_width=True)
    except Exception:
        pass


# --- Quiz, Feedback & Personalized Recommendations ---
from ui.quiz_and_recs import render_quiz_and_recommendations
render_quiz_and_recommendations(
    grade=str(locals().get("grade", "8")),
    subject=str(locals().get("subject", "Science")),
    chapter=str(locals().get("chapter", "General")),
    language=str(locals().get("language", "English")),
)


# --- User Instructions Guide (sidebar expander) ---
try:
    from ui.user_guide import render_user_guide
except ModuleNotFoundError:
    from user_guide import render_user_guide

try:
    render_user_guide(in_sidebar=True)
except Exception as _guide_err:
    st.sidebar.error(f"User Guide error: {_guide_err}")
