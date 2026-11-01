import calendar
from datetime import date, datetime, timezone

# --- Section: Date Math ---
# Pure date helpers shared by the other modules: parsing, month arithmetic,
# and the rolling due-date rule that decides whether a subscription is paid up.

DATE_FORMAT = "%Y-%m-%d"


def utc_timestamp() -> str:
    """Current UTC time in the format stored in created_at columns."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def parse_date(value: str, field: str) -> date:
    try:
        return datetime.strptime(value, DATE_FORMAT).date()
    except (ValueError, TypeError):
        raise ValueError(f"Invalid {field}, expected YYYY-MM-DD: {value!r}")


def add_one_month(d: date) -> date:
    month, year = d.month + 1, d.year
    if month > 12:
        month, year = 1, year + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def next_due_date(sub: dict) -> date:
    """The date by which a fresh payment is required to stay paid up.

    A payment covers exactly one month forward from whenever it was made
    (rolling from the payment date, not a fixed calendar-month or a fixed
    contract-date grid) — so paying a few days before the due date counts
    as paying for the upcoming period, not "late for" the closing one.
    Before any payment is ever recorded, the subscription is due from its
    own start_date.
    """
    if not sub.get("last_paid_date"):
        return parse_date(sub["start_date"], "start_date")
    return add_one_month(parse_date(sub["last_paid_date"], "last_paid_date"))


def is_paid_up(sub: dict, today: date) -> bool:
    """Whether `sub` is paid up as of `today` (see next_due_date).

    Used by both list/show and check_payments, so the two always agree:
    a subscription reported as paid here will never also get a
    payment_due reminder, and vice versa.
    """
    return today < next_due_date(sub)
