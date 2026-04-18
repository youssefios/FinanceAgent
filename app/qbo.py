"""Thin QuickBooks Online client with a demo-mode fallback.

In DEMO_MODE, returns synthetic Saftainability data so you can try the
agent before wiring up real Intuit OAuth. When DEMO_MODE=false, talks
to the QBO REST API using a provided access token + realm ID.
"""
from __future__ import annotations

import os
import random
from datetime import date, datetime, timedelta
from typing import Any

import httpx


class QBOError(RuntimeError):
    pass


class QBOClient:
    def __init__(
        self,
        access_token: str | None = None,
        realm_id: str | None = None,
        environment: str = "sandbox",
        demo_mode: bool = True,
    ):
        self.demo_mode = demo_mode
        self.access_token = access_token
        self.realm_id = realm_id
        if environment == "production":
            self.base = "https://quickbooks.api.intuit.com"
        else:
            self.base = "https://sandbox-quickbooks.api.intuit.com"

    @classmethod
    def from_env(cls) -> "QBOClient":
        return cls(
            access_token=os.getenv("QBO_ACCESS_TOKEN"),
            realm_id=os.getenv("QBO_REALM_ID"),
            environment=os.getenv("QBO_ENVIRONMENT", "sandbox"),
            demo_mode=os.getenv("DEMO_MODE", "true").lower() == "true",
        )

    def _query(self, sql: str) -> dict[str, Any]:
        if self.demo_mode:
            raise QBOError("Live query called in demo mode")
        if not self.access_token or not self.realm_id:
            raise QBOError("QBO_ACCESS_TOKEN and QBO_REALM_ID required when DEMO_MODE=false")
        url = f"{self.base}/v3/company/{self.realm_id}/query"
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
        }
        with httpx.Client(timeout=30.0) as client:
            r = client.get(url, headers=headers, params={"query": sql})
            if r.status_code != 200:
                raise QBOError(f"QBO {r.status_code}: {r.text[:500]}")
            return r.json()

    def _report(self, report_name: str, params: dict[str, Any]) -> dict[str, Any]:
        if self.demo_mode:
            raise QBOError("Live report called in demo mode")
        url = f"{self.base}/v3/company/{self.realm_id}/reports/{report_name}"
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
        }
        with httpx.Client(timeout=30.0) as client:
            r = client.get(url, headers=headers, params=params)
            if r.status_code != 200:
                raise QBOError(f"QBO {r.status_code}: {r.text[:500]}")
            return r.json()

    def list_accounts(self) -> list[dict[str, Any]]:
        if self.demo_mode:
            return _DEMO_ACCOUNTS
        data = self._query("SELECT * FROM Account MAXRESULTS 100")
        return data.get("QueryResponse", {}).get("Account", [])

    def list_transactions(
        self, start_date: str, end_date: str, limit: int = 200
    ) -> list[dict[str, Any]]:
        if self.demo_mode:
            return [
                t for t in _DEMO_TXNS
                if start_date <= t["date"] <= end_date
            ][:limit]
        sql = (
            f"SELECT * FROM Purchase WHERE TxnDate >= '{start_date}' "
            f"AND TxnDate <= '{end_date}' MAXRESULTS {limit}"
        )
        data = self._query(sql)
        return data.get("QueryResponse", {}).get("Purchase", [])

    def profit_and_loss(self, start_date: str, end_date: str) -> dict[str, Any]:
        if self.demo_mode:
            return _demo_pnl(start_date, end_date)
        return self._report(
            "ProfitAndLoss",
            {"start_date": start_date, "end_date": end_date, "accounting_method": "Accrual"},
        )

    def cash_flow(self, start_date: str, end_date: str) -> dict[str, Any]:
        if self.demo_mode:
            return _demo_cash_flow(start_date, end_date)
        return self._report(
            "CashFlow",
            {"start_date": start_date, "end_date": end_date},
        )


# --- Demo data ---------------------------------------------------------------

_DEMO_ACCOUNTS = [
    {"Id": "1", "Name": "Checking", "AccountType": "Bank", "CurrentBalance": 48250.12},
    {"Id": "2", "Name": "Savings", "AccountType": "Bank", "CurrentBalance": 112000.00},
    {"Id": "3", "Name": "Sustainable Product Revenue", "AccountType": "Income", "CurrentBalance": 0},
    {"Id": "4", "Name": "Consulting Revenue", "AccountType": "Income", "CurrentBalance": 0},
    {"Id": "5", "Name": "Cost of Goods Sold", "AccountType": "Cost of Goods Sold", "CurrentBalance": 0},
    {"Id": "6", "Name": "Payroll", "AccountType": "Expense", "CurrentBalance": 0},
    {"Id": "7", "Name": "Rent", "AccountType": "Expense", "CurrentBalance": 0},
    {"Id": "8", "Name": "Marketing", "AccountType": "Expense", "CurrentBalance": 0},
    {"Id": "9", "Name": "Software & Subscriptions", "AccountType": "Expense", "CurrentBalance": 0},
    {"Id": "10", "Name": "Travel", "AccountType": "Expense", "CurrentBalance": 0},
    {"Id": "11", "Name": "Office Supplies", "AccountType": "Expense", "CurrentBalance": 0},
    {"Id": "12", "Name": "Uncategorized", "AccountType": "Expense", "CurrentBalance": 0},
]


