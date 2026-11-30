"""tabela resumo_enviado (resumo diário por e-mail)

Revision ID: 0025
Revises: 0019
Create Date: 2026-11-29 23:30:00.000000

O `radar resumo enviar` grava uma linha por (dia de Brasília, destinatário) na mesma transação
do envio: a segunda execução do dia acha a linha e não envia de novo; falha do SES desfaz a linha.
`enviado_em` também marca o "desde o último resumo" dos editais novos.

Sem grant para `radar_api`: a API não lê nem escreve a tabela (só a CLI, como dono do banco).
O downgrade revoga por garantia, como as anteriores.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "resumo_enviado",
        sa.Column("dia", sa.Date(), nullable=False),
        sa.Column("destinatario", sa.Text(), nullable=False),
        sa.Column("enviado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id_mensagem", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("dia", "destinatario"),
    )


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "REVOKE ALL ON resumo_enviado FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_table("resumo_enviado")
