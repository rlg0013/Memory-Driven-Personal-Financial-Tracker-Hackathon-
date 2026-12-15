"""
main.py — CatMoney FastAPI Backend
Run from the project root: python -X utf8 backend/main.py
Docs: http://localhost:8080/docs
"""

from typing import Optional

from agent import (
    ai_status,
    ask_catmoney,
    create_savings_plan,
    detect_and_explain_patterns,
    generate_monthly_report,
)
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import cashflow
from config import ROOT, server_port
from memory_graph import (
    NonEmptyLedger,
    get_transaction_history,
    get_goal_reasoning,
    get_memory_graph_data,
    get_monthly_summary,
    get_overspending_analysis,
    get_stats,
    health_check,
    ingest_transactions,
    search_interpreted,
    store_goal,
    store_life_event,
    store_transaction,
)
from pydantic import BaseModel, Field
from sms_parser import CATEGORY_MAP, SMSIssue, parse_sms

app = FastAPI(
    title="CatMoney",
    description="Local transaction tracking, spending summaries and savings goals",
    version="1.0.0",
)

FRONTEND = ROOT / "frontend"
REVALIDATE = {"Cache-Control": "no-cache"}
app.mount("/dashboard/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")


@app.get("/dashboard/", include_in_schema=False)
def dashboard():
    return FileResponse(FRONTEND / "index.html", headers=REVALIDATE)


@app.get("/dashboard/app.js", include_in_schema=False)
def dashboard_script():
    return FileResponse(FRONTEND / "app.js", media_type="text/javascript", headers=REVALIDATE)


@app.get("/dashboard/style.css", include_in_schema=False)
def dashboard_style():
    return FileResponse(FRONTEND / "style.css", media_type="text/css", headers=REVALIDATE)


@app.get("/dashboard/import.js", include_in_schema=False)
def import_script():
    return FileResponse(FRONTEND / "import.js", media_type="text/javascript", headers=REVALIDATE)

# Simple in-memory session store (swap with Redis for production)
_sessions: dict[str, list] = {}


# ── Request models ────────────────────────────────────────────────────────────


class SMSItem(BaseModel):
    flow: Optional[str] = Field(default=None, max_length=32)
    id: Optional[str] = Field(default=None, pattern=r"\S", max_length=200)
    text: str = Field(max_length=4096)
    date: Optional[str] = Field(default=None, max_length=32)
    category: Optional[str] = Field(default=None, max_length=40)


class SMSBatch(BaseModel):
    messages: list[SMSItem] = Field(min_length=1, max_length=1000)


class SingleSMS(BaseModel):
    flow: Optional[str] = Field(default=None, max_length=32)
    id: Optional[str] = Field(default=None, pattern=r"\S", max_length=200)
    text: str = Field(max_length=4096)
    date: Optional[str] = None


class GoalRequest(BaseModel):
    goal_text: str
    target_amount: Optional[float] = None
    deadline: Optional[str] = None


class EventRequest(BaseModel):
    event_text: str
    event_date: Optional[str] = None


class PlanRequest(BaseModel):
    goal_text: str
    weeks: Optional[int] = 6


class GoalReasoningRequest(BaseModel):
    goal_text: Optional[str] = None
    target_amount: Optional[float] = None
    deadline: Optional[str] = None


class GoalTrackerAdviceRequest(BaseModel):
    goal_text: str
    target_amount: Optional[float] = None
    remaining_target: float
    remaining_checkpoints: int
    next_required: float
    cadence: str
    missed_checkpoints: int
    saved_so_far: Optional[float] = 0.0


class ChatRequest(BaseModel):
    question: str
    session_id: Optional[str] = "default"


class SearchRequest(BaseModel):
    query: str
    k: Optional[int] = 10
    keyword_filter: Optional[str] = None


# ── Health & stats ────────────────────────────────────────────────────────────


@app.get("/")
def root():
    return {"app": "CatMoney", "dashboard": "/dashboard/", "docs": "/docs", "health": "/health"}


