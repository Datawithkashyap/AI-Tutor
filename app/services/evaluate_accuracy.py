import json
import os
from pathlib import Path
from dotenv import load_dotenv
from google import genai
from app.services.tutor_engine import generate_tutor_response, retrieve_ncert_context

load_dotenv()
API_KEY = os.getenv("GEMINI_API_KEY", "")
judge_client = genai.Client(api_key=API_KEY) if API_KEY else None

def keyword_score(answer: str, must_include: list[str]) -> float:
    if not must_include:
        return 100.0
    ans_lower = answer.lower()
    hits = sum(1 for kw in must_include if kw.lower() in ans_lower)
    return round((hits / len(must_include)) * 100, 1)

def judge_answer(question: str, reference: str, context: str, actual: str) -> dict:
    if not judge_client:
        return {"correctness": 0, "groundedness": 0, "note": "Add GEMINI_API_KEY in .env for LLM-as-Judge scoring."}

    prompt = f"""
Evaluate the AI Tutor's answer strictly as JSON with keys:
{{"correctness": int (0-5), "groundedness": int (0-5), "note": str}}

Question: {question}
Reference Answer: {reference}
Retrieved NCERT Context: {context[:1200] if context else "None"}
AI Tutor Answer: {actual}

Score correctness (factual match to reference) and groundedness (no unsupported hallucinations).
"""
    raw = judge_client.models.generate_content(model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"), contents=prompt).text
    cleaned = raw.strip().removeprefix("```json").removesuffix("```").strip()
    try:
        return json.loads(cleaned)
    except Exception:
        return {"correctness": 0, "groundedness": 0, "note": raw[:200]}

def run_evaluation(eval_path: str = "app/data/eval_set.json", out_path: str = "app/data/eval_report.json"):
    cases = json.loads(Path(eval_path).read_text(encoding="utf-8"))
    results = []

    for i, c in enumerate(cases, 1):
        context = retrieve_ncert_context(c["grade"], c["subject"], c["chapter"], c["question"])
        answer = generate_tutor_response(
            grade=c["grade"],
            subject=c["subject"],
            chapter=c["chapter"],
            mode="Concise Notes + Diagram",
            language=c.get("language", "English"),
            question=c["question"]
        )
        kw = keyword_score(answer, c.get("must_include", []))
        judged = judge_answer(c["question"], c["reference_answer"], context, answer)

        results.append({
            "case": i,
            "grade": c["grade"],
            "subject": c["subject"],
            "chapter": c["chapter"],
            "keyword_coverage_pct": kw,
            "correctness_0_to_5": judged.get("correctness", 0),
            "groundedness_0_to_5": judged.get("groundedness", 0),
            "judge_note": judged.get("note", "")
        })
        print(f"[{i}/{len(cases)}] Class {c['grade']} {c['subject']} -> Keyword: {kw}% | Correctness: {judged.get('correctness', 0)}/5 | Groundedness: {judged.get('groundedness', 0)}/5")

    avg_kw = round(sum(r["keyword_coverage_pct"] for r in results) / len(results), 1)
    avg_corr = round(sum(r["correctness_0_to_5"] for r in results) / len(results), 2)
    summary = {"average_keyword_pct": avg_kw, "average_correctness_5": avg_corr, "details": results}

    Path(out_path).write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nSaved full report to {out_path} | Avg Keyword: {avg_kw}% | Avg Correctness: {avg_corr}/5")

if __name__ == "__main__":
    run_evaluation()