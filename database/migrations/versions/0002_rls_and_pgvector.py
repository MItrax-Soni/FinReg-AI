"""Row-level security for tenant tables; pgvector mirror of chunk embeddings.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-14

RLS model
---------
Every tenant table has ``organization_id``. The API sets ``app.current_org_id`` for the
authenticated request's DB session (app/core/database.py:set_org_context); the setting is cleared
when the connection returns to the pool. The policy:

    organization_id = current_setting('app.current_org_id')::int
    OR current_setting('app.current_org_id', true) IS NULL / ''   -- system context

The second branch lets background jobs (scheduler, ingestion, seed) that legitimately operate
across organisations run without a tenant context. Defence in depth: application queries are
*also* scoped by organization_id (app/repositories/scoped.py), so RLS is a second barrier.
Tables are FORCE'd so the policy applies to the table owner as well. For stricter isolation,
run the API with a dedicated role and remove the system-context branch for that role.
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TENANT_TABLES = [
    "users", "organization_policies", "policy_documents", "policy_sections", "internal_controls",
    "organization_obligations", "compliance_assessments", "obligation_control_mappings", "compliance_findings",
    "risk_assessments", "remediation_tasks", "audit_records", "audit_checklist_items", "audit_findings",
    "evidence_documents", "notifications", "conversations", "ai_interactions", "reports", "simulations",
]
POLICY = "tenant_isolation"
EMBED_DIM = 384  # BAAI/bge-small-en-v1.5


def upgrade() -> None:
    for t in TENANT_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""CREATE POLICY {POLICY} ON {t}
                USING (
                    COALESCE(current_setting('app.current_org_id', true), '') = ''
                    OR organization_id = current_setting('app.current_org_id', true)::int
                )
                WITH CHECK (
                    COALESCE(current_setting('app.current_org_id', true), '') = ''
                    OR organization_id = current_setting('app.current_org_id', true)::int
                )"""
        )
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        f"""CREATE TABLE IF NOT EXISTS chunk_vectors (
                chunk_id INTEGER PRIMARY KEY REFERENCES document_chunks(id) ON DELETE CASCADE,
                embedding vector({EMBED_DIM}) NOT NULL
            )"""
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_chunk_vectors_hnsw ON chunk_vectors USING hnsw (embedding vector_cosine_ops)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS chunk_vectors")
    for t in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {POLICY} ON {t}")
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY")
