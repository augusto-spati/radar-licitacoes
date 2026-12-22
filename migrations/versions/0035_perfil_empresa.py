"""tabelas perfil_empresa e perfil_empresa_historico, com escrita para radar_api

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-21 10:00:00.000000

UI nova, fase 2: o perfil da empresa passa a morar no banco (decisão de 21/12/2026). A tela
grava pela API, o que desfaz de propósito a regra da 0026 ("a API não lê o perfil"): desde aqui
`radar_api` lê e grava o perfil inteiro, e não só o `perfil_resumo`.

`perfil_empresa` tem uma linha só (`id` booleano, sempre true). `dados` é o perfil em JSON, no
esquema de `radar.analise.Perfil`. `recomparado_em` nulo ou anterior a `alterado_em` diz que os
vereditos gravados ainda são do perfil anterior: o `radar analisar` recompara e o preenche.
`perfil_empresa_historico` recebe a versão anterior a cada gravação.

Só acrescenta: o código anterior funciona com ela aplicada. `radar_api` lê, insere e troca o
perfil (nunca apaga a linha); no histórico, lê e insere (ninguém apaga nem reescreve histórico
pela API).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "perfil_empresa",
        sa.Column("id", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("dados", postgresql.JSONB(), nullable=False),
        sa.Column("alterado_por", sa.Text(), nullable=False),
        sa.Column("alterado_por_sub", sa.Text(), nullable=False),
        sa.Column("alterado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recomparado_em", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("id", name="ck_perfil_empresa_uma_linha"),
    )
    op.create_table(
        "perfil_empresa_historico",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("dados", postgresql.JSONB(), nullable=False),
        sa.Column("alterado_por", sa.Text(), nullable=False),
        sa.Column("alterado_por_sub", sa.Text(), nullable=False),
        sa.Column("alterado_em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_perfil_empresa_historico_alterado_em",
        "perfil_empresa_historico",
        ["alterado_em", "id"],
    )
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "GRANT SELECT, INSERT, UPDATE ON perfil_empresa TO radar_api; "
        "GRANT SELECT, INSERT ON perfil_empresa_historico TO radar_api; "
        "END IF; END $$"
    )


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "REVOKE ALL ON perfil_empresa_historico FROM radar_api; "
        "REVOKE ALL ON perfil_empresa FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_index("ix_perfil_empresa_historico_alterado_em", table_name="perfil_empresa_historico")
    op.drop_table("perfil_empresa_historico")
    op.drop_table("perfil_empresa")
