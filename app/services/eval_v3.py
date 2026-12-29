import json
import re
from pathlib import Path
from app.services.enhanced_tutor import answer_enhanced

GOLDEN = Path("app/data/golden_eval_set.json")
OUT = Path("app/data/eval_v3_report.json")


def check_mermaid_valid(text: str) -> tuple[bool, str]:
    blocks = re.findall(r"```mermaid\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if not blocks:
        return False, "missing ```mermaid block"
    for blk in blocks:
        for line in blk.splitlines():
            if ("(" in line or ":" in line) and "[" in line and "]" in line and '"' not in line:
                return False, f"unquoted label with () or ':' -> {line.strip()[:60]}"
    return True, "ok"


def run_eval() -> None:
    cases = json.loads(GOLDEN.read_text(encoding="utf-8"))
    results, passed = [], 0
    for c in cases:
        res = answer_enhanced(c["grade"], c["subject"], c["chapter"], c["question"], language=c["language"])
        ans = res.get("answer", "")
        low = ans.lower()
        missing = [k for k in c.get("must_contain_all", []) if k.lower() not in low]
        m_ok, m_msg = (True, "not required")
        if c.get("require_mermaid"):
            m_ok, m_msg = check_mermaid_valid(ans)
        ok = (not missing) and m_ok
        if ok:
            passed += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {c['id']} | badge={res.get('source_badge')} | {res.get('latency_s')}s | missing={missing} | mermaid={m_msg}")
        results.append({**c, "pass": ok, "missing": missing, "mermaid": m_msg, "source_badge": res.get("source_badge"), "latency_s": res.get("latency_s")})

    OUT.write_text(json.dumps({"passed": passed, "total": len(cases), "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nDeterministic Eval Score: {passed}/{len(cases)} saved -> {OUT}")


if __name__ == "__main__":
    run_eval()