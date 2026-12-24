"""The usage page of a project: one page of actions, totals and the account balance.
The work itself is in `llm/usage.py`."""

from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel

from app.db import SessionDep
from app.llm import usage as journal

router = APIRouter(prefix="/api", tags=["usage"])

USAGE_PAGE = 20


class UsageRow(BaseModel):
    """One user action: a whole search, one chat question, one picture."""

    created_at: datetime
    operation: str
    connection_name: str
    model: str
    calls: int
    input_tokens: int
    output_tokens: int
    # Rubles at the provider's current prices; None when it publishes none for the model.
    cost_rub: float | None = None


class UsageOut(BaseModel):
    rows: list[UsageRow]  # newest first, one page
    total_rows: int
    input_tokens: int
    output_tokens: int
    cost_rub: float | None = None
    # What is left on the provider account (Hubris), None when it cannot be told.
    balance_rub: float | None = None
    # RUB for Hubris, USD for OpenRouter's credits (owner's notes 30.11, item 129); the
    # field keeps its old name.
    balance_currency: str = "RUB"
    balance_connection: str = ""
    # Why there is no balance: "no_connection", "no_limit" (the key sees no account money
    # and has no limit of its own) or "unreachable".
    balance_problem: str = ""


@router.get("/projects/{project_id}/usage")
def usage(
    project_id: str,
    session: SessionDep,
    offset: int = 0,
    limit: int = USAGE_PAGE,
    since: datetime | None = None,
    until: datetime | None = None,
) -> UsageOut:
    """`since` and `until` (UTC) bound the period: the page asks for the user's own day."""
    found = journal.report(session, project_id, since, until)
    rows = found.actions
    costs = [r.cost_rub for r in rows]
    start = max(0, offset)
    return UsageOut(
        rows=[UsageRow(**asdict(r)) for r in rows[start : start + max(1, min(limit, 200))]],
        total_rows=len(rows),
        input_tokens=sum(r.input_tokens for r in rows),
        output_tokens=sum(r.output_tokens for r in rows),
        cost_rub=sum(c for c in costs if c is not None)
        if any(c is not None for c in costs)
        else None,
        balance_rub=found.balance.amount,
        balance_currency=found.balance.currency,
        balance_connection=found.balance.connection,
        balance_problem=found.balance.problem,
    )
