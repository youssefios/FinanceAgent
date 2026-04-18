"""FastAPI entry point: static UI + chat streaming + dashboard JSON."""
from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .agent import run_agent_stream
from .qbo import QBOClient

load_dotenv()

COMPANY = os.getenv("COMPANY_NAME", "Saftainability")

app = FastAPI(title=f"{COMPANY} Finance Agent")

STATIC_DIR = Path(__file__).parent / "static"


class ChatRequest(BaseModel):
    message: str
    history: list[dict[str, Any]] = []


@app.post("/api/chat")
def chat(req: ChatRequest) -> StreamingResponse:
    return StreamingResponse(
        run_agent_stream(req.message, req.history, COMPANY),
        media_type="application/x-ndjson",
    )


@app.get("/api/dashboard")
def dashboard() -> dict[str, Any]:
    qbo = QBOClient.from_env()
    today = date.today()
    start = (today - timedelta(days=180)).isoformat()
    end = today.isoformat()
    accounts = qbo.list_accounts()
    pnl = qbo.profit_and_loss(start, end)
    cash = qbo.cash_flow(start, end)
    bank_accounts = [a for a in accounts if a.get("AccountType") == "Bank"]
    return {
        "company": COMPANY,
        "demo_mode": qbo.demo_mode,
        "cash_on_hand": round(
            sum(a.get("CurrentBalance", 0) or 0 for a in bank_accounts), 2
        ),
        "bank_accounts": [
            {"name": a.get("Name"), "balance": a.get("CurrentBalance")}
            for a in bank_accounts
        ],
        "pnl": pnl,
        "cash_flow": cash,
    }


app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
