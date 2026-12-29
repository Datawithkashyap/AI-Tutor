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
import streamlit.components.v1 as components

API_URL = "http://127.0.0.1:8015/api/v1"
st.set_page_config(page_title="Class 6–12 AI Tutor", page_icon="🎓", layout="wide")

def render_mermaid(code: str, height: int = 280):
    render_mermaid_safe(code, height=height)

try:
    curriculum = requests.get(f"{API_URL}/curriculum", timeout=5).json()
except Exception:
    st.error("Backend not running. Start FastAPI on port 8015.")
    st.stop()

with st.sidebar:
    st.header("📚 Study Controls")
    grade = st.selectbox("Class", list(curriculum.keys()), format_func=lambda g: f"Class {g}")
    subject = st.selectbox("Subject", list(curriculum[grade].keys()))
    chapter = st.selectbox("Chapter", curriculum[grade][subject])
    language = st.radio("Language Mode", ["English", "Hinglish", "Hindi"], horizontal=True)
    mode = st.selectbox("Learning Mode", [
        "Concise Notes + Diagram",
        "Simple Explanation (ELI12)",
        "Step-by-Step Numericals",
        "5-Question Quick Quiz",
        "1-Minute Exam Revision"
    ])
    if st.button("Clear Chat"):
        st.session_state.messages = []
        st.rerun()

st.title(f"🎓 AI Tutor — Class {grade} • {subject}")
st.caption(f"Chapter: {chapter} | Language: {language} | Mode: {mode}")

tab_chat, tab_rev = st.tabs(["💬 AI Tutor Chat", "📄 Formula Sheet, Mind Map & PYQs"])

with tab_rev:
    rev = requests.get(f"{API_URL}/revision/{grade}/{subject}/{chapter}", timeout=10).json()
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("⚡ High-Yield Formulas & Facts")
        for f in rev.get("formulas", []):
            st.info(f)
        st.subheader("📝 Board PYQ Templates")
        for q in rev.get("pyq_templates", []):
            st.markdown(f"- {q}")
    with col2:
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
                        f"{API_URL}/tutor/voice",
                        json={"text": msg["content"], "language": language},
                        timeout=30
                    ).content
                    st.audio(audio_bytes, format="audio/mp3")

    if prompt := st.chat_input("Ask any doubt from your chapter..."):
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            with st.spinner(f"Preparing {language} answer..."):
                res = requests.post(f"{API_URL}/tutor/ask", json={
                    "grade": grade, "subject": subject, "chapter": chapter,
                    "mode": mode, "language": language, "question": prompt
                }, timeout=60)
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
                st.session_state.messages.append({"role": "assistant", "content": answer})