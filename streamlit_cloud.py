import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import requests
import streamlit as st

# 1. Load Streamlit Secrets into os.environ (same pattern as BIC)
for _key in ("GEMINI_API_KEY", "GEMINI_MODEL", "DATABASE_URL", "GROQ_API_KEY"):
    try:
        if _key in st.secrets and not os.environ.get(_key):
            os.environ[_key] = str(st.secrets[_key])
    except Exception:
        pass

# 2. Boot FastAPI in-process once (no Render, no port 8015 needed)
@st.cache_resource
def _get_inprocess_client():
    from fastapi.testclient import TestClient
    from app.main import app as fastapi_app
    return TestClient(fastapi_app)

class _CompatResp:
    def __init__(self, r):
        self._r = r
        self.ok = r.is_success
    def __getattr__(self, name):
        return getattr(self._r, name)

_ORIG_GET = requests.get
_ORIG_POST = requests.post
_ORIG_DELETE = requests.delete
_LOCAL_PREFIX = "http://127.0.0.1:8015"

def _route(method, orig_fn, url, *args, **kwargs):
    if isinstance(url, str) and url.startswith(_LOCAL_PREFIX):
        path = url[len(_LOCAL_PREFIX):] or "/"
        kwargs.pop("timeout", None)
        kwargs.pop("stream", None)
        client = _get_inprocess_client()
        return _CompatResp(getattr(client, method)(path, *args, **kwargs))
    return orig_fn(url, *args, **kwargs)

requests.get = lambda url, *a, **kw: _route("get", _ORIG_GET, url, *a, **kw)
requests.post = lambda url, *a, **kw: _route("post", _ORIG_POST, url, *a, **kw)
requests.delete = lambda url, *a, **kw: _route("delete", _ORIG_DELETE, url, *a, **kw)

# 3. Run your existing Streamlit UI unchanged
runpy.run_path(str(ROOT / "ui" / "streamlit_app.py"), run_name="__main__")
