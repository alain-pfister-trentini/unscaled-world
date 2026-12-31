"""Central cost controller. Fails closed: nothing may be spent without an owner approval on file."""
from . import store
from .config import CFG


class BudgetError(Exception):
    pass


def ledger():
    return store.load("ledger", {"entries": [], "runtime_minutes": {}})


def spent():
    return round(sum(e["amount"] for e in ledger()["entries"]), 2)


def authorize(amount, purpose):
    """Call BEFORE any paid action. Approvals live in state/approvals.json and are written by the owner only:
    [{"purpose": "...", "max_amount": 5.0}]"""
    limit = CFG["budget"]["total_limit"]
    if not amount > 0:
        raise BudgetError("amount must be positive")
    approved = sum(a["max_amount"] for a in store.load("approvals", []) if a["purpose"] == purpose)
    used = sum(e["amount"] for e in ledger()["entries"] if e["purpose"] == purpose)
    if used + amount > approved:
        raise BudgetError(f"no owner approval for {amount:.2f} on {purpose!r}")
    if spent() + amount > limit:
        raise BudgetError(f"{amount:.2f} would exceed the total budget of {limit:.2f}")


def record(amount, purpose):
    authorize(amount, purpose)
    led = ledger()
    led["entries"].append({"at": store.iso(store.now()), "amount": round(amount, 2), "purpose": purpose})
    store.save("ledger", led)
    if spent() >= CFG["budget"]["warn_at"] * CFG["budget"]["total_limit"]:
        store.log("budget_warning", spent=spent())


def runtime_ok():
    """Safety stop against runaway CI use, whatever GitHub currently grants for free."""
    return ledger()["runtime_minutes"].get(store.now().strftime("%Y-%m"), 0) < CFG["budget"]["max_ci_minutes_month"]


def runtime_share():
    return ledger()["runtime_minutes"].get(store.now().strftime("%Y-%m"), 0) / CFG["budget"]["max_ci_minutes_month"]


def add_runtime(minutes):
    led = ledger()
    k = store.now().strftime("%Y-%m")
    led["runtime_minutes"][k] = round(led["runtime_minutes"].get(k, 0) + minutes, 1)
    store.save("ledger", led)
