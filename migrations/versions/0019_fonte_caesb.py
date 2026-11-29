"""fonte caesb no CHECK de edital.fonte

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-29 20:00:00.000000

Coletor da Caesb (Portal de Compras Públicas): a fonte nova entra no `ck_edital_fonte`. É o
único CHECK com a lista de fontes: `coleta_retrato.fonte`, `trava_fonte.fonte` e
`analise_edital.fonte` são texto livre, e a retenção e o frescor leem a fonte da própria linha.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_edital_fonte", "edital", type_="check")
    op.create_check_constraint(
        "ck_edital_fonte",
        "edital",
        "fonte IN ('pncp', 'sanepar', 'compesa', 'dae_jundiai', 'caesb')",
    )


def downgrade() -> None:
    # O CHECK antigo não aceita a fonte: os editais dela são apagados.
    op.execute("DELETE FROM edital WHERE fonte = 'caesb'")
    op.drop_constraint("ck_edital_fonte", "edital", type_="check")
    op.create_check_constraint(
        "ck_edital_fonte", "edital", "fonte IN ('pncp', 'sanepar', 'compesa', 'dae_jundiai')"
    )
