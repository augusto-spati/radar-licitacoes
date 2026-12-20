"""tabelas acompanhamento e checklist_item, com escrita para radar_api

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-20 14:00:00.000000

UI nova, fase 2: o que vem depois de "Vamos participar". A triagem não ganha estado: a etapa
(`proposta_enviada` ou `resultado`, este com `vencemos`/`perdemos`, motivo de lista fechada e
observação curta) mora em `acompanhamento`, uma linha por edital, e o checklist do edital em
`checklist_item`. As duas são da empresa e, como `triagem`, não têm FK para `edital` (sobrevivem
à reimportação). Só acrescenta: o código anterior funciona com ela aplicada. `radar_api` lê e
escreve nas duas (o DELETE desfaz a etapa e tira o item).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MOTIVOS = "'preco', 'inabilitacao', 'desclassificacao', 'prazo_perdido', 'cancelada', 'outro'"


def upgrade() -> None:
    op.create_table(
        "acompanhamento",
        sa.Column("fonte", sa.Text(), nullable=False),
        sa.Column("id_na_fonte", sa.Text(), nullable=False),
        sa.Column("etapa", sa.Text(), nullable=False),
        sa.Column("resultado", sa.Text(), nullable=True),
        sa.Column("motivo", sa.Text(), nullable=True),
        sa.Column("observacao", sa.Text(), nullable=True),
        sa.Column("alterado_por", sa.Text(), nullable=False),
        sa.Column("alterado_em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("fonte", "id_na_fonte"),
        sa.CheckConstraint(
            "etapa IN ('proposta_enviada', 'resultado')", name="ck_acompanhamento_etapa"
        ),
        sa.CheckConstraint(
            "resultado IS NULL OR resultado IN ('vencemos', 'perdemos')",
            name="ck_acompanhamento_resultado",
        ),
        sa.CheckConstraint(
            "(etapa = 'resultado') = (resultado IS NOT NULL)",
            name="ck_acompanhamento_resultado_so_na_etapa",
        ),
        sa.CheckConstraint(
            f"motivo IS NULL OR motivo IN ({_MOTIVOS})", name="ck_acompanhamento_motivo"
        ),
        sa.CheckConstraint(
            "motivo IS NULL OR resultado = 'perdemos'",
            name="ck_acompanhamento_motivo_so_perdemos",
        ),
        sa.CheckConstraint(
            "observacao IS NULL OR char_length(observacao) <= 200",
            name="ck_acompanhamento_observacao_curta",
        ),
        sa.CheckConstraint(
            "observacao IS NULL OR etapa = 'resultado'",
            name="ck_acompanhamento_observacao_so_resultado",
        ),
    )
    op.create_table(
        "checklist_item",
        sa.Column("fonte", sa.Text(), nullable=False),
        sa.Column("id_na_fonte", sa.Text(), nullable=False),
        sa.Column("item", sa.Text(), nullable=False),
        sa.Column("feito", sa.Boolean(), nullable=False),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("alterado_por", sa.Text(), nullable=False),
        sa.Column("alterado_em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("fonte", "id_na_fonte", "item"),
        sa.CheckConstraint("char_length(item) BETWEEN 1 AND 120", name="ck_checklist_item_tamanho"),
    )
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON acompanhamento, checklist_item TO radar_api; "
        "END IF; END $$"
    )


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "REVOKE ALL ON acompanhamento, checklist_item FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_table("checklist_item")
    op.drop_table("acompanhamento")
