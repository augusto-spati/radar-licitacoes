"""tabela indicador_municipio (SINISA/SNIS) e grant de leitura para radar_api

Revision ID: 0031
Revises: 0019
Create Date: 2026-11-29 23:00:00.000000

Mapa de prospecção: indicadores de água por município e ano de referência (perdas na
distribuição, perdas por ligação, hidrometração, perdas de faturamento, população e o
prestador com o fim da delegação), carregados de um CSV com `radar mercado carregar`.
A chave é o código IBGE de 7 dígitos com o ano. `municipio_chave` é o nome sem acento e em
minúsculas, para casar com `edital.municipio` (o edital não traz código IBGE). A API só lê:
`radar_api` ganha SELECT.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "indicador_municipio",
        sa.Column("codigo_ibge", sa.Integer(), nullable=False),
        sa.Column("ano", sa.Integer(), nullable=False),
        sa.Column("uf", sa.CHAR(2), nullable=False),
        sa.Column("municipio", sa.Text(), nullable=False),
        sa.Column("municipio_chave", sa.Text(), nullable=False),
        sa.Column("prestador", sa.Text(), nullable=True),
        sa.Column("sigla_prestador", sa.Text(), nullable=True),
        sa.Column("natureza_juridica", sa.Text(), nullable=True),
        sa.Column("populacao_total", sa.Integer(), nullable=True),
        sa.Column("populacao_atendida", sa.Integer(), nullable=True),
        sa.Column("perdas_distribuicao", sa.Numeric(), nullable=True),
        sa.Column("perdas_por_ligacao", sa.Numeric(), nullable=True),
        sa.Column("hidrometracao", sa.Numeric(), nullable=True),
        sa.Column("perdas_faturamento", sa.Numeric(), nullable=True),
        sa.Column("instrumento_delegacao", sa.Text(), nullable=True),
        sa.Column("termino_delegacao", sa.Date(), nullable=True),
        sa.Column("fonte", sa.Text(), nullable=False),
        sa.Column(
            "carregado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("codigo_ibge", "ano"),
        sa.CheckConstraint(
            "codigo_ibge BETWEEN 1000000 AND 9999999", name="ck_indicador_municipio_ibge"
        ),
    )
    op.create_index(
        "ix_indicador_municipio_uf_chave", "indicador_municipio", ["uf", "municipio_chave"]
    )
    op.execute("GRANT SELECT ON indicador_municipio TO radar_api")


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "REVOKE ALL ON indicador_municipio FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_index("ix_indicador_municipio_uf_chave", table_name="indicador_municipio")
    op.drop_table("indicador_municipio")
