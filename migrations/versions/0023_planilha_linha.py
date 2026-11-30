"""planilha_linha e planilha_resumo: a planilha orçamentária inteira de cada edital do PNCP

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-29 23:00:00.000000

A 7b.2 lê todas as linhas da planilha, mas `preco_item` só guarda as dos oito serviços-padrão
(~19%). `planilha_linha` guarda todas, na ordem do documento, com o código de referência
(SINAPI, SICRO, próprio) para o casamento futuro, a conta ao centavo, o tipo da linha (item,
agrupadora, BDI, total: só o item entra nas somas) e o serviço-padrão quando há.
`planilha_resumo` guarda, por edital, o total e o BDI que o rodapé declara e a última
tentativa do `radar planilhas regravar`. É a base da tabela de custos do edital
(`GET /api/planilhas/{id}`): `radar_api` ganha SELECT nas duas (o login `radar_api_lambda` é
membro do grupo, 0016).

Numeração: a frente partiu da 0019 (como 0021); religada no merge depois da saúde da IA (0022).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABELAS = ("planilha_linha", "planilha_resumo")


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
        sa.Column("tipo", sa.Text(), nullable=False),
        sa.Column("e_agrupadora", sa.Boolean(), nullable=False),
        sa.Column("servico", sa.Text(), nullable=True),
        sa.Column("pagina", sa.Integer(), nullable=True),
        sa.Column(
            "gravado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        # Também é o índice por edital (id_pncp é a primeira coluna).
        sa.UniqueConstraint("id_pncp", "ordem", name="uq_planilha_linha_ordem"),
        sa.CheckConstraint("metodo IN ('deterministico', 'ia')", name="ck_planilha_linha_metodo"),
        sa.CheckConstraint(
            "tipo IN ('item', 'agrupadora', 'bdi', 'total')", name="ck_planilha_linha_tipo"
        ),
    )
    op.create_table(
        "planilha_resumo",
        sa.Column("id_pncp", sa.Text(), primary_key=True),
        sa.Column("total_declarado", sa.Numeric(), nullable=True),
        sa.Column("bdi_rodape", sa.Numeric(), nullable=True),
        sa.Column("regravar_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("regravar_desfecho", sa.Text(), nullable=True),
    )
    op.execute(f"GRANT SELECT ON {', '.join(TABELAS)} TO radar_api")


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        f"REVOKE ALL ON {', '.join(TABELAS)} FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_table("planilha_resumo")
    op.drop_table("planilha_linha")
