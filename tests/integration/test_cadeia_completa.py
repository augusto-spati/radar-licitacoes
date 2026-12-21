"""A cadeia inteira de migrações sobe, desce até a base e sobe de novo num banco vazio.

Guarda da integração das frentes de 29/11 (0020 a 0030 religadas em fila): um downgrade que
esquece um objeto ou depende de outra frente quebra aqui.
"""

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect, text

NOVAS = {
    "edital_mudanca",
    "resumo_enviado",
    "planilha_linha",
    "planilha_resumo",
    "licitacao_sanepar",
    "proposta_licitante",
    "contrato_sanepar",
    "sanepar_varredura",
    "pca_item",
    "pca_busca",
    "edital_embedding",
    "talvez_interesse",
    "contrato",
    "contrato_coleta_dia",
    "indicador_municipio",
    "aviso_diario",
    "acompanhamento",
    "checklist_item",
    "edital_adiado",
    "edital_anotacao",
    "analise_contestacao",
    "visao_salva",
    "perfil_empresa",
    "perfil_empresa_historico",
}


def test_cadeia_inteira_sobe_desce_e_sobe(banco_migracao: tuple[AlembicConfig, Engine]) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "head")
    assert NOVAS <= set(inspect(alvo).get_table_names())
    assert "gasto_llm" in inspect(alvo).get_view_names()

    command.downgrade(config, "0019")
    assert not NOVAS & set(inspect(alvo).get_table_names())
    assert "gasto_llm" not in inspect(alvo).get_view_names()
    colunas = {c["name"] for c in inspect(alvo).get_columns("analise_edital")}
    assert not {"desatualizada_em", "documentos_lidos", "execucoes"} & colunas
    assert "aderencia" not in {c["name"] for c in inspect(alvo).get_columns("perfil_resumo")}
    assert "paginas_total" not in {c["name"] for c in inspect(alvo).get_columns("documento_edital")}

    command.downgrade(config, "base")
    command.upgrade(config, "head")
    with alvo.connect() as conexao:
        assert conexao.scalar(text("SELECT version_num FROM alembic_version")) == "0035"
