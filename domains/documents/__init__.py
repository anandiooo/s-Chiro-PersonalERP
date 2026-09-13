"""Documents domain (Phase 5, STUB).

Planned fields: document metadata, file reference, type, tags, source,
extracted_text, embeddings (pgvector), timestamps.

Do NOT store large binary files in PostgreSQL; store references/metadata and
keep files in object storage or the filesystem.

Spec reference: section 7.7.
"""
