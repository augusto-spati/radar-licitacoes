"""tabelas pca_item e pca_busca ("Vai sair": Plano de Contratações Anual do PNCP)

Revision ID: 0025
Revises: 0024
Create Date: 2026-11-29 23:00:00.000000

Itens relevantes do PCA de cada órgão (chave natural do PNCP: CNPJ, ano, sequencial, item) e a
marca de quando o PCA do órgão foi lido. A API (`radar_api`) só lê as duas.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pca_item",
        sa.Column("orgao_cnpj", sa.Text(), nullable=False),
        sa.Column("ano", sa.Integer(), nullable=False),
        sa.Column("sequencial", sa.Integer(), nullable=False),
        sa.Column("numero_item", sa.Integer(), nullable=False),
        sa.Column("orgao_nome", sa.Text(), nullable=False),
        sa.Column("codigo_unidade", sa.Text(), nullable=True),
        sa.Column("unidade_nome", sa.Text(), nullable=True),
        sa.Column("uf", sa.Text(), nullable=True),
        sa.Column("municipio", sa.Text(), nullable=True),
        sa.Column("descricao", sa.Text(), nullable=True),
        sa.Column("categoria", sa.Text(), nullable=True),
        sa.Column("classificacao", sa.Text(), nullable=True),
        sa.Column("valor_estimado", sa.Numeric(), nullable=True),
        sa.Column("data_desejada", sa.Date(), nullable=True),
        sa.Column("data_inclusao", sa.DateTime(), nullable=True),
        sa.Column("data_atualizacao", sa.DateTime(), nullable=True),
        sa.Column("linhas", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("motivo", sa.Text(), nullable=False),
        sa.Column("casamento", sa.Text(), nullable=True),
        sa.Column("publicado_fonte", sa.Text(), nullable=True),
        sa.Column("publicado_id_na_fonte", sa.Text(), nullable=True),
        sa.Column("publicado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("visto_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "primeiro_visto_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("orgao_cnpj", "ano", "sequencial", "numero_item"),
        sa.CheckConstraint(
            "motivo IN ('termo', 'classificacao', 'orgao_agua')", name="ck_pca_item_motivo"
        ),
        sa.CheckConstraint(
            "casamento IS NULL OR casamento IN ('publicado', 'possivel')",
            name="ck_pca_item_casamento",
        ),
    )
    op.create_index("ix_pca_item_data_desejada", "pca_item", ["data_desejada"])
    op.create_table(
        "pca_busca",
        sa.Column("orgao_cnpj", sa.Text(), nullable=False),
        sa.Column("ano", sa.Integer(), nullable=False),
        sa.Column("buscado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sequenciais", sa.Integer(), nullable=False),
        sa.Column("itens_lidos", sa.Integer(), nullable=False),
        sa.Column("itens_relevantes", sa.Integer(), nullable=False),
        sa.Column("vazias_seguidas", sa.Integer(), server_default="0", nullable=False),
        sa.PrimaryKeyConstraint("orgao_cnpj", "ano"),
    )
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "GRANT SELECT ON pca_item, pca_busca TO radar_api; "
        "END IF; END $$"
    )


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "REVOKE ALL ON pca_item, pca_busca FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_table("pca_busca")
    op.drop_index("ix_pca_item_data_desejada", table_name="pca_item")
    op.drop_table("pca_item")
