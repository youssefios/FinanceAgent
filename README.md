# Saftainability Finance Agent

A Claude-powered finance agent for Saftainability. Connects to QuickBooks
Online and answers questions about transactions, P&L, cash flow, and
forecasts through a web UI.

## Stack

- **Python + FastAPI** backend
- **Claude Opus 4.7** via the Anthropic SDK (tool use, streaming)
- **QuickBooks Online REST API** for live data (demo mode for first run)
- Single-page HTML/JS frontend (no build step)

## What it does

- **Categorize transactions** — rule-based vendor matching, flags low-confidence picks for review
- **Reporting** — P&L and cash-flow reports over any date range
- **Forecasting** — linear-regression projection of monthly net cash and bank-balance runway
- **Anomaly detection** — flags expense categories >2σ above their trailing monthly mean
- **Chat interface** — ask questions in natural language; the agent picks the right tool and shows its work

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# edit .env and set ANTHROPIC_API_KEY
```

Leave `DEMO_MODE=true` for the first run — the app ships with a
synthetic six-month dataset so you can try it before wiring up
QuickBooks.

### Run

```bash
uvicorn app.main:app --reload
```

Then open <http://localhost:8000>.

## Connecting to real QuickBooks

1. Create an app at <https://developer.intuit.com>.
2. Complete the OAuth 2.0 flow to obtain an **access token** and **realm
   ID** for your company file. (Tokens expire after 1 hour — refresh via
   the refresh token flow.)
3. Set in `.env`:
   ```
   DEMO_MODE=false
   QBO_ACCESS_TOKEN=...
   QBO_REALM_ID=...
   QBO_ENVIRONMENT=production   # or sandbox
   ```
4. Restart the server.

For production you'll want to add a proper OAuth redirect handler and
persist the refresh token — this MVP expects a pre-issued access token.

## Layout

```
app/
  main.py      FastAPI app, routes, static mount
  agent.py     Claude streaming loop with tool-use
  tools.py     Tool handlers + JSON schemas
  qbo.py       QuickBooks client + demo data
  static/
    index.html Chat + dashboard UI
```

## Example prompts

- "What's our P&L for the last 30 days?"
- "Show me uncategorized transactions for October and suggest categories."
- "Forecast our cash balance over the next 6 months."
- "Which categories saw unusual spend last month?"

## Notes

- The agent refuses to invent numbers — every monetary answer comes from a tool call.
- Rule-based categorization is deliberately conservative. Expand `_CATEGORY_RULES` in `app/tools.py` as your vendor set grows.
- Forecasts use a plain linear fit on monthly net cash flow. Swap for Prophet or a learned model once you have >1 year of clean history.
