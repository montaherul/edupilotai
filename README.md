# EduPilot AI

EduPilot AI is a complete multi-agent AI tutoring system for **Python programming basics**. Four specialist agents — Tutor, Assessment, Knowledge Analysis and Learning Planner — are coordinated by one LangGraph orchestrator. The Tutor explains topics from approved course notes retrieved from a local Chroma index, the Assessment agent generates and grades quizzes (grading is pure Python), BKT tracks mastery after every answer, and the Planner recommends what to study next from measured mastery and prerequisite order.

The LLM layer uses **Gemini as primary** and **Groq as automatic fallback**. Everything runs on free tiers, locally, with no GPU. The Streamlit app is a **frontend only**: it talks over HTTP to the FastAPI backend, which owns the agents, BKT, and the same SQLite database file (`edupilot.db`).

## Architecture

```
   Student
      |
      v
   Streamlit UI (app.py)  -------- httpx -------->  FastAPI (api/main.py)
      |                                                   |
      |                                                   v
      |                                      LangGraph Orchestrator (edupilot/graph.py)
      |                                      routing rules + MAX_STEPS=10
      |                                                   |
      |                    +------------------+-----------+-----------+------------------+
      |                    v                  v                       v                  v
      |              Tutor agent        Assessment agent      Analysis agent      Planner agent
      |              grounded steps      generate + grade      BKT + trends        rule-based choice
      |                    |                  |                       |                  |
      |                    +-------- retrieved_context (top-3) --------+------------------+
      |                                      |
      |                    +-----------------+------------------+
      |                    v                                   v
      |        Chroma (data/materials/*.md)          BKT (edupilot/bkt.py)
      |        offline persistent embeddings          pure probability math
      |                    |
      |                    v
      |        Postgres (edupilot/db.py): students, topics, attempts, mastery, agent_logs
      |                    |
      v                    v
   score, feedback, mastery bars, weak topics, trends, recommendation
```

### Shared state (`edupilot/state.py`)

`EduState` is the contract every agent reads and writes. One writer per field keeps debugging unambiguous:

| Field | Written by |
| --- | --- |
| `student_id`, `query`, `intent`, `subject`, `topic`, `step_count`, `messages` | Orchestrator |
| `retrieved_context` | Orchestrator (Chroma retrieval) |
| `explanation` | Tutor |
| `quiz`, `answers`, `results`, `score` | Assessment |
| `mastery`, `weak_topics`, `trends`, `analysis_summary` | Analysis |
| `recommendation` | Planner |
| `error` | Whichever node caught a failure |

Routing order: quiz keywords → Assessment (generate); submitted answers → Assessment (grade) → Analysis → Planner; progress keywords → Analysis → Planner; planning keywords → Planner; otherwise Tutor. The graph stops after 10 hops.

## Setup

Requires Python 3.11 or newer.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env        # Windows (macOS/Linux: cp .env.example .env)
```

Edit `.env` and add your keys. `API_URL` defaults to `http://localhost:8000` and can be changed there.

### Free API keys

