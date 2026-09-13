"""Write-size policy above the raw permission ladder (Phase 3).

``agent.permissions.levels`` answers "may this caller perform this *kind* of
action at all?" -- a pure ladder, enforced again at the tool boundary as a
backstop (spec RULE 3). This module answers a different and narrower question:

    is THIS PARTICULAR write unusual enough to deserve a fresh confirmation,
    even though the caller was already allowed to make writes?

Spec section 35 Example 5 is the requirement: "Tambahin pengeluaran 100 juta."
must not be silently rejected, and must not be silently executed either -- the
agent asks first. The permission ladder alone cannot express that, because a
caller who pre-approves a turn (or a chat channel with ``require_approval`` off)
carries ``approved=True`` for *every* amount, one hundred rupiah or one hundred
million.

Keeping this decision in deterministic code -- never in the prompt -- is the
point: the model cannot talk its way past a threshold (spec RULES 3, 5).

Spec reference: sections 13, 35, 36.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

# Tools that move money, and so carry an "amount" worth inspecting. Anything not
# listed here is exempt: a large task estimate or a large inventory count is not
# a reason to interrupt the user.
MONEY_WRITE_TOOLS = frozenset(
    {
        "finance.create_expense",
        "finance.create_income",
        "finance.create_transfer",
    }
)

# The state flag set by the plan node when the user answered a previous "may I?"
# with "ya". A large write carrying it has already been confirmed once, so the
# policy must not ask again -- otherwise confirming would loop forever.
CONFIRMED_FLAG = "approval_decision"
CONFIRMED_VALUE = "approved"


def parse_amount(value: Any) -> Decimal | None:
    """Best-effort ``Decimal`` from a planned argument.

    The deterministic planner emits amounts as strings (``"35000"``), the HTTP
    path emits real numbers, and a malformed call emits something unusable. Only
    the last of those is not an amount.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def requires_large_write_confirmation(
    *,
    tool: str,
    arguments: Mapping[str, Any],
    threshold: Decimal | None,
) -> bool:
    """Whether ``tool`` must be confirmed again because its amount is unusually big.

    A threshold of ``None`` or <= 0 disables the policy entirely. An amount that
    is missing or unparseable is never treated as large: the tool's own Pydantic
    schema rejects genuinely bad input one step later, and treating "could not
    read the amount" as "dangerously large" would block legitimate calls.
    """
    if threshold is None or threshold <= 0:
        return False
    if tool not in MONEY_WRITE_TOOLS:
        return False
    amount = parse_amount(arguments.get("amount"))
    if amount is None:
        return False
    return amount >= threshold
