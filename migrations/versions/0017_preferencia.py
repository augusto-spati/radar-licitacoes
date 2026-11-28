"""tabela preferencia_usuario e grant para radar_api

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-28 18:00:00.000000

Etapa 8c: a ordem de prioridade dos critérios é por usuário, chaveada pelo `sub` do JWT. A tabela
só acrescenta (o código da 08b funciona com ela aplicada) e o login não muda: `radar_api` ganha
SELECT, INSERT e UPDATE nela, sem DELETE.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "preferencia_usuario",
        sa.Column("sub", sa.Text(), nullable=False),
        sa.Column("prioridade", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("sub"),
        sa.CheckConstraint(
            "prioridade @> ARRAY['prazo', 'aderencia', 'valor', 'local']::text[] "
            "AND cardinality(prioridade) = 4",
            name="ck_preferencia_permutacao",
        ),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON preferencia_usuario TO radar_api")


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "REVOKE ALL ON preferencia_usuario FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_table("preferencia_usuario")
