"""Memory system abstraction (contracts, STUB implementation).

Memory is contextual knowledge (preferences, decisions, goals, context,
conversation summaries) -- NOT the source of truth for structured ERP facts.
Retrieval is selective. Backed by PostgreSQL + pgvector from Phase 5.

Spec reference: sections 11, 36 (RULE 1).
"""