- **Gemini:** [aistudio.google.com](https://aistudio.google.com) → **Get API key** → paste into `GEMINI_API_KEY`.
- **Groq:** [console.groq.com](https://console.groq.com) → **API Keys** → create one → paste into `GROQ_API_KEY`.

Both have free tiers. If Gemini fails or rate-limits, `edupilot/llm.py` retries once with Groq automatically. If a key is missing, the app still works: lessons come from the topic catalogue, quizzes fall back to 3 built-in questions, and grading/BKT/planning are code-based. Never commit `.env`.

## How to run

Use `run_all.bat` (Windows), or start the backend first and then the Streamlit frontend in a second terminal:

```bash
python -m uvicorn backend.main:app --port 8000
python -m streamlit run app.py
```

Check that the server is alive at `http://localhost:8000/health` — it returns `{"status":"ok"}`.  
The automatic API documentation is at `http://localhost:8000/docs`.

The backend reuses the existing agents, BKT logic, and the same SQLite database file (`edupilot.db`), so existing students, mastery values, attempts, and mistakes stay exactly as they are.

### Backend endpoints

- `GET /health` — server liveness check.
- `POST /session` — create or load a student and return mastery for all topics.
- `GET /topics` — topic list with prerequisites.
- `POST /tutor` — run one tutor turn (question + chat history).
- `POST /quiz/start` — generate a quiz with adaptive difficulty from current mastery.
- `POST /quiz/submit` — grade answers, update BKT, save wrong answers to the Mistake Notebook, return score, feedback, and new mastery.
- `GET /progress/{student}` — mastery, history, weekly summary, topics table, last attempts, and Mistake Notebook contents.
- `POST /mistakes/practice` — build a practice quiz from saved mistakes; submit it through `/quiz/submit`.
- `POST /group/quiz` — same quiz for 2–4 named students; grades each student and updates each mastery separately.
- `POST /bengali` — short Bengali explanation for the current topic.

The Mistake Notebook is derived from wrong answers already stored in `attempts` (no data reset). A correct practice answer still updates BKT.

### Tests and evaluation

```bash
python -m pytest -q
python eval/run_eval.py
```

`eval/run_eval.py` reports task completion, routing accuracy, average latency, a BKT sanity replay, grading agreement with the answer keys, and a five-task single-agent baseline comparison. It runs without API keys: the built-in question bank and stored explanations keep the loop alive, and baseline calls are reported as incomplete instead of crashing.

### Completed features

- **Learn:** grounded tutor chat, greetings/off-topic guardrail with quick-action redirects, and a Bengali summary button with an approved offline fallback per topic.
- **Quiz:** five multiple-choice questions, a "Show hint" nudge per question (recorded against the answer), a scored result screen with misconception-aware explanations and stored fallbacks, then updated mastery and a next-step recommendation.
- **Progress:** mastery bar chart for all five topics, a mastery-history line chart for the selected topic, weakest-topic highlight, repeated-mistake warnings, this-week summary, topic table with recent accuracy, and the last ten attempts.
- **Group:** two to four students answer the same quiz in turn on one device and see a scoreboard. The answer key stays on the server and is discarded after the last submission.

## Demo flow

1. Enter a name in the sidebar and press **Start / Load**; pick a topic.
2. **Learn:** ask "Explain functions step by step" and see grounded markdown with code and a hint question. Follow-up questions stay in context.
3. **Quiz:** press **Start quiz**, answer the question cards, **Submit answers**.
4. See the big score, per-question success/error feedback, updated mastery and the planner's next step.
5. **Progress:** weak topics, repeated slips, weekly card, recommendation, mastery charts and the last 10 attempts.
6. **Group:** add two to four names, take one shared quiz in turn, and compare the scoreboard.
7. Sidebar mastery bars update after the quiz. Use **My progress** to refresh.

Mastery estimates are study guidance, not grades. All demo students are fictional. Retrieval uses a small deterministic local embedding so it works with no network or API key.

## Extra features (v3)

- **Quiz result explanations:** every graded question is shown again with your picked option
  marked ✅/❌, the correct answer, and a 2–3 sentence explanation (LLM-generated with a
  stored-note fallback). The score, a percentage bar and a "See my progress" button appear above.
- **Progress charts:** a mastery bar chart for all five topics, a per-topic mastery-history line
  chart, a weakest-topic callout, the planner's next step and a summary table.
- **Tutor guardrail:** off-topic questions get a polite redirect to the five course topics;
  greetings get a friendly reply plus topic suggestions. Implemented in the tutor module.

## Mistake notebook and adaptive difficulty

Wrong answers are saved once per question with a `miss_count` in the Mistake Notebook, so repeated slips are easy to spot. The Progress tab groups them by topic, and **Practice my mistakes** starts a quiz rebuilt from those saved questions; a correct practice answer removes the entry while still updating BKT. Quiz level follows current mastery (< 0.40 easy, 0.40–0.75 medium, > 0.75 hard) and is shown as a badge, while the offline fallback bank is tagged with the same levels.

## Exam Prep (CSE-4877 / CSE-4878)

The **Exam Prep** tab is a separate section for IIUC CSE-4877 Machine Learning and Data Mining
(theory) / CSE-4878 (lab). It does not change the five Python topics or their flows.

- **Midterm — Chapters 1–3:** Introduction to Data Mining; Getting to Know Your Data;
  Normalization and Linear Regression.
- **Final — Chapters 4–7:** Data Warehouse and Regression; Classification Basics;
  Classification Advanced; Cluster Analysis.

The exam tutor teaches only these seven chapters, solves numerical problems step by step,
answers theory questions definition-first, and answers in Bengali first when the student
writes in Bengali. Exam quizzes show a plain-text difficulty line and a full worked solution
for every question after submission. Exam mastery is stored under separate namespaced keys,
so it never mixes with Python mastery.

New backend endpoints: `GET /exam/topics`, `POST /exam/tutor`, `POST /exam/quiz/start`,
`POST /exam/quiz/submit`, `GET /exam/progress/{student}`.

## Bayesian Knowledge Tracing

`update_mastery(p, correct)` applies the Bayes evidence update (with guess `P(G)=0.20` and slip `P(S)=0.10`) followed by the learning transition (`P(T)=0.15`), starting from `P(L0)=0.30`. One correct answer moves mastery from `0.30` to about `0.71`. Labels: Learning below 0.60, Good below 0.95, Mastered at or above 0.95.
