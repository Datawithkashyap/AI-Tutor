from pathlib import Path
import streamlit as st

GUIDE_PATH = Path(__file__).resolve().parent.parent / "USER_GUIDE.md"


def render_user_guide(in_sidebar: bool = True) -> None:
    if not GUIDE_PATH.exists():
        msg = "USER_GUIDE.md not found in project root."
        st.sidebar.warning(msg) if in_sidebar else st.warning(msg)
        return

    guide_md = GUIDE_PATH.read_text(encoding="utf-8")
    if in_sidebar:
        with st.sidebar.expander("📖 User Guide & How to Use", expanded=False):
            st.markdown(guide_md)
    else:
        st.markdown(guide_md)
