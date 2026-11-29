"""valor estimado, orçamento sigiloso e município tirados do edital pela análise

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-29 10:00:00.000000

A Sanepar não publica valor estimado nem município no site; o edital (PDF) costuma trazer os
dois, ou dizer que o orçamento é sigiloso (Lei 13.303). A extração passa a tirá-los do texto, e
eles ficam em `analise_edital`, não em `edital`: o upsert da coleta reescreve o edital a cada
rodada e a origem não se mistura. Quem lê usa o da fonte e, só se ele for nulo, o da análise.

Sem grant novo: `radar_api` já tem SELECT na tabela `analise_edital` inteira (0016), o que vale
para colunas novas. Sem backfill: análise antiga não tem esses dados; quem os traz é a próxima
rodada de `radar analisar` (a versão do prompt mudou).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("analise_edital", sa.Column("valor_estimado_edital", sa.Numeric(), nullable=True))
    op.add_column(
        "analise_edital",
        sa.Column("orcamento_sigiloso", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("analise_edital", sa.Column("municipio_edital", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("analise_edital", "municipio_edital")
    op.drop_column("analise_edital", "orcamento_sigiloso")
    op.drop_column("analise_edital", "valor_estimado_edital")
