"""o que mudou no edital: tabela edital_mudanca, anexos e mudou_em no edital, análise desatualizada

Revision ID: 0022
Revises: 0019
Create Date: 2026-11-29 23:00:00.000000

O upsert da coleta sobrescrevia o edital: no OE-306/26 da Sanepar a impugnação foi acolhida, o
edital republicado, e o radar não percebeu. Agora cada diferença nos campos relevantes vira uma
linha de `edital_mudanca` (e o documento novo da lista de anexos também). `relevante` separa o
que acende o selo "alterado" (prazo, valor, objeto, modalidade, documento novo, situação fora
do ciclo normal) do que só fica no histórico (abertura → julgamento, fechamento pela
reconciliação). `edital.mudou_em` guarda a última relevante.

`edital.anexos` guarda a lista vista por último no detalhe; nulo = desconhecida (edital de antes
da 0022 ou visto só com o detalhe falho), e de nulo nunca sai "documento novo".
`edital.detalhe_ausente`: o edital foi gravado com os dados da lista porque o detalhe falhou; o
primeiro detalhe bom só vira a referência, sem comparar.

Sem mudança retroativa: a tabela nasce vazia, `anexos` nasce nulo e `detalhe_ausente` falso.

`analise_edital.desatualizada_em`: a coleta marca quando os documentos do edital podem ter
mudado; a próxima rodada de `radar analisar` refaz a análise só se o hash dos documentos mudou.

`radar_api` lê `edital_mudanca` (as colunas novas de `edital` e `analise_edital` já entram no
SELECT da tabela inteira, 0016). `lock_timeout`: o ALTER em `edital` desiste em vez de enfileirar
as leituras da API atrás de uma coleta com `FOR UPDATE` aberta; aí é só rodar de novo.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0022"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CAMPOS = (
    "data_encerramento_proposta",
    "data_abertura_proposta",
    "situacao",
    "valor_estimado",
    "objeto",
    "modalidade",
    "documento_novo",
)
ORIGENS = ("coleta", "reconciliacao")
TIPOS_DOCUMENTO = ("resposta", "errata", "retificacao", "adendo", "republicacao")


def _lista(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "edital_mudanca",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("fonte", sa.Text(), nullable=False),
        sa.Column("id_na_fonte", sa.Text(), nullable=False),
        sa.Column("momento", sa.DateTime(timezone=True), nullable=False),
        sa.Column("campo", sa.Text(), nullable=False),
        sa.Column("valor_anterior", sa.Text(), nullable=True),
        sa.Column("valor_novo", sa.Text(), nullable=True),
        sa.Column("tipo_documento", sa.Text(), nullable=True),
        sa.Column("origem", sa.Text(), nullable=False),
        sa.Column("relevante", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["fonte", "id_na_fonte"],
            ["edital.fonte", "edital.id_na_fonte"],
            name="fk_edital_mudanca_edital",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(f"campo IN ({_lista(CAMPOS)})", name="ck_edital_mudanca_campo"),
        sa.CheckConstraint(f"origem IN ({_lista(ORIGENS)})", name="ck_edital_mudanca_origem"),
        sa.CheckConstraint(
            f"tipo_documento IS NULL OR tipo_documento IN ({_lista(TIPOS_DOCUMENTO)})",
            name="ck_edital_mudanca_tipo_documento",
        ),
    )
    op.create_index(
        "ix_edital_mudanca_edital", "edital_mudanca", ["fonte", "id_na_fonte", "momento"]
    )
    op.add_column("edital", sa.Column("anexos", postgresql.JSONB(), nullable=True))
    op.add_column("edital", sa.Column("mudou_em", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "edital",
        sa.Column("detalhe_ausente", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "analise_edital", sa.Column("desatualizada_em", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute("GRANT SELECT ON edital_mudanca TO radar_api")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "REVOKE ALL ON edital_mudanca FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_column("analise_edital", "desatualizada_em")
    op.drop_column("edital", "detalhe_ausente")
    op.drop_column("edital", "mudou_em")
    op.drop_column("edital", "anexos")
    op.drop_index("ix_edital_mudanca_edital", table_name="edital_mudanca")
    op.drop_table("edital_mudanca")
