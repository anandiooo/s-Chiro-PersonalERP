"""LLM provider abstraction (contracts, WORKING interface).

Chiro depends on the ``LLMProvider`` interface, never a concrete vendor, so
free-tier, paid, or local models can be swapped via configuration without
rewriting the agent. Concrete providers arrive in Phase 3.

Spec reference: sections 10, 36 (RULE 10).
"""
