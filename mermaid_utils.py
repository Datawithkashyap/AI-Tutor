import re
import streamlit.components.v1 as components


def sanitize_mermaid(code: str) -> str:
    """Clean and quote Mermaid v11 node labels and edge labels idempotently."""
    text = code.strip()
    text = re.sub(r"^(graph|flowchart)\s+(TD|TB|LR|RL|BT)\s*;?\s*", r"\1 \2\n", text)
    text = text.replace("**", "").replace("`", "").replace('""', '"')

    def quote_label(open_ch: str, close_ch: str):
        def _repl(match: re.Match) -> str:
            node_id = match.group(1)
            label = match.group(2).strip().strip('"').replace('"', "'")
            return f'{node_id}{open_ch}"{label}"{close_ch}'
        return _repl

    text = re.sub(r'(\b[A-Za-z0-9_]+)\[([^\[\]\n]+)\]', quote_label("[", "]"), text)
    text = re.sub(r'(\b[A-Za-z0-9_]+)\{([^\{\}\n]+)\}', quote_label("{", "}"), text)
    text = re.sub(
        r'\|([^|\n]+)\|',
        lambda m: f'|"{m.group(1).strip().strip(chr(34)).replace(chr(34), chr(39))}"|',
        text,
    )
    return text.strip()


def sanitize_mermaid_blocks_in_markdown(markdown_text: str) -> str:
    """Find every ```mermaid ... ``` block in an LLM response and sanitize it."""
    return re.sub(
        r"```mermaid\s*\n(.*?)\n```",
        lambda m: f"```mermaid\n{sanitize_mermaid(m.group(1))}\n```",
        markdown_text,
        flags=re.DOTALL | re.IGNORECASE,
    )


def render_mermaid_safe(raw_code: str, height: int = 360) -> None:
    """Render Mermaid v11 safely with parse() + try/catch fallback."""
    clean_code = sanitize_mermaid(raw_code)
    safe_js = clean_code.replace("\\", "\\\\").replace("`", "\\`").replace("$", "\\$")
    html = f"""
<div id="mmd-container" style="color:#e5e7eb;font-family:sans-serif;font-size:13px;"></div>
<script type="module">
  import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs';
  mermaid.initialize({{ startOnLoad: false, theme: 'dark', suppressErrorRendering: true }});
  const code = `{safe_js}`;
  try {{
    await mermaid.parse(code);
    const {{ svg }} = await mermaid.render('mmd-svg', code);
    document.getElementById('mmd-container').innerHTML = svg;
  }} catch (err) {{
    document.getElementById('mmd-container').innerHTML =
      '<pre style="background:#1f2937;padding:12px;border-radius:8px;overflow:auto;">' +
      code.replace(/</g, '&lt;') + '</pre>';
  }}
</script>
"""
    components.html(html, height=height, scrolling=True)
