"""tabela triagem, grupo radar_api e grants mínimos

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-28 14:00:00.000000

Etapa 8b: triagem dos editais. `triagem` não tem FK para `edital`: a decisão sobre um edital que
sumiu da fonte continua guardada. A API passa a rodar como `radar_api`, um grupo NOLOGIN com o
mínimo: SELECT nas tabelas que ela lê e escrita só em `triagem`. O login com senha é criado pelo
controlador como membro de `radar_api` (a senha nunca entra no repositório). O downgrade não faz
DROP ROLE: o papel é do cluster e pode ter grants em outro banco.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# O que a API lê hoje. Ficam de fora de propósito: outbox, trava_fonte,
# historico_carga, resposta_llm, gasto_planilha, alembic_version.
LEITURA_API = (
    "edital",
    "analise_edital",
    "documento_edital",
    "perfil_resumo",
    "coleta_janela",
    "coleta_retrato",
    # O frescor do PNCP (avisos de coleta do /api/painel) checa página pendente da janela.
    "pagina_bruta",
    "resultado_item",
    "resultado_busca",
    "resultado_externo",
    "preco_item",
    "planilha_edital",
)


def upgrade() -> None:
    op.create_table(
        "triagem",
        sa.Column("fonte", sa.Text(), nullable=False),
        sa.Column("id_na_fonte", sa.Text(), nullable=False),
        sa.Column("estado", sa.Text(), nullable=False),
        sa.Column("motivo", sa.Text(), nullable=True),
        sa.Column("alterado_por", sa.Text(), nullable=False),
        sa.Column("alterado_em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("fonte", "id_na_fonte"),
        sa.CheckConstraint(
            "estado IN ('avaliando', 'participar', 'nao_vamos')", name="ck_triagem_estado"
        ),
        sa.CheckConstraint(
            "motivo IS NULL OR char_length(motivo) <= 200", name="ck_triagem_motivo_curto"
        ),
        sa.CheckConstraint(
            "motivo IS NULL OR estado = 'nao_vamos'", name="ck_triagem_motivo_so_nao_vamos"
        ),
    )
    op.execute(
        "DO $$ BEGIN "
        "IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        "CREATE ROLE radar_api NOLOGIN; "
        "END IF; END $$"
    )
    op.execute("GRANT USAGE ON SCHEMA public TO radar_api")
    op.execute(f"GRANT SELECT ON {', '.join(LEITURA_API)} TO radar_api")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON triagem TO radar_api")


def downgrade() -> None:
    tabelas = ", ".join((*LEITURA_API, "triagem"))
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN "
        f"REVOKE ALL ON {tabelas} FROM radar_api; "
        "REVOKE USAGE ON SCHEMA public FROM radar_api; "
        "END IF; END $$"
    )
    op.drop_table("triagem")
