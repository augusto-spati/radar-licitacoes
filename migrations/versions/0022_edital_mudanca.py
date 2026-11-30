"""o que mudou no edital: tabela edital_mudanca, anexos e mudou_em no edital, análise desatualizada

Revision ID: 0022
Revises: 0019
Create Date: 2026-11-29 23:00:00.000000

O upsert da coleta sobrescrevia o edital: no OE-306/26 da Sanepar a impugnação foi acolhida, o
edital republicado, e o radar não percebeu. Agora cada diferença nos campos relevantes vira uma
linha de `edital_mudanca` (e o documento novo da lista de anexos também), `edital.mudou_em`
guarda a última e `edital.anexos` guarda a lista vista por último (para comparar com a próxima).

Sem mudança retroativa: a tabela nasce vazia e `anexos` nasce nulo. Edital com `anexos` nulo
não gera "documento novo" na primeira comparação; a coleta preenche a coluna na próxima vez que
o vê (mesmo sem mudança).

`analise_edital.desatualizada_em`: a coleta marca quando os documentos do edital podem ter
mudado; a próxima rodada de `radar analisar` refaz a análise só se o hash dos documentos mudou.

A outbox aceita `edital_mudou` (o evento para notificações futuras; o relay ainda não o
publica). `radar_api` lê `edital_mudanca` (as colunas novas de `edital` e `analise_edital` já
entram no SELECT da tabela inteira, 0016).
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


def _lista(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def upgrade() -> None:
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
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["fonte", "id_na_fonte"],
            ["edital.fonte", "edital.id_na_fonte"],
            name="fk_edital_mudanca_edital",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(f"campo IN ({_lista(CAMPOS)})", name="ck_edital_mudanca_campo"),
        sa.CheckConstraint(f"origem IN ({_lista(ORIGENS)})", name="ck_edital_mudanca_origem"),
    )
    op.create_index(
        "ix_edital_mudanca_edital", "edital_mudanca", ["fonte", "id_na_fonte", "momento"]
    )
    op.add_column("edital", sa.Column("anexos", postgresql.JSONB(), nullable=True))
    op.add_column("edital", sa.Column("mudou_em", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "analise_edital", sa.Column("desatualizada_em", sa.DateTime(timezone=True), nullable=True)
    )
    op.drop_constraint("ck_outbox_tipo", "outbox", type_="check")
    op.create_check_constraint(
        "ck_outbox_tipo",
        "outbox",
        "tipo IN ('pagina_coletada', 'retrato_coletado', 'coletar_janela', 'edital_mudou')",
    )
    op.execute("GRANT SELECT ON edital_mudanca TO radar_api")


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "REVOKE ALL ON edital_mudanca FROM radar_api; "
        "END IF; END $$"
    )
    op.execute("DELETE FROM outbox WHERE tipo = 'edital_mudou'")
    op.drop_constraint("ck_outbox_tipo", "outbox", type_="check")
    op.create_check_constraint(
        "ck_outbox_tipo",
        "outbox",
        "tipo IN ('pagina_coletada', 'retrato_coletado', 'coletar_janela')",
    )
    op.drop_column("analise_edital", "desatualizada_em")
    op.drop_column("edital", "mudou_em")
    op.drop_column("edital", "anexos")
    op.drop_index("ix_edital_mudanca_edital", table_name="edital_mudanca")
    op.drop_table("edital_mudanca")
