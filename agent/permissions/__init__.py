"""Permission system (WORKING, LLM-independent).

Levels: READ, DRAFT, EXECUTE, AUTONOMOUS. The checker is deterministic code and
exists independently from the LLM. High-risk actions require explicit approval.
Never rely on the LLM to decide whether an action is safe.

Spec reference: sections 13, 36 (RULE 3).
"""
