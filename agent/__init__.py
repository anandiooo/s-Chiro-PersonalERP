"""Agent capability layer (contracts + reference tools).

Defines the controlled boundary between the LLM and the system:

- ``agent.llm``         : ``LLMProvider`` abstraction (swappable providers).
- ``agent.tools``       : ``Tool`` base + concrete domain tools calling services.
- ``agent.permissions`` : deterministic, LLM-independent permission system.
- ``agent.memory``      : ``MemoryStore`` abstraction (contextual, not truth).
- ``agent.planner``     : multi-step planning (Phase 3+, STUB).
- ``agent.evaluator``   : tool/agent evaluation (future, STUB).

Architectural rules (spec 36): the LLM is not the database, never runs
arbitrary SQL, never bypasses permission checks, and providers are replaceable.

Spec reference: sections 10, 11, 12, 13, 36.
"""
