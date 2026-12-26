"""The usage page of a project: journal calls grouped into user actions, their cost at the
provider's prices and what is left on the account. Used by `api/usage.py`; the journal
itself is written by `llm/calls.record_usage`."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm import registry
from app.llm.provision import HUBRIS_NAME
from app.models import Connection, UsageEvent

# Steps of a search for characters or locations; the whole search is one action.
IMAGE_OPERATION = "image"  # written by `images/generate`
ANALYSIS_STEPS = ("find_", "merge_", "summarize_", "check_", "looks_", "adopt_")


@dataclass
class Action:
    """One user action: a whole search, one chat question, one picture."""

    created_at: datetime
    operation: str
    connection_name: str
    model: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_rub: float | None  # None when the provider publishes no price for the model


@dataclass
class Balance:
    """What is left on the provider account, or why it cannot be told."""

    amount: float | None = None
    currency: str = "RUB"  # RUB for Hubris, USD for OpenRouter's credits
    connection: str = ""
    # "no_connection", "no_limit" (the key sees no account money and has no limit of its
    # own) or "unreachable"; empty when the amount is known.
    problem: str = "no_connection"


@dataclass
class Report:
    actions: list[Action]  # newest first
    balance: Balance


def report(
    session: Session, project_id: str, since: datetime | None, until: datetime | None
) -> Report:
    """The project's actions in the period (UTC bounds) and the account balance."""
    query = select(UsageEvent).where(UsageEvent.project_id == project_id)
    if since is not None:
        query = query.where(UsageEvent.created_at >= _utc_naive(since))
    if until is not None:
        query = query.where(UsageEvent.created_at < _utc_naive(until))
    events = session.scalars(query.order_by(UsageEvent.created_at)).all()
    names = {e.connection_name for e in events}
    connections = {
        c.name: c for c in session.scalars(select(Connection).where(Connection.name.in_(names)))
    }
    prices = {name: registry.model_prices(c) for name, c in connections.items()}

    def cost(event: UsageEvent) -> float | None:
        price = prices.get(event.connection_name, {}).get(event.model)
        if price is None:
            return None
        return (event.input_tokens * price[0] + event.output_tokens * price[1]) / 1_000_000

    # Calls of one action share its id; older calls, made before ids, stand alone.
    grouped: dict[str, list[UsageEvent]] = {}
    for event in events:
        grouped.setdefault(event.action_id or event.id, []).append(event)
    found = [_action(calls, cost) for calls in grouped.values()]
    found.sort(key=lambda a: a.created_at, reverse=True)
    return Report(found, _balance(session, names))


PICTURES_COUNTED = 10


@dataclass
class PictureEstimate:
    """What one picture of a model usually takes, by the last ones drawn with it (LOR-39)."""

    pictures: int  # how many it was counted from; 0: nothing is known yet
    input_tokens: int
    output_tokens: int


def picture_estimate(session: Session, project_id: str, model_name: str) -> PictureEstimate:
    rows = session.execute(
        select(UsageEvent.input_tokens, UsageEvent.output_tokens)
        .where(
            UsageEvent.project_id == project_id,
            UsageEvent.operation == IMAGE_OPERATION,
            UsageEvent.model == model_name,
            # Some providers do not tell the tokens of a picture: such lines say nothing.
            UsageEvent.input_tokens + UsageEvent.output_tokens > 0,
        )
        .order_by(UsageEvent.created_at.desc())
        .limit(PICTURES_COUNTED)
    ).all()
    if not rows:
        return PictureEstimate(0, 0, 0)
    return PictureEstimate(
        len(rows),
        round(sum(r[0] for r in rows) / len(rows)),
        round(sum(r[1] for r in rows) / len(rows)),
    )


def _balance(session: Session, used: set[str]) -> Balance:
    """The first Hubris connection that tells its balance; `used`: those of the period."""
    result = Balance()
    for candidate in _balance_connections(session, used):
        found, unit = registry.balance(candidate)
        if isinstance(found, float | int):
            return Balance(float(found), unit, candidate.name, "")
        result.problem = found or registry.BALANCE_UNREACHABLE
    return result


def _utc_naive(moment: datetime) -> datetime:
    """Usage times are stored as naive UTC."""
    if moment.tzinfo is None:
        return moment
    return moment.astimezone(UTC).replace(tzinfo=None)


def _balance_connections(session: Session, used: set[str]) -> list[Connection]:
    """The Hubris connection first, then any other Hubris one (by its address), including
    those this project's calls went through."""
    rows = session.scalars(select(Connection)).all()
    hubris = [c for c in rows if c.name == HUBRIS_NAME or "hubris" in (c.base_url or "").casefold()]
    return sorted(hubris, key=lambda c: (c.name != HUBRIS_NAME, c.name not in used))


def _action(calls: list[UsageEvent], cost) -> Action:
    operations = [c.operation for c in calls]
    operation = operations[0]
    # A search is many kinds of calls; it is named after what the user started.
    for step in ANALYSIS_STEPS:
        found = next((o for o in operations if o.startswith(step)), None)
        if found:
            operation = "find_" + found.removeprefix(step)
            break
    costs = [cost(c) for c in calls]
    return Action(
        created_at=calls[0].created_at,
        operation=operation,
        connection_name=calls[0].connection_name,
        model=", ".join(dict.fromkeys(c.model for c in calls)),
        calls=len(calls),
        input_tokens=sum(c.input_tokens for c in calls),
        output_tokens=sum(c.output_tokens for c in calls),
        cost_rub=None if all(c is None for c in costs) else sum(c or 0 for c in costs),
    )
