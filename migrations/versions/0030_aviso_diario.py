"""tabela aviso_diario (avisos dos diários oficiais pelo Querido Diário)

Revision ID: 0030
Revises: 0019
Create Date: 2026-11-29 23:00:00.000000

Avisos de contratação achados nos diários oficiais municipais pela API do Querido Diário (Open
Knowledge Brasil, dados CC-BY 4.0). Tabela própria: o aviso não é edital, então `edital` e o
`ck_edital_fonte` não mudam. A API só lê: `radar_api` (grupo do login `radar_api_lambda`)
ganha SELECT; quem grava é o coletor, com o dono do banco. O excerto gravado já sai
recortado no ato e com CPF e RG mascarados (`radar.comum.dados_pessoais`).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0030"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "aviso_diario",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("chave", sa.Text(), nullable=False),
        sa.Column("territorio_ibge", sa.Text(), nullable=False),
        sa.Column("municipio", sa.Text(), nullable=False),
        sa.Column("uf", sa.Text(), nullable=False),
        sa.Column("data_diario", sa.Date(), nullable=False),
        sa.Column("linha", sa.Text(), nullable=False),
        sa.Column("termo", sa.Text(), nullable=False),
        sa.Column("tipo", sa.Text(), nullable=False),
        sa.Column("excerto", sa.Text(), nullable=False),
        sa.Column("url_diario", sa.Text(), nullable=False),
        sa.Column("txt_url", sa.Text(), nullable=True),
        sa.Column("processo", sa.Text(), nullable=True),
        sa.Column("modalidade", sa.Text(), nullable=True),
        sa.Column("numero_modalidade", sa.Text(), nullable=True),
        sa.Column("numero_contrato", sa.Text(), nullable=True),
        sa.Column("data_sessao", sa.Date(), nullable=True),
        sa.Column("objeto", sa.Text(), nullable=True),
        sa.Column("orgao", sa.Text(), nullable=True),
        sa.Column("cnpjs", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("edital_fonte", sa.Text(), nullable=True),
        sa.Column("edital_id_na_fonte", sa.Text(), nullable=True),
        sa.Column("casamento", sa.Text(), nullable=True),
        sa.Column("raspado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("primeiro_visto_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("visto_em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chave", name="uq_aviso_diario_chave"),
        sa.CheckConstraint(
            "tipo IN ('aviso_licitacao', 'extrato_contrato', 'homologacao', 'dispensa', "
            "'ratificacao')",
            name="ck_aviso_diario_tipo",
        ),
        sa.CheckConstraint(
            "casamento IS NULL OR casamento IN ('processo', 'modalidade', 'objeto')",
            name="ck_aviso_diario_casamento",
        ),
    )
    op.create_index("ix_aviso_diario_data", "aviso_diario", ["data_diario"])
    op.create_index("ix_aviso_diario_uf", "aviso_diario", ["uf"])
    op.create_index("ix_aviso_diario_visto", "aviso_diario", ["primeiro_visto_em"])
    op.execute("GRANT SELECT ON aviso_diario TO radar_api")


def downgrade() -> None:
    op.drop_index("ix_aviso_diario_visto", table_name="aviso_diario")
    op.drop_index("ix_aviso_diario_uf", table_name="aviso_diario")
    op.drop_index("ix_aviso_diario_data", table_name="aviso_diario")
    op.drop_table("aviso_diario")
