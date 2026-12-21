"""tabela visao_salva, com escrita para radar_api

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-20 18:00:00.000000

UI nova, fase 2: as visões salvas da lista. São do usuário (`sub` do JWT), como a preferência
da 0017, e não da empresa nem do edital: nenhuma FK. `chave` é o nome sem distinção de
maiúsculas (calculada pela aplicação, para não depender da collation do banco) e fecha a chave
primária com o `sub`; `nome` é a grafia que a tela mostra. `consulta` é a query string da lista
já validada e normalizada pela API. Só acrescenta: o código anterior funciona com ela aplicada.
`radar_api` lê, grava, troca e apaga.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "visao_salva",
        sa.Column("sub", sa.Text(), nullable=False),
        sa.Column("chave", sa.Text(), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("consulta", sa.Text(), nullable=False),
        sa.Column("criada_em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("sub", "chave"),
        sa.CheckConstraint("char_length(chave) >= 1", name="ck_visao_salva_chave"),
        sa.CheckConstraint("char_length(nome) BETWEEN 1 AND 40", name="ck_visao_salva_nome"),
        sa.CheckConstraint("char_length(consulta) <= 500", name="ck_visao_salva_consulta"),
    )
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON visao_salva TO radar_api; "
        "END IF; END $$"
    )


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "REVOKE ALL ON visao_salva FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_table("visao_salva")
