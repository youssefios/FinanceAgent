"""Finance tools exposed to the Claude agent.

Each tool is a thin wrapper around QBOClient that returns structured
JSON the model can reason about: accounts, transactions, P&L, cash flow,
plus rule-based categorization and a simple linear-regression forecast.
"""
from __future__ import annotations

import json
import statistics
from datetime import date, timedelta
from typing import Any

from .qbo import QBOClient


_CATEGORY_RULES: list[tuple[str, str]] = [
    ("aws", "Software & Subscriptions"),
    ("figma", "Software & Subscriptions"),
    ("notion", "Software & Subscriptions"),
    ("github", "Software & Subscriptions"),
    ("openai", "Software & Subscriptions"),
    ("anthropic", "Software & Subscriptions"),
    ("slack", "Software & Subscriptions"),
    ("wework", "Rent"),
    ("regus", "Rent"),
    ("gusto", "Payroll"),
    ("rippling", "Payroll"),
    ("adp", "Payroll"),
    ("meta ads", "Marketing"),
    ("facebook ads", "Marketing"),
    ("google ads", "Marketing"),
    ("linkedin ads", "Marketing"),
    ("delta", "Travel"),
    ("united", "Travel"),
    ("airbnb", "Travel"),
    ("uber", "Travel"),
    ("lyft", "Travel"),
    ("shopify payout", "Sustainable Product Revenue"),
    ("stripe payout", "Sustainable Product Revenue"),
    ("consulting", "Consulting Revenue"),
    ("ecopackaging", "Cost of Goods Sold"),
    ("greensupplier", "Cost of Goods Sold"),
]


def _suggest_category(vendor: str) -> str | None:
    v = vendor.lower()
    for needle, category in _CATEGORY_RULES:
        if needle in v:
            return category
    return None


