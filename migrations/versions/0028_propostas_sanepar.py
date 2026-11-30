"""licitacao_sanepar, proposta_licitante, contrato_sanepar e sanepar_varredura

Revision ID: 0028
Revises: 0019
Create Date: 2026-11-29 23:00:00.000000

Inteligência de concorrentes da Sanepar: o detalhe da licitação homologada traz todas as
propostas (empresa e valor; a vencedora marcada) e os contratos do processo (vigência e total
com aditivos). `licitacao_sanepar` é o "já li" de cada detalhe (com ou sem propostas);
`proposta_licitante` é genérica (`fonte`, `cnpj`) para outras fontes de propostas por licitante;
`contrato_sanepar` fica à parte da futura `contrato` do PNCP (unificação descrita no relatório da
frente resultados-sanepar). Sem FK para `edital`: a carga histórica traz licitações que nunca
foram editais do radar. A API (`radar_api`) só lê as três.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0028"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABELAS = ("licitacao_sanepar", "proposta_licitante", "contrato_sanepar")


def upgrade() -> None:
    op.create_table(
        "licitacao_sanepar",
        sa.Column("id_na_fonte", sa.Text(), nullable=False),
        sa.Column("numero", sa.Text(), nullable=False),
        sa.Column("objeto", sa.Text(), nullable=False),
        sa.Column("modalidade", sa.Text(), nullable=True),
        sa.Column("situacao", sa.Text(), nullable=False),
        sa.Column("linhas", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("valor_maximo", sa.Numeric(), nullable=True),
        sa.Column("data_publicacao", sa.DateTime(), nullable=True),
        sa.Column("data_homologacao", sa.Date(), nullable=True),
        sa.Column("propostas", sa.Integer(), nullable=False),
        sa.Column("contratos", sa.Integer(), nullable=False),
        sa.Column("erro", sa.Text(), nullable=True),
        sa.Column("lido_em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id_na_fonte", name="pk_licitacao_sanepar"),
    )
    op.create_table(
        "proposta_licitante",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("fonte", sa.Text(), nullable=False),
        sa.Column("id_na_fonte", sa.Text(), nullable=False),
        sa.Column("lote", sa.Text(), nullable=False),
        sa.Column("posicao", sa.Integer(), nullable=True),
        sa.Column("ordem", sa.Integer(), nullable=False),
        sa.Column("proponente", sa.Text(), nullable=False),
        sa.Column("cnpj", sa.Text(), nullable=True),
        sa.Column("valor", sa.Numeric(), nullable=True),
        sa.Column("situacao", sa.Text(), nullable=False),
        sa.Column("valor_estimado", sa.Numeric(), nullable=True),
        sa.Column("estimado_do_processo", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("desconto", sa.Numeric(), nullable=True),
        sa.Column("orgao_cnpj", sa.Text(), nullable=True),
        sa.Column("uf", sa.CHAR(2), nullable=True),
        sa.Column("linhas", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("data_resultado", sa.Date(), nullable=True),
        sa.Column(
            "gravado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "fonte", "id_na_fonte", "lote", "ordem", name="uq_proposta_licitante_ordem"
        ),
        sa.CheckConstraint(
            "situacao IN ('vencedora', 'classificada', 'desclassificada', 'inabilitada',"
            " 'participante', 'acima_do_maximo', 'implausivel')",
            name="ck_proposta_licitante_situacao",
        ),
        sa.CheckConstraint(
            "(posicao IS NULL OR posicao >= 1) AND ordem >= 1",
            name="ck_proposta_licitante_posicao",
        ),
    )
    op.create_index("ix_proposta_licitante_edital", "proposta_licitante", ["fonte", "id_na_fonte"])
    op.create_index(
        "ix_proposta_licitante_linhas",
        "proposta_licitante",
        ["linhas"],
        postgresql_using="gin",
    )
    op.create_table(
        "contrato_sanepar",
        sa.Column("numero", sa.Text(), nullable=False),
        sa.Column("id_na_fonte", sa.Text(), nullable=False),
        sa.Column("contratada", sa.Text(), nullable=False),
        sa.Column("cnpj", sa.Text(), nullable=True),
        sa.Column("vigencia_fim", sa.Date(), nullable=True),
        sa.Column("valor_total", sa.Numeric(), nullable=True),
        sa.Column("arquivo", sa.Text(), nullable=True),
        sa.Column("objeto", sa.Text(), nullable=False),
        sa.Column("linhas", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column(
            "gravado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("numero", name="pk_contrato_sanepar"),
    )
    op.create_index("ix_contrato_sanepar_id_na_fonte", "contrato_sanepar", ["id_na_fonte"])
    op.create_index("ix_contrato_sanepar_vigencia_fim", "contrato_sanepar", ["vigencia_fim"])
    # Checkpoint da varredura das encerradas (só o coletor usa: sem grant para a API).
    op.create_table(
        "sanepar_varredura",
        sa.Column("termo", sa.Text(), nullable=False),
        sa.Column("desde", sa.Date(), nullable=False),
        sa.Column("proxima_pagina", sa.Integer(), nullable=False),
        sa.Column("concluida", sa.Boolean(), nullable=False),
        sa.Column("falhas", sa.Integer(), server_default="0", nullable=False),
        sa.Column("erro", sa.Text(), nullable=True),
        sa.Column("mais_nova", sa.Date(), nullable=True),
        sa.Column("atualizada_em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("termo", name="pk_sanepar_varredura"),
    )
    op.execute(f"GRANT SELECT ON {', '.join(TABELAS)} TO radar_api")


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        f"REVOKE ALL ON {', '.join(TABELAS)} FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_table("sanepar_varredura")
    op.drop_table("contrato_sanepar")
    op.drop_table("proposta_licitante")
    op.drop_table("licitacao_sanepar")
