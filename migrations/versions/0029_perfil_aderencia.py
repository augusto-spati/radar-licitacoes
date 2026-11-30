"""perfil_resumo.aderencia (parâmetros da pontuação de aderência)

Revision ID: 0029
Revises: 0019
Create Date: 2026-11-29 23:00:00.000000

A API calcula a aderência 0-100 na leitura e não lê o perfil do S3: a análise, que já grava o
resumo do perfil, grava também o bloco `[aderencia]` dele (bases, raio, faixa de valor, tipos de
cliente, pesos) e `depende_de_consorcio`, num JSONB. Coluna nula = perfil sem o bloco (vale a
config padrão). O GRANT de SELECT da `radar_api` é da tabela: cobre a coluna nova.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0029"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("perfil_resumo", sa.Column("aderencia", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("perfil_resumo", "aderencia")
