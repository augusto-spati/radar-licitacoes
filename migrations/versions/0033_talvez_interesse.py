"""tabelas edital_embedding e talvez_interesse, grant de leitura para radar_api

Revision ID: 0033
Revises: 0019
Create Date: 2026-11-29 23:00:00.000000

"Talvez interesse": o vetor do objeto do edital (Titan Text Embeddings V2, 256 dimensões,
normalizado) e a lista calculada pelo `radar talvez calcular`. O vetor é `real[]`, não o
`vector` do pgvector: o Neon suporta a extensão, mas o banco dos testes (postgres:17) não a
tem, e a similaridade é calculada em Python sobre os candidatos da janela (milhares de linhas,
~1 KB cada). Trocar para pgvector depois é uma migração de tipo (`vetor::vector(256)`).

A API só lê `talvez_interesse` (SELECT). `edital_embedding` fica só com o dono (a CLI).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0033"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "edital_embedding",
        sa.Column("fonte", sa.Text(), nullable=False),
        sa.Column("id_na_fonte", sa.Text(), nullable=False),
        sa.Column("modelo", sa.Text(), nullable=False),
        sa.Column("dim", sa.SmallInteger(), nullable=False),
        sa.Column("vetor", postgresql.ARRAY(postgresql.REAL()), nullable=False),
        sa.Column("hash_texto", sa.Text(), nullable=False),
        sa.Column(
            "criado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("fonte", "id_na_fonte", "modelo", name="pk_edital_embedding"),
        sa.CheckConstraint("cardinality(vetor) = dim", name="ck_edital_embedding_dim"),
    )
    op.create_index(
        "ix_edital_embedding_hash", "edital_embedding", ["modelo", "dim", "hash_texto"]
    )
    op.create_table(
        "talvez_interesse",
        sa.Column("fonte", sa.Text(), nullable=False),
        sa.Column("id_na_fonte", sa.Text(), nullable=False),
        sa.Column("score", sa.REAL(), nullable=False),
        sa.Column("similaridade", sa.REAL(), nullable=False),
        sa.Column("parecido_fonte", sa.Text(), nullable=False),
        sa.Column("parecido_id_na_fonte", sa.Text(), nullable=False),
        sa.Column("metodo", sa.Text(), nullable=False),
        sa.Column("rotulos", sa.Integer(), nullable=False),
        sa.Column("calculado_em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("fonte", "id_na_fonte"),
        sa.CheckConstraint(
            "metodo IN ('vizinho', 'sementes', 'centroides')", name="ck_talvez_interesse_metodo"
        ),
    )
    op.create_index("ix_talvez_interesse_score", "talvez_interesse", ["score"])
    op.execute("GRANT SELECT ON talvez_interesse TO radar_api")


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "REVOKE ALL ON talvez_interesse FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_index("ix_talvez_interesse_score", table_name="talvez_interesse")
    op.drop_table("talvez_interesse")
    op.drop_index("ix_edital_embedding_hash", table_name="edital_embedding")
    op.drop_table("edital_embedding")