def build_tool_handlers(qbo: QBOClient) -> dict[str, Any]:
    """Return a dict of tool-name -> callable for the agent loop."""

    def list_accounts() -> str:
        accounts = qbo.list_accounts()
        summary = [
            {
                "id": a.get("Id"),
                "name": a.get("Name"),
                "type": a.get("AccountType"),
                "balance": a.get("CurrentBalance"),
            }
            for a in accounts
        ]
        return json.dumps(summary)

    def list_transactions(start_date: str, end_date: str, limit: int = 100) -> str:
        txns = qbo.list_transactions(start_date, end_date, limit=limit)
        return json.dumps(txns)

    def get_uncategorized_transactions(
        start_date: str, end_date: str, limit: int = 50
    ) -> str:
        txns = qbo.list_transactions(start_date, end_date, limit=500)
        uncat = [t for t in txns if t.get("category") == "Uncategorized"][:limit]
        return json.dumps(uncat)

    def suggest_categorization(start_date: str, end_date: str) -> str:
        txns = qbo.list_transactions(start_date, end_date, limit=500)
        suggestions = []
        for t in txns:
            if t.get("category") != "Uncategorized":
                continue
            guess = _suggest_category(t.get("vendor", ""))
            suggestions.append({
                "transaction_id": t.get("Id"),
                "date": t.get("date"),
                "vendor": t.get("vendor"),
                "amount": t.get("amount"),
                "suggested_category": guess,
                "confident": guess is not None,
            })
        return json.dumps({
            "count": len(suggestions),
            "confident_count": sum(1 for s in suggestions if s["confident"]),
            "suggestions": suggestions,
        })

    def profit_and_loss(start_date: str, end_date: str) -> str:
        return json.dumps(qbo.profit_and_loss(start_date, end_date))

    def cash_flow(start_date: str, end_date: str) -> str:
        return json.dumps(qbo.cash_flow(start_date, end_date))

    def forecast_cash(months_ahead: int = 3) -> str:
        """Linear regression over trailing monthly net cash flow."""
        today = date.today()
        start = (today - timedelta(days=365)).isoformat()
        end = today.isoformat()
        cf = qbo.cash_flow(start, end)
        series = cf.get("series", [])
        if len(series) < 3:
            return json.dumps({"error": "Not enough history to forecast"})

        xs = list(range(len(series)))
        nets = [s["net"] for s in series]
        n = len(xs)
        mean_x = sum(xs) / n
        mean_y = sum(nets) / n
        num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, nets))
        den = sum((x - mean_x) ** 2 for x in xs) or 1
        slope = num / den
        intercept = mean_y - slope * mean_x
        stdev = statistics.pstdev(nets) if n > 1 else 0

        projections = []
        current_cash = sum(
            a.get("CurrentBalance", 0) or 0
            for a in qbo.list_accounts()
            if a.get("AccountType") == "Bank"
        )
        running = current_cash
        for i in range(1, months_ahead + 1):
            proj_net = intercept + slope * (n - 1 + i)
            running += proj_net
            projections.append({
                "month_offset": i,
                "projected_net": round(proj_net, 2),
                "projected_cash_balance": round(running, 2),
            })

        runway_months: float | None = None
        if slope < 0 and projections[-1]["projected_net"] < 0:
            avg_burn = -statistics.mean(
                [p["projected_net"] for p in projections if p["projected_net"] < 0]
            )
            if avg_burn > 0:
                runway_months = round(current_cash / avg_burn, 1)

        return json.dumps({
            "starting_cash": round(current_cash, 2),
            "historical_monthly_net_avg": round(mean_y, 2),
            "historical_monthly_net_stdev": round(stdev, 2),
            "trend_slope_per_month": round(slope, 2),
            "projections": projections,
            "estimated_runway_months": runway_months,
        })

    def detect_anomalies(start_date: str, end_date: str) -> str:
        """Flag categories whose spend is >2 stdev above trailing mean."""
        txns = qbo.list_transactions(start_date, end_date, limit=2000)
        by_month_cat: dict[str, dict[str, float]] = {}
        for t in txns:
            if t.get("type") != "expense":
                continue
            month = t["date"][:7]
            cat = t.get("category", "Uncategorized")
            by_month_cat.setdefault(month, {}).setdefault(cat, 0.0)
            by_month_cat[month][cat] += t["amount"]
        months = sorted(by_month_cat)
        if len(months) < 3:
            return json.dumps({"anomalies": [], "note": "need at least 3 months of data"})
        latest = months[-1]
        prior = months[:-1]
        anomalies = []
        for cat in by_month_cat[latest]:
            prior_values = [by_month_cat[m].get(cat, 0) for m in prior]
            if len(prior_values) < 2:
                continue
            mean = statistics.mean(prior_values)
            sd = statistics.pstdev(prior_values)
            latest_val = by_month_cat[latest][cat]
            if sd > 0 and (latest_val - mean) / sd > 2:
                anomalies.append({
                    "category": cat,
                    "latest_month": latest,
                    "latest_amount": round(latest_val, 2),
                    "trailing_mean": round(mean, 2),
                    "trailing_stdev": round(sd, 2),
                    "z_score": round((latest_val - mean) / sd, 2),
                })
        return json.dumps({"anomalies": anomalies, "latest_month": latest})

    return {
        "list_accounts": list_accounts,
        "list_transactions": list_transactions,
        "get_uncategorized_transactions": get_uncategorized_transactions,
        "suggest_categorization": suggest_categorization,
        "profit_and_loss": profit_and_loss,
        "cash_flow": cash_flow,
        "forecast_cash": forecast_cash,
        "detect_anomalies": detect_anomalies,
    }


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "list_accounts",
        "description": "List all chart-of-accounts entries with current balances.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "list_transactions",
        "description": (
            "List transactions in a date range. Dates in YYYY-MM-DD. "
            "Use for raw transaction inspection."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start_date": {"type": "string", "description": "YYYY-MM-DD"},
                "end_date": {"type": "string", "description": "YYYY-MM-DD"},
                "limit": {"type": "integer", "description": "Max rows (default 100)"},
            },
            "required": ["start_date", "end_date"],
        },
    },
    {
        "name": "get_uncategorized_transactions",
        "description": "Return transactions currently tagged 'Uncategorized' in the date range.",
        "input_schema": {
            "type": "object",
            "properties": {
                "start_date": {"type": "string"},
                "end_date": {"type": "string"},
                "limit": {"type": "integer"},
            },
            "required": ["start_date", "end_date"],
        },
    },
    {
        "name": "suggest_categorization",
        "description": (
            "For each uncategorized transaction in the range, suggest a category "
            "using vendor-name rules. Returns confident/not-confident flags."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start_date": {"type": "string"},
                "end_date": {"type": "string"},
            },
            "required": ["start_date", "end_date"],
        },
    },
    {
        "name": "profit_and_loss",
        "description": "Profit & loss report (income vs expense by category) for a date range.",
        "input_schema": {
            "type": "object",
            "properties": {
                "start_date": {"type": "string"},
                "end_date": {"type": "string"},
            },
            "required": ["start_date", "end_date"],
        },
    },
    {
        "name": "cash_flow",
        "description": "Monthly cash flow series (inflow, outflow, net) for a date range.",
        "input_schema": {
            "type": "object",
            "properties": {
                "start_date": {"type": "string"},
                "end_date": {"type": "string"},
            },
            "required": ["start_date", "end_date"],
        },
    },
    {
        "name": "forecast_cash",
        "description": (
            "Project future monthly net cash and running bank balance using linear "
            "regression over the trailing 12 months. Also returns an estimated runway."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "months_ahead": {
                    "type": "integer",
                    "description": "How many months to project (default 3).",
                },
            },
            "required": [],
        },
    },
    {
        "name": "detect_anomalies",
        "description": (
            "Flag expense categories in the most recent month that are more than "
            "2 standard deviations above their trailing monthly mean."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start_date": {"type": "string"},
                "end_date": {"type": "string"},
            },
            "required": ["start_date", "end_date"],
        },
    },
]
