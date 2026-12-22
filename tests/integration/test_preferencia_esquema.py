"""Esquema 0017: preferencia_usuario e grants exatos de radar_api (com a 0028)."""

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

# Cópia literal de LEITURA_API da migração 0016 (testes não importam migração).
LEITURA_API = (
    "edital",
    "analise_edital",
    "documento_edital",
    "perfil_resumo",
    "coleta_janela",
    "coleta_retrato",
    "pagina_bruta",
    "resultado_item",
    "resultado_busca",
    "resultado_externo",
    "preco_item",
    "planilha_edital",
    # 0020: o detalhe lê o histórico de mudanças do edital.
    "edital_mudanca",
    # 0023 (planilha-completa): a tabela de custos do edital.
    "planilha_linha",
    "planilha_resumo",
    # 0024: propostas e contratos da Sanepar.
    "licitacao_sanepar",
    "proposta_licitante",
    "contrato_sanepar",
    # 0025: o "Vai sair" lê o PCA.
    "pca_item",
    "pca_busca",
    # 0030: os avisos dos diários oficiais (Querido Diário), só leitura.
    "aviso_diario",
)
ESCRITA_API = {
    "triagem": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "preferencia_usuario": {"SELECT", "INSERT", "UPDATE"},
    # 0029: mapa de prospecção, só leitura.
    "indicador_municipio": {"SELECT"},
    # 0032: etapa depois de "Vamos participar" e checklist do edital.
    "acompanhamento": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "checklist_item": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    # 0033: ver depois, anotações (sem edição) e contestação da análise (sem apagar).
    "edital_adiado": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "edital_anotacao": {"SELECT", "INSERT", "DELETE"},
    "analise_contestacao": {"SELECT", "INSERT", "UPDATE"},
    # 0034: visões salvas da lista, por usuário.
    "visao_salva": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    # 0035: o perfil da empresa (uma linha, nunca apagada) e o histórico dele (só acrescenta).
    "perfil_empresa": {"SELECT", "INSERT", "UPDATE"},
    "perfil_empresa_historico": {"SELECT", "INSERT"},
}
# Leitura acrescentada depois da 0016 (0027: talvez interesse).
LEITURA_NOVA = ("talvez_interesse",)

_INSERIR = text(
    "INSERT INTO preferencia_usuario (sub, prioridade, atualizado_em) "
    "VALUES (:sub, :prioridade, now())"
)
_PADRAO = ["prazo", "aderencia", "valor", "local"]


@pytest.mark.parametrize(
    "prioridade",
    [
        ["prazo", "aderencia", "valor"],
        ["prazo", "prazo", "valor", "local"],
        ["prazo", "aderencia", "valor", "local", "prazo"],
        ["prazo", "aderencia", "valor", "peso"],
    ],
)
def test_preferencia_so_aceita_permutacao(sessao: Session, prioridade: list[str]) -> None:
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(_INSERIR, {"sub": "a", "prioridade": prioridade})


def test_preferencia_aceita_permutacao(sessao: Session) -> None:
    sessao.execute(_INSERIR, {"sub": "a", "prioridade": ["local", "valor", "prazo", "aderencia"]})


def test_grants_do_radar_api_sao_exatamente_estes(sessao: Session) -> None:
    linhas = sessao.execute(
        text(
            "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
            "WHERE grantee = 'radar_api'"
        )
    ).all()
    grants: dict[str, set[str]] = {}
    for tabela, privilegio in linhas:
        grants.setdefault(tabela, set()).add(privilegio)
    # A view da 0022 (custo sem chave nem resposta) entra junto das tabelas de leitura; a 0027
    # (talvez-interesse) só dá SELECT no talvez_interesse, nunca nos vetores; a 0028 (contratos
    # a vencer) dá SELECT em `contrato` (o checkpoint fica fora).
    leitura = (*LEITURA_API, *LEITURA_NOVA, "gasto_llm", "contrato")
    assert grants == {t: {"SELECT"} for t in leitura} | ESCRITA_API
    assert "resposta_llm" not in grants
    assert "edital_embedding" not in grants


def test_radar_api_le_e_grava_preferencia_mas_nao_apaga(sessao: Session) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    sessao.execute(_INSERIR, {"sub": "a", "prioridade": _PADRAO})
    sessao.execute(
        text(
            "INSERT INTO preferencia_usuario (sub, prioridade, atualizado_em) "
            "VALUES ('a', ARRAY['local','valor','aderencia','prazo'], now()) "
            "ON CONFLICT (sub) DO UPDATE SET prioridade = EXCLUDED.prioridade, "
            "atualizado_em = EXCLUDED.atualizado_em"
        )
    )
    sessao.execute(text("UPDATE preferencia_usuario SET atualizado_em = now()"))
    assert sessao.scalar(text("SELECT count(*) FROM preferencia_usuario")) == 1
    with pytest.raises(ProgrammingError, match="permission denied"), sessao.begin_nested():
        sessao.execute(text("DELETE FROM preferencia_usuario"))


def test_downgrade_0017_volta_e_sobe_de_novo(
    banco_migracao: tuple[AlembicConfig, Engine],
) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "head")
    assert "preferencia_usuario" in inspect(alvo).get_table_names()
    command.downgrade(config, "0016")
    assert "preferencia_usuario" not in inspect(alvo).get_table_names()
    assert "triagem" in inspect(alvo).get_table_names()
    command.upgrade(config, "head")
    assert "preferencia_usuario" in inspect(alvo).get_table_names()
