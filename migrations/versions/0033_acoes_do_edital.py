"""tabelas edital_adiado, edital_anotacao e analise_contestacao, com escrita para radar_api

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-20 16:00:00.000000

UI nova, fase 2: as ações no edital. `edital_adiado` é o "ver depois" (uma linha por edital, com
o dia em que ele volta para a fila), `edital_anotacao` as anotações livres e
`analise_contestacao` o "a análise está errada" (ancorado em campo e trecho, não no id da
análise). As três são da empresa e, como `triagem`, não têm FK para `edital` (sobrevivem à
reimportação). Só acrescenta: o código anterior funciona com ela aplicada. `radar_api` lê e
escreve nas três, só com o que cada uma usa: a anotação não é editada (sem UPDATE) e a
contestação não é apagada (sem DELETE). As colunas `id` são IDENTITY: o INSERT não pede grant
de sequência.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_GRANTS = (
    ("SELECT, INSERT, UPDATE, DELETE", "edital_adiado"),
    ("SELECT, INSERT, DELETE", "edital_anotacao"),
    ("SELECT, INSERT, UPDATE", "analise_contestacao"),
)


def upgrade() -> None:
    op.create_table(
        "edital_adiado",
        sa.Column("fonte", sa.Text(), nullable=False),
        sa.Column("id_na_fonte", sa.Text(), nullable=False),
        sa.Column("ate", sa.Date(), nullable=False),
        sa.Column("por", sa.Text(), nullable=False),
        sa.Column("em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("fonte", "id_na_fonte"),
    )
    op.create_table(
        "edital_anotacao",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("fonte", sa.Text(), nullable=False),
        sa.Column("id_na_fonte", sa.Text(), nullable=False),
        sa.Column("texto", sa.Text(), nullable=False),
        sa.Column("por", sa.Text(), nullable=False),
        sa.Column("por_sub", sa.Text(), nullable=False),
        sa.Column("em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "char_length(texto) BETWEEN 1 AND 1000", name="ck_edital_anotacao_tamanho"
        ),
    )
    op.create_index("ix_edital_anotacao_edital", "edital_anotacao", ["fonte", "id_na_fonte", "em"])
    op.create_table(
        "analise_contestacao",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("fonte", sa.Text(), nullable=False),
        sa.Column("id_na_fonte", sa.Text(), nullable=False),
        sa.Column("campo", sa.Text(), nullable=False),
        sa.Column("trecho", sa.Text(), nullable=False),
        sa.Column("tipo", sa.Text(), nullable=False),
        sa.Column("texto", sa.Text(), nullable=True),
        sa.Column("por", sa.Text(), nullable=False),
        sa.Column("por_sub", sa.Text(), nullable=False),
        sa.Column("em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "char_length(campo) BETWEEN 1 AND 80", name="ck_analise_contestacao_campo"
        ),
        sa.CheckConstraint("char_length(trecho) <= 500", name="ck_analise_contestacao_trecho"),
        sa.CheckConstraint("tipo IN ('errado', 'faltou')", name="ck_analise_contestacao_tipo"),
        sa.CheckConstraint(
            "texto IS NULL OR char_length(texto) BETWEEN 1 AND 500",
            name="ck_analise_contestacao_texto",
        ),
    )
    op.create_index(
        "ix_analise_contestacao_edital", "analise_contestacao", ["fonte", "id_na_fonte", "em"]
    )
    concessoes = " ".join(
        f"GRANT {direitos} ON {tabela} TO radar_api;" for direitos, tabela in _GRANTS
    )
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        f"{concessoes} "
        "END IF; END $$"
    )


def downgrade() -> None:
    tabelas = ", ".join(tabela for _, tabela in _GRANTS)
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        f"REVOKE ALL ON {tabelas} FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_table("analise_contestacao")
    op.drop_table("edital_anotacao")
    op.drop_table("edital_adiado")
