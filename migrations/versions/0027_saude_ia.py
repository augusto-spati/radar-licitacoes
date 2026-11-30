"""saúde da IA: cobertura de leitura gravada na análise, execuções, índice e gasto por hora

Revision ID: 0027
Revises: 0019
Create Date: 2026-11-29 23:30:00.000000

- `analise_edital.documentos_lidos` e `documentos_disponiveis`: o que a análise leu, gravado na
  hora dela. `documento_edital` é reescrito a cada tentativa e não serve para isso. Nulos nas
  análises antigas (sem backfill): o front não mostra "Lidos N de M" para elas.
- `analise_edital.execucoes`: quantas vezes a linha foi gravada. O upsert por
  (fonte, id, modelo, versão do prompt) sobrescreve a reanálise na mesma versão; este contador é
  o único rastro dela no banco. As análises antigas começam em 1.
- `ix_analise_edital_modelo_criada_em`: as janelas da saúde filtram por modelo e data.
- `gasto_llm_por_hora`: view de `resposta_llm` agregada por hora (soma do custo, chamadas e
  respostas inválidas), sem chave nem resposta. A API (`radar_api`) lê a view, não a tabela.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VIEW = """
CREATE VIEW gasto_llm_por_hora AS
SELECT date_trunc('hour', criada_em) AS hora,
       sum(custo_usd) AS custo_usd,
       count(*) AS chamadas,
       count(*) FILTER (WHERE invalida) AS invalidas
FROM resposta_llm
GROUP BY 1
"""


def upgrade() -> None:
    op.add_column("analise_edital", sa.Column("documentos_lidos", sa.Integer(), nullable=True))
    op.add_column(
        "analise_edital", sa.Column("documentos_disponiveis", sa.Integer(), nullable=True)
    )
    op.add_column(
        "analise_edital",
        sa.Column("execucoes", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )
    op.create_index("ix_analise_edital_modelo_criada_em", "analise_edital", ["modelo", "criada_em"])
    op.execute(VIEW)
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "GRANT SELECT ON gasto_llm_por_hora TO radar_api; "
        "END IF; END $$"
    )


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS gasto_llm_por_hora")
    op.drop_index("ix_analise_edital_modelo_criada_em", table_name="analise_edital")
    op.drop_column("analise_edital", "execucoes")
    op.drop_column("analise_edital", "documentos_disponiveis")
    op.drop_column("analise_edital", "documentos_lidos")
