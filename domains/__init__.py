"""ERP domains (source of truth).

Each domain is a vertical slice: models -> schemas -> repository -> service ->
router (-> agent tools). The LLM never accesses repositories directly; it goes
through services via controlled tools.

- ``finance``   : accounts, transactions, summaries (Phase 1, WORKING reference slice).
- ``projects``  : projects, milestones, progress (Phase 1, STUB).
- ``tasks``     : tasks, priorities, deadlines (Phase 1, STUB).
- ``education`` : courses, assignments, grades (Phase 2, STUB).
- ``assets``    : personal assets tracking (Phase 2, STUB).
- ``inventory`` : household/components stock (Phase 2, STUB).
- ``documents`` : document metadata + embeddings (Phase 5, STUB).

Spec reference: sections 6, 7.
"""
