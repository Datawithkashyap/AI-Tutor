import json
import os
import re
import psycopg2
import streamlit as st
from google import genai

DB_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/pla_db")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


def _get_conn():
    return psycopg2.connect(DB_URL, connect_timeout=4)


def _generate_quiz_mcqs(grade: str, subject: str, chapter: str, language: str, n: int = 3):
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return None, "GEMINI_API_KEY is missing in .env / Streamlit Secrets."
    client = genai.Client(api_key=api_key)
    prompt = f"""Generate {n} NCERT-aligned MCQ questions for Class {grade}, {subject}, chapter '{chapter}'.
Language: {language}.
Return ONLY valid JSON (no markdown fences) as a list of objects with keys:
- "question": string
- "options": list of 4 short strings
- "answer_index": integer 0-3
- "explanation": concise 1-2 sentence feedback explaining the right concept
- "misconception": short label (3-6 words) for the common mistake tested"""
    resp = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
    raw = (resp.text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    return json.loads(raw), None


def _record_attempt(student_id, grade, subject, chapter, question, is_correct, misconception):
    try:
        with _get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                """INSERT INTO k12_assessment_attempts
                   (student_id, grade, subject, chapter, question, is_correct, misconception)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (student_id, str(grade), subject, chapter, question[:400], is_correct,
                 None if is_correct else misconception[:120]),
            )
            delta = 10 if is_correct else -5
            cur.execute(
                """INSERT INTO k12_learner_mastery
                   (student_id, grade, subject, chapter, mastery_score, attempts,
                    correct_attempts, wrong_streak, last_misconception)
                   VALUES (%s, %s, %s, %s, %s, 1, %s, %s, %s)
                   ON CONFLICT (student_id, grade, subject, chapter) DO UPDATE SET
                     mastery_score = GREATEST(0, LEAST(100, k12_learner_mastery.mastery_score + %s)),
                     attempts = k12_learner_mastery.attempts + 1,
                     correct_attempts = k12_learner_mastery.correct_attempts + %s,
                     wrong_streak = CASE WHEN %s THEN 0 ELSE k12_learner_mastery.wrong_streak + 1 END,
                     last_misconception = CASE WHEN %s THEN k12_learner_mastery.last_misconception ELSE %s END,
                     updated_at = NOW()""",
                (
                    student_id, str(grade), subject, chapter,
                    60 if is_correct else 40,
                    1 if is_correct else 0,
                    0 if is_correct else 1,
                    None if is_correct else misconception[:120],
                    delta,
                    1 if is_correct else 0,
                    is_correct,
                    is_correct,
                    misconception[:120],
                ),
            )
        return True
    except Exception:
        return False


def _get_recommendations(student_id: str, limit: int = 3):
    try:
        with _get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT grade, subject, chapter, mastery_score, wrong_streak, last_misconception
                   FROM k12_learner_mastery
                   WHERE student_id = %s
                   ORDER BY mastery_score ASC, wrong_streak DESC, updated_at DESC
                   LIMIT %s""",
                (student_id, limit),
            )
            return cur.fetchall(), True
    except Exception:
        return [], False


def render_quiz_and_recommendations(grade: str, subject: str, chapter: str,
                                    language: str = "English", student_id: str = "student_1"):
    st.divider()
    st.subheader("Interactive Quiz, Feedback & Recommendations")

    col_q, col_r = st.columns([1.4, 1])

    with col_q:
        quiz_key = f"quiz_{grade}_{subject}_{chapter}_{language}"
        if st.button("Generate 3-Question Chapter Quiz", key="gen_quiz_btn"):
            with st.spinner("Creating NCERT MCQs..."):
                try:
                    items, err = _generate_quiz_mcqs(grade, subject, chapter, language, n=3)
                    if err:
                        st.error(err)
                    else:
                        st.session_state[quiz_key] = items
                except Exception as e:
                    st.error(f"Quiz generation failed: {type(e).__name__}: {e}")

        items = st.session_state.get(quiz_key)
        if items:
            with st.form(key=f"form_{quiz_key}"):
                choices = []
                for idx, q in enumerate(items):
                    st.markdown(f"**Q{idx+1}. {q['question']}**")
                    c = st.radio(
                        f"Select answer for Q{idx+1}",
                        q["options"],
                        index=None,
                        key=f"{quiz_key}_opt_{idx}",
                        label_visibility="collapsed",
                    )
                    choices.append(c)
                submitted = st.form_submit_button("Submit Quiz & Get Feedback")

            if submitted:
                score = 0
                saved_any = False
                for idx, q in enumerate(items):
                    picked = choices[idx]
                    correct_text = q["options"][q["answer_index"]]
                    is_correct = (picked == correct_text)
                    if is_correct:
                        score += 1
                        st.success(f"Q{idx+1}: Correct! {q['explanation']}")
                    else:
                        st.error(f"Q{idx+1}: Correct answer is **{correct_text}**. {q['explanation']}")
                    saved_any |= _record_attempt(
                        student_id, grade, subject, chapter,
                        q["question"], is_correct, q.get("misconception", "Concept gap"),
                    )
                st.info(f"Score: **{score} / {len(items)}**" + (" · Saved to mastery DB." if saved_any else " · (DB offline; feedback shown locally.)"))

    with col_r:
        st.markdown("**Recommended Next Steps**")
        recs, db_ok = _get_recommendations(student_id)
        if recs:
            for g, subj, chap, mscore, streak, misc in recs:
                hint = f" · Review: *{misc}*" if misc else ""
                tag = "High Priority" if (mscore < 50 or streak >= 2) else "Keep Practicing"
                st.warning(f"**{tag} — Class {g} {subj}:** {chap}\n\nMastery: **{mscore}%** · Wrong streak: **{streak}**{hint}")
        elif db_ok:
            st.info("Take a chapter quiz to unlock personalized study recommendations.")
        else:
            st.caption("Connect PostgreSQL/Neon (`DATABASE_URL`) to load persistent recommendations.")
