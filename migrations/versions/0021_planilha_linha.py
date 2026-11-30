"""planilha_linha: a planilha orçamentária inteira de cada edital do PNCP

Revision ID: 0021
Revises: 0019
Create Date: 2026-11-29 23:00:00.000000

A 7b.2 lê todas as linhas da planilha, mas `preco_item` só guarda as dos oito serviços-padrão
(~19%). `planilha_linha` guarda todas, na ordem do documento, com o código de referência
(SINAPI, SICRO, próprio) para o casamento futuro, a guarda aritmética e o serviço-padrão
quando há. É a base da tabela de custos do edital (`GET /api/planilhas/{id}`): `radar_api`
ganha SELECT nela (o login `radar_api_lambda` é membro do grupo, 0016).

Numeração: esta frente parte da 0019; o controlador religa o down_revision no merge.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "planilha_linha",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("id_pncp", sa.Text(), nullable=False),
        sa.Column("documento", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("metodo", sa.Text(), nullable=False),
        sa.Column("ordem", sa.Integer(), nullable=False),
        sa.Column("item", sa.Text(), nullable=True),
        sa.Column("codigo_referencia", sa.Text(), nullable=True),
        sa.Column("fonte_referencia", sa.Text(), nullable=True),
        sa.Column("data_base", sa.Date(), nullable=True),
        sa.Column("secao", sa.Text(), nullable=True),
        sa.Column("descricao", sa.Text(), nullable=False),
        sa.Column("unidade", sa.Text(), nullable=False),
        sa.Column("quantidade", sa.Numeric(), nullable=False),
        sa.Column("preco_sem_bdi", sa.Numeric(), nullable=True),
        sa.Column("preco_unitario", sa.Numeric(), nullable=False),
        sa.Column("preco_total", sa.Numeric(), nullable=False),
        sa.Column("bdi", sa.Numeric(), nullable=True),
        sa.Column("conferida", sa.Boolean(), nullable=False),
        sa.Column("servico", sa.Text(), nullable=True),
        sa.Column("pagina", sa.Integer(), nullable=True),
        sa.Column(
            "gravado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("id_pncp", "ordem", name="uq_planilha_linha_ordem"),
        sa.CheckConstraint("metodo IN ('deterministico', 'ia')", name="ck_planilha_linha_metodo"),
    )
    op.create_index("ix_planilha_linha_id_pncp", "planilha_linha", ["id_pncp"])
    op.execute("GRANT SELECT ON planilha_linha TO radar_api")


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "REVOKE ALL ON planilha_linha FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_index("ix_planilha_linha_id_pncp", table_name="planilha_linha")
    op.drop_table("planilha_linha")
