"""documento_edital: status parcial e paginas_total

Revision ID: 0031
Revises: 0030
Create Date: 2026-11-30 08:00:00.000000

A extração de PDF passou a ler página a página com prazo e a guardar o texto já lido quando o
prazo acaba (antes o documento inteiro virava `falha`). O status novo `parcial` entra no
`ck_documento_edital_status` e `paginas_total` guarda quantas páginas o PDF tem (`paginas`
continua sendo as lidas, as que entram no texto juntado).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ANTIGOS = "'extraido', 'sem_texto', 'nao_pdf', 'grande_demais', 'falha'"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("documento_edital", sa.Column("paginas_total", sa.Integer(), nullable=True))
    op.drop_constraint("ck_documento_edital_status", "documento_edital", type_="check")
    op.create_check_constraint(
        "ck_documento_edital_status",
        "documento_edital",
        "status IN ('extraido', 'parcial', 'sem_texto', 'nao_pdf', 'grande_demais', 'falha')",
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    # O CHECK antigo não aceita `parcial`: o documento volta a `falha` (a análise refaz).
    op.execute(
        "UPDATE documento_edital SET status = 'falha', "
        "erro = 'leitura parcial (desfeita no downgrade)' WHERE status = 'parcial'"
    )
    op.drop_constraint("ck_documento_edital_status", "documento_edital", type_="check")
    op.create_check_constraint(
        "ck_documento_edital_status", "documento_edital", f"status IN ({_ANTIGOS})"
    )
    op.drop_column("documento_edital", "paginas_total")