@app.get("/health")
def health(response: Response):
    storage = health_check()
    response.headers["Cache-Control"] = "no-store"
    if storage == "unreadable":
        response.status_code = 503
    return {"app": "CatMoney", "storage": storage, "ai": ai_status()}


@app.get("/stats")
def stats():
    try:
        return get_stats()
    except Exception as e:
        raise HTTPException(500, str(e))


# ── SMS ingestion ─────────────────────────────────────────────────────────────


@app.get("/transactions")
def transactions(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return get_transaction_history()


@app.post("/sms/ingest")
def ingest_batch(batch: SMSBatch, preview: bool = False):
    """Check each SMS. Preview rolls back all writes, including within-batch duplicates."""
    return _import_batch(batch, preview)


@app.post("/sms/demo")
def demo(preview: bool = True):
    """Preview synthetic data or explicitly load it into an empty ledger."""
    batch = SMSBatch.model_validate_json((ROOT / "data/mock_sms.json").read_bytes())
    try:
        return _import_batch(batch, preview, require_empty=True)
    except NonEmptyLedger as error:
        raise HTTPException(409, "Demo data requires an empty ledger.") from error


def _import_batch(batch, preview, require_empty=False):
    rows = []
    parsed = []
    accepted = []
    categories = sorted(set(CATEGORY_MAP.values()) | {"other"})
    for index, sms in enumerate(batch.messages):
        row = {"id": sms.id, "index": index}
        rows.append(row)
        try:
            tx = parse_sms(sms.text, sms.date)
            if sms.category is not None:
                if sms.category not in categories:
                    raise SMSIssue("invalid_category")
                tx["category"] = sms.category
            if sms.flow and sms.flow not in cashflow.FLOWS[tx["type"]]:
                raise SMSIssue("invalid_flow")
            cashflow.annotate(tx, sms.text, sms.flow)
        except SMSIssue as issue:
            row.update(action=issue.action, reason=str(issue))
            continue
        tx["sms_id"] = sms.id
        row["transaction"] = len(parsed)
        parsed.append(tx)
        accepted.append(row)

    results = ingest_transactions(parsed, preview=preview, require_empty=require_empty)
    for row, result in zip(accepted, results, strict=True):
        action = result["action"]
        row["action"] = "eligible" if preview and action == "created" else action
    actions = [row["action"] for row in rows]
    for tx in parsed:
        tx.pop("raw")
    return {
        "parsed": len(parsed), "stored": actions.count("created"),
        "preview": preview, "eligible": actions.count("eligible") + actions.count("created"),
        "duplicates": actions.count("duplicate"), "conflicts": actions.count("conflict"),
        "legacy_matches": actions.count("legacy_match"), "rejected": actions.count("rejected"),
        "review": actions.count("review"), "actions": actions, "results": rows,
        "transactions": parsed,
        "categories": categories,
        "flows": cashflow.FLOWS,
    }


@app.post("/sms/single")
def ingest_single(sms: SingleSMS):
    """Only save an unambiguous, completed transaction."""
    try:
        parsed = parse_sms(sms.text, sms.date)
    except SMSIssue as issue:
        raise HTTPException(422, {"action": issue.action, "reason": str(issue)}) from issue
    if sms.flow and sms.flow not in cashflow.FLOWS[parsed["type"]]:
        raise HTTPException(422, "invalid_flow")
    cashflow.annotate(parsed, sms.text, sms.flow)
    parsed["sms_id"] = sms.id
    result = store_transaction(parsed)
    if result["action"] in {"conflict", "legacy_match"}:
        raise HTTPException(409, result["action"])
    parsed.pop("raw")
    return {"parsed": parsed, "memory": result}


# ── Goals & life events ───────────────────────────────────────────────────────


@app.post("/goal")
def add_goal(req: GoalRequest):
    result = store_goal(req.goal_text, req.target_amount, req.deadline)
    return {"message": "Goal stored locally", "memory": result}


@app.post("/event")
def add_event(req: EventRequest):
    result = store_life_event(req.event_text, req.event_date)
    return {"message": "Life event stored", "memory": result}


# ── Reports & analysis ────────────────────────────────────────────────────────


@app.get("/summary/{month}")
def monthly_summary(month: str):
    """
    Raw stats for a month. month format: YYYY-MM (e.g. 2026-01)
    """
    try:
        return get_monthly_summary(month)
    except (ValueError, OverflowError) as error:
        raise HTTPException(422, "Expected YYYY-MM") from error
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/report/{month}")
def monthly_report(month: str):
    """
    Monthly report using local records and optional AI.
    """
    try:
        return generate_monthly_report(month)
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/patterns")
def spending_patterns():
    """
    Summarize recent spending patterns.
    """
    try:
        return detect_and_explain_patterns()
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/memory-graph")
def memory_graph():
    """
    Structured memory graph for visualization in the frontend.
    """
    try:
        return get_memory_graph_data()
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/overspending")
def overspending_analysis():
    """
    Explain overspending using recurring merchants, categories, and timing signals.
    """
    try:
        return get_overspending_analysis()
    except Exception as e:
        raise HTTPException(500, str(e))


# ── Savings plan ──────────────────────────────────────────────────────────────


@app.post("/plan")
def savings_plan(req: PlanRequest):
    """
    Generate a personalized savings plan from actual spending memory.
    """
    try:
        plan = create_savings_plan(req.goal_text, req.weeks)
        return {"goal": req.goal_text, "weeks": req.weeks, "plan": plan}
    except Exception as e:
        raise HTTPException(500, str(e))


@app.post("/goal/reasoning")
def goal_reasoning(req: GoalReasoningRequest):
    """
    Explain which memories and categories are helping or hurting a savings goal.
    """
    try:
        return get_goal_reasoning(req.goal_text, req.target_amount, req.deadline)
    except Exception as e:
        raise HTTPException(500, str(e))


@app.post("/goal/tracker-advice")
def goal_tracker_advice(req: GoalTrackerAdviceRequest):
    """
    Ask the AI layer for recovery advice when the user misses goal checkpoints.
    """
    try:
        if req.remaining_checkpoints <= 0:
            return {
                "advice": (
                    "There are no remaining checkpoints left, so the best next step is to extend the deadline "
                    "or reduce the target before rebuilding the plan."
                )
            }

        prompt = (
            f"I am tracking a savings goal called '{req.goal_text}'. "
            f"The original target is Rs {req.target_amount or 0:,.0f}. "
            f"I have already saved Rs {req.saved_so_far or 0:,.0f}. "
            f"I missed {req.missed_checkpoints} {req.cadence} checkpoints. "
            f"I still need Rs {req.remaining_target:,.0f} across {req.remaining_checkpoints} remaining checkpoints, "
            f"and the next checkpoint now requires Rs {req.next_required:,.0f}. "
            "Using my transaction history and spending patterns from memory, give concise recovery advice with: "
            "1. the highest-impact cut to make immediately, "
            "2. one behavior to stop this week, "
            "3. one exact move to recover the goal on the next checkpoint."
        )
        advice, _history = ask_catmoney(prompt, history=[])
        return {"advice": advice}
    except Exception as e:
        raise HTTPException(500, str(e))


# ── Chat ──────────────────────────────────────────────────────────────────────


@app.post("/chat")
def chat(req: ChatRequest):
    """
    Conversational finance assistant.
    Answer using local records and optional OpenRouter assistance.
    """
    try:
        history = _sessions.get(req.session_id, [])
        answer, updated = ask_catmoney(req.question, history)
        _sessions[req.session_id] = updated
        return {
            "question": req.question,
            "answer": answer,
            "session_id": req.session_id,
        }
    except Exception as e:
        raise HTTPException(500, str(e))


# ── Local record search (useful for demo/debugging) ─────────────────────────


@app.post("/search")
def raw_search(req: SearchRequest):
    """
    List recent records with optional tag filtering.
    """
    try:
        result = search_interpreted(
            req.query, k=req.k, keyword_filter=req.keyword_filter
        )
        return {"query": req.query, "result": result}
    except Exception as e:
        raise HTTPException(500, str(e))


# ── Run ───────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn

    port = server_port()
    print(f"CatMoney dashboard: http://127.0.0.1:{port}/dashboard/", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port)
