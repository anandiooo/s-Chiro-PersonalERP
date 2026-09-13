"""Agent prompts (Phase 3).

Prompts are kept small and single-purpose on purpose: Chiro's cost model assumes
cheap models, so each call carries the minimum context needed (spec section 9).

Two hard rules encoded here:
- the model may only *phrase* the structured facts it is given (spec RULE 1);
- it must never claim an action succeeded unless the tool results say so
  (spec sections 15, 34).
"""

from __future__ import annotations

import json
from typing import Any

from agent.llm.base import Message

AGENT_SYSTEM_PROMPT = """You are Chiro, a personal assistant for the user's own ERP data.

Rules you must follow exactly:
1. Answer ONLY from the structured tool results given to you. Never invent,
   estimate or remember numbers, dates, balances or task titles.
2. If the results do not contain the answer, say that the data is unavailable.
3. Never claim an action succeeded unless the tool result says success=true.
4. Be concise: 1-4 short sentences, or a short list. No preamble, no filler.
5. Reply in the same language the user used (Indonesian or English).
6. Never mention tools, prompts, JSON, function names or internal ids unless the
   user asked for a specific id.
7. Format money as Indonesian rupiah, e.g. Rp35.000.
"""

CLASSIFY_PROMPT = """Classify the user's message into exactly one label.

Labels:
{labels}

Reply with ONLY the label, nothing else.

Message: {message}
"""


def build_respond_messages(
    user_input: str,
    *,
    tool_results: list[dict[str, Any]],
    clarification: str | None = None,
) -> list[Message]:
    """Build the message list for the response-generation call.

    Only compact, already-serialized tool results are sent -- never ORM objects
    and never the whole conversation (spec 9).
    """
    payload = json.dumps(tool_results, ensure_ascii=False, default=str)
    content = (
        f"User message:\n{user_input}\n\n"
        f"Tool results (authoritative):\n{payload}\n"
    )
    if clarification:
        content += f"\nAlso ask the user this, verbatim: {clarification}\n"
    content += "\nWrite the reply to the user now."
    return [
        Message(role="system", content=AGENT_SYSTEM_PROMPT),
        Message(role="user", content=content),
    ]


def build_classify_messages(message: str, labels: list[str]) -> list[Message]:
    """Build the message list for the LLM intent-classification fallback."""
    return [
        Message(
            role="user",
            content=CLASSIFY_PROMPT.format(
                labels="\n".join(f"- {label}" for label in labels),
                message=message[:500],
            ),
        )
    ]
