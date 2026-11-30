"""tabelas contrato e contrato_coleta_dia e grant de leitura para radar_api

Revision ID: 0028
Revises: 0027
Create Date: 2026-11-29 23:00:00.000000

Contratos a vencer: o coletor varre o PNCP por dia de publicação (`/contratos`), guarda só o que
casa com as linhas e UFs do filtro (`contrato`) e marca o progresso de cada dia em
`contrato_coleta_dia`. A API lê `contrato` como `radar_api` (o login `radar_api_lambda` é membro
do grupo): só SELECT, sem escrita; o checkpoint dos dias fica fora do papel. O grant é direto
(como na 0017): sem o papel da 0016, a migração falha em vez de a API dar 500 depois.

`fonte` diz de onde veio o contrato: "pncp" (chave `numeroControlePNCP`) ou "tcepe" (Compesa,
que não publica contratos no PNCP; chave `tcepe:{instrumentoJuridicoId}`). Entrou aqui, e não
numa migração nova, porque esta ainda não foi aplicada em lugar nenhum (frente compesa-contratos).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "contrato_coleta_dia",
        sa.Column("dia", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("proxima_pagina", sa.Integer(), server_default="1", nullable=False),
        sa.Column("total_paginas", sa.Integer(), nullable=True),
        sa.Column("registros_lidos", sa.Integer(), server_default="0", nullable=False),
        sa.Column("registros_gravados", sa.Integer(), server_default="0", nullable=False),
        sa.Column("erro", sa.Text(), nullable=True),
        sa.Column("atualizada_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("concluida_em", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pendente', 'concluida', 'falha')", name="ck_contrato_coleta_dia_status"
        ),
        sa.PrimaryKeyConstraint("dia"),
    )
    op.create_table(
        "contrato",
        sa.Column("id_pncp", sa.Text(), nullable=False),
        sa.Column("fonte", sa.Text(), server_default="pncp", nullable=False),
        sa.Column("orgao_cnpj", sa.Text(), nullable=False),
        sa.Column("orgao_nome", sa.Text(), nullable=False),
        sa.Column("unidade_nome", sa.Text(), nullable=True),
        sa.Column("uf", sa.Text(), nullable=True),
        sa.Column("municipio", sa.Text(), nullable=True),
        sa.Column("ano", sa.Integer(), nullable=False),
        sa.Column("sequencial", sa.Integer(), nullable=False),
        sa.Column("numero", sa.Text(), nullable=True),
        sa.Column("tipo", sa.Text(), nullable=True),
        sa.Column("categoria", sa.Text(), nullable=True),
        sa.Column("id_compra", sa.Text(), nullable=True),
        sa.Column("fornecedor_cnpj", sa.Text(), nullable=True),
        sa.Column("fornecedor_nome", sa.Text(), nullable=True),
        sa.Column("objeto", sa.Text(), nullable=False),
        sa.Column("valor_global", sa.Numeric(), nullable=True),
        sa.Column("valor_acumulado", sa.Numeric(), nullable=True),
        sa.Column("data_assinatura", sa.Date(), nullable=True),
        sa.Column("vigencia_inicio", sa.Date(), nullable=True),
        sa.Column("vigencia_fim", sa.Date(), nullable=True),
        sa.Column("data_publicacao", sa.Date(), nullable=True),
        sa.Column("linhas", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("bruto", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("termos", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("aditivos", sa.Integer(), server_default="0", nullable=False),
        sa.Column("vigencia_fim_termos", sa.Date(), nullable=True),
        sa.Column("rescindido_em", sa.Date(), nullable=True),
        sa.Column("valor_termos", sa.Numeric(), nullable=True),
        sa.Column("fornecedor_termo_cnpj", sa.Text(), nullable=True),
        sa.Column("fornecedor_termo_nome", sa.Text(), nullable=True),
        sa.Column("termos_consultados_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("primeiro_visto_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("fonte IN ('pncp', 'tcepe')", name="ck_contrato_fonte"),
        sa.PrimaryKeyConstraint("id_pncp"),
    )
    # A consulta filtra e ordena pela vigência efetiva (`vigencia_efetiva()` no coletor).
    op.create_index(
        "ix_contrato_vigencia_efetiva",
        "contrato",
        [sa.text("coalesce(rescindido_em, greatest(vigencia_fim, vigencia_fim_termos))")],
    )
    # Direto, como na 0017: sem o papel `radar_api` (0016) a migração falha alto.
    op.execute("GRANT SELECT ON contrato TO radar_api")


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "REVOKE ALL ON contrato FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_index("ix_contrato_vigencia_efetiva", table_name="contrato")
    op.drop_table("contrato")
    op.drop_table("contrato_coleta_dia")