def _generate_demo_txns() -> list[dict[str, Any]]:
    rng = random.Random(42)
    txns: list[dict[str, Any]] = []
    today = date.today()
    start = today - timedelta(days=180)
    vendors_categorized = [
        ("Whole Foods HQ", "Office Supplies", 80, 250),
        ("AWS", "Software & Subscriptions", 400, 1200),
        ("Figma", "Software & Subscriptions", 45, 45),
        ("Notion Labs", "Software & Subscriptions", 80, 80),
        ("WeWork", "Rent", 3800, 3800),
        ("Gusto Payroll", "Payroll", 28000, 34000),
        ("Meta Ads", "Marketing", 600, 2500),
        ("Google Ads", "Marketing", 400, 1800),
        ("Delta Airlines", "Travel", 280, 900),
        ("Uber", "Travel", 15, 120),
        ("EcoPackaging Co", "Cost of Goods Sold", 1200, 5000),
        ("GreenSupplier Ltd", "Cost of Goods Sold", 900, 4200),
    ]
    uncategorized_vendors = [
        "Stripe Transfer", "Square Payouts", "Wire - Acme LLC",
        "SP * Unknown Merchant", "POS 4471", "ACH Deposit",
    ]

    d = start
    i = 1
    while d <= today:
        # 1-3 categorized expenses per day
        for _ in range(rng.randint(1, 3)):
            vendor, category, lo, hi = rng.choice(vendors_categorized)
            txns.append({
                "Id": str(i),
                "date": d.isoformat(),
                "vendor": vendor,
                "amount": round(rng.uniform(lo, hi), 2),
                "category": category,
                "type": "expense",
            })
            i += 1
        # occasional uncategorized
        if rng.random() < 0.25:
            txns.append({
                "Id": str(i),
                "date": d.isoformat(),
                "vendor": rng.choice(uncategorized_vendors),
                "amount": round(rng.uniform(25, 800), 2),
                "category": "Uncategorized",
                "type": "expense",
            })
            i += 1
        # weekly revenue
        if d.weekday() == 2:
            txns.append({
                "Id": str(i),
                "date": d.isoformat(),
                "vendor": "Shopify Payout",
                "amount": round(rng.uniform(8000, 22000), 2),
                "category": "Sustainable Product Revenue",
                "type": "income",
            })
            i += 1
            txns.append({
                "Id": str(i),
                "date": d.isoformat(),
                "vendor": "Consulting Retainer",
                "amount": round(rng.uniform(3000, 8000), 2),
                "category": "Consulting Revenue",
                "type": "income",
            })
            i += 1
        d += timedelta(days=1)
    return txns


_DEMO_TXNS = _generate_demo_txns()


def _demo_pnl(start_date: str, end_date: str) -> dict[str, Any]:
    txns = [t for t in _DEMO_TXNS if start_date <= t["date"] <= end_date]
    income: dict[str, float] = {}
    expense: dict[str, float] = {}
    for t in txns:
        bucket = income if t["type"] == "income" else expense
        bucket[t["category"]] = bucket.get(t["category"], 0.0) + t["amount"]
    total_income = sum(income.values())
    total_expense = sum(expense.values())
    return {
        "period": {"start": start_date, "end": end_date},
        "income_by_category": {k: round(v, 2) for k, v in income.items()},
        "expense_by_category": {k: round(v, 2) for k, v in expense.items()},
        "total_income": round(total_income, 2),
        "total_expense": round(total_expense, 2),
        "net_income": round(total_income - total_expense, 2),
    }


def _demo_cash_flow(start_date: str, end_date: str) -> dict[str, Any]:
    txns = [t for t in _DEMO_TXNS if start_date <= t["date"] <= end_date]
    by_month: dict[str, dict[str, float]] = {}
    for t in txns:
        month = t["date"][:7]
        m = by_month.setdefault(month, {"in": 0.0, "out": 0.0})
        if t["type"] == "income":
            m["in"] += t["amount"]
        else:
            m["out"] += t["amount"]
    series = []
    for month in sorted(by_month):
        m = by_month[month]
        series.append({
            "month": month,
            "inflow": round(m["in"], 2),
            "outflow": round(m["out"], 2),
            "net": round(m["in"] - m["out"], 2),
        })
    return {"series": series}
