"""Infrastructure & external integration adapters.

- ``database`` : async engine/session, base wiring (Phase 0, WORKING).
- ``github``   : GitHub adapter (Phase 7, STUB).
- ``notion``   : Notion adapter (Phase 7, STUB).
- ``telegram`` : Telegram/OpenClaw channel adapter (Phase 4, STUB).
- ``calendar`` : Google Calendar adapter (Phase 7, STUB).

External integrations must use adapters (spec RULE 9) so they can be added or
swapped cleanly.

Spec reference: sections 21, 22, 36 (RULE 9).
"""
