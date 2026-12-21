"""A API inteira roda como o papel `radar_api`: só lê e só escreve no que tem grant."""

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any, cast

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session
from test_api import (
    AGORA,
    _gravar_analise,
    _gravar_preco,
    _gravar_resultado,
    _perfil_real,
    _registro,
    _SessaoEmprestada,
    config_filtro,  # noqa: F401 (fixture)
)
from test_api_contratos import gravar_contrato
from test_api_planilha import _gravar_planilha

from radar.api.app import criar_app
from radar.api.identidade import Identidade
from radar.coleta.modelos import AvisoDiario, ColetaRetrato
from radar.editais import TalvezInteresse, gravar_indicadores, ler_arquivo, registrar
from radar.pca import PcaBusca, PcaItem

FICTICIOS = Path(__file__).resolve().parents[1] / "dados" / "mercado" / "indicadores_ficticios.csv"
ALVO = "00394460000141-1-000123/2026"
ID_PUB = f"pncp~{ALVO}"
ORDEM = {"ordem": ["local", "valor", "aderencia", "prazo"]}
PRIORIDADE = {"prioridade": ["local", "prazo", "aderencia", "valor"]}
PERFIL: dict[str, Any] = {
    "porte": "epp",
    "capital_social": "800000",
    "garantia_maxima_percentual": "5",
    "faz_visita_tecnica": True,
    "depende_de_consorcio": False,
    "documentos": ["certidao_federal"],
}

# (nome, método, rota do app, url, argumentos do TestClient): a tabela que o teste do
# papel percorre. Rota nova no app sem linha aqui quebra test_papel_cobre_todas_as_rotas.
CHAMADAS: list[tuple[str, str, str, str, dict[str, Any]]] = [
    ("status", "GET", "/api/status", "/api/status", {}),
    ("lista", "GET", "/api/editais", "/api/editais", {"params": {"todos": "true"}}),
    ("lista_ordem", "GET", "/api/editais", "/api/editais", {"params": ORDEM}),
    ("painel", "GET", "/api/painel", "/api/painel", {}),
    (
        "avisos_diario",
        "GET",
        "/api/avisos-diario",
        "/api/avisos-diario",
        {"params": {"dias": "30", "uf": "SP"}},
    ),
    ("painel_ordem", "GET", "/api/painel", "/api/painel", {"params": ORDEM}),
    ("detalhe", "GET", "/api/editais/{id_publico:path}", f"/api/editais/{ID_PUB}", {}),
    ("historico", "GET", "/api/historicos/{id_publico:path}", f"/api/historicos/{ID_PUB}", {}),
    ("precos", "GET", "/api/precos/{id_publico:path}", f"/api/precos/{ID_PUB}", {}),
    ("planilha", "GET", "/api/planilhas/{id_publico:path}", f"/api/planilhas/{ID_PUB}", {}),
    ("analise", "GET", "/api/analises/{id_publico:path}", f"/api/analises/{ID_PUB}", {}),
    ("saude_ia", "GET", "/api/saude-ia", "/api/saude-ia", {}),
    ("saude_coletas", "GET", "/api/saude-coletas", "/api/saude-coletas", {}),
    ("mercado", "GET", "/api/mercado", "/api/mercado", {"params": {"uf": "SP"}}),
    (
        "mercado_edital",
        "GET",
        "/api/mercado/editais/{id_publico:path}",
        f"/api/mercado/editais/{ID_PUB}",
        {},
    ),
    (
        "contestaveis",
        "GET",
        "/api/contestaveis/{id_publico:path}",
        f"/api/contestaveis/{ID_PUB}",
        {},
    ),
    ("concorrentes", "GET", "/api/concorrentes", "/api/concorrentes", {"params": {"meses": 24}}),
    (
        "put",
        "PUT",
        "/api/triagem/{id_publico:path}",
        f"/api/triagem/{ID_PUB}",
        {"json": {"estado": "participar"}},
    ),
    # Depois do PUT: o edital triado entra na agenda (lê edital, triagem e analise_edital).
    ("agenda", "GET", "/api/agenda.ics", "/api/agenda.ics", {}),
    # Com a triagem `participar`: a etapa, o quadro (lê edital, triagem, acompanhamento,
    # checklist_item e analise_edital) e o checklist. O DELETE da etapa vem antes do da triagem.
    (
        "etapa_put",
        "PUT",
        "/api/acompanhamento/{id_publico:path}",
        f"/api/acompanhamento/{ID_PUB}",
        {"json": {"etapa": "resultado", "resultado": "perdemos", "motivo": "preco"}},
    ),
    (
        "checklist_put",
        "PUT",
        "/api/checklist/{id_publico:path}",
        f"/api/checklist/{ID_PUB}",
        {"json": {"item": "Garantia de proposta", "feito": True}},
    ),
    ("checklist", "GET", "/api/checklist/{id_publico:path}", f"/api/checklist/{ID_PUB}", {}),
    ("quadro", "GET", "/api/acompanhamento", "/api/acompanhamento", {}),
    (
        "checklist_delete",
        "DELETE",
        "/api/checklist/{id_publico:path}",
        f"/api/checklist/{ID_PUB}",
        {"params": {"item": "Garantia de proposta"}},
    ),
    (
        "etapa_delete",
        "DELETE",
        "/api/acompanhamento/{id_publico:path}",
        f"/api/acompanhamento/{ID_PUB}",
        {},
    ),
    ("delete", "DELETE", "/api/triagem/{id_publico:path}", f"/api/triagem/{ID_PUB}", {}),
    # Sem triagem de novo: o ver depois (lê triagem, escreve edital_adiado), a lista dos adiados,
    # as anotações, a contestação (que a rota da análise lê) e a agenda de um edital.
    (
        "adiar_put",
        "PUT",
        "/api/adiar/{id_publico:path}",
        f"/api/adiar/{ID_PUB}",
        {"json": {"ate": (AGORA.date() + timedelta(days=3)).isoformat()}},
    ),
    ("lista_adiados", "GET", "/api/editais", "/api/editais", {"params": {"adiados": "true"}}),
    ("adiar_delete", "DELETE", "/api/adiar/{id_publico:path}", f"/api/adiar/{ID_PUB}", {}),
    (
        "anotacao_post",
        "POST",
        "/api/anotacoes/{id_publico:path}",
        f"/api/anotacoes/{ID_PUB}",
        {"json": {"texto": "Ligar para o órgão"}},
    ),
    ("anotacoes", "GET", "/api/anotacoes/{id_publico:path}", f"/api/anotacoes/{ID_PUB}", {}),
    (
        "contestacao_post",
        "POST",
        "/api/contestacoes/{id_publico:path}",
        f"/api/contestacoes/{ID_PUB}",
        {"json": {"campo": "capital_social_minimo", "trecho": "capital", "tipo": "errado"}},
    ),
    (
        "analise_contestada",
        "GET",
        "/api/analises/{id_publico:path}",
        f"/api/analises/{ID_PUB}",
        {},
    ),
    (
        "agenda_edital",
        "GET",
        "/api/agenda/{id_publico:path}.ics",
        f"/api/agenda/{ID_PUB}.ics",
        {},
    ),
    ("preferencias", "GET", "/api/preferencias", "/api/preferencias", {}),
    ("vai_sair", "GET", "/api/vai-sair", "/api/vai-sair", {}),
    ("preferencias_put", "PUT", "/api/preferencias", "/api/preferencias", {"json": PRIORIDADE}),
    # As visões salvas do usuário (só visao_salva): grava duas, lista, apaga uma e lista de novo.
    (
        "visao_put",
        "PUT",
        "/api/visoes/{nome:path}",
        "/api/visoes/Obras%20de%20SP",
        {"json": {"consulta": "triagem=sem&uf=SP"}},
    ),
    (
        "visao_put_outra",
        "PUT",
        "/api/visoes/{nome:path}",
        "/api/visoes/Novos",
        {"json": {"consulta": "novos=true"}},
    ),
    ("visoes", "GET", "/api/visoes", "/api/visoes", {}),
    ("visao_delete", "DELETE", "/api/visoes/{nome:path}", "/api/visoes/novos", {}),
    ("visoes_depois", "GET", "/api/visoes", "/api/visoes", {}),
    # O perfil da empresa: vazio, gravado duas vezes (a segunda põe a primeira no histórico,
    # com o SELECT ... FOR UPDATE da linha única), lido, o histórico e as pendências (que leem
    # edital, triagem e analise_edital).
    ("perfil_vazio", "GET", "/api/perfil", "/api/perfil", {}),
    ("perfil_put", "PUT", "/api/perfil", "/api/perfil", {"json": {"dados": PERFIL}}),
    (
        "perfil_put_de_novo",
        "PUT",
        "/api/perfil",
        "/api/perfil",
        {"json": {"dados": {**PERFIL, "capital_social": "900000"}}},
    ),
    ("perfil", "GET", "/api/perfil", "/api/perfil", {}),
    ("perfil_historico", "GET", "/api/perfil/historico", "/api/perfil/historico", {}),
    ("perfil_pendencias", "GET", "/api/perfil/pendencias", "/api/perfil/pendencias", {}),
    (
        "talvez",
        "GET",
        "/api/talvez-interesse",
        "/api/talvez-interesse",
        {"params": {"todos": "true"}},
    ),
    (
        "contratos",
        "GET",
        "/api/contratos-a-vencer",
        "/api/contratos-a-vencer",
        {"params": {"meses": 12, "uf": ["SP"]}},
    ),
]
# O DELETE da anotação precisa do id que o POST devolve: o teste o chama à parte.
ROTA_APAGAR_ANOTACAO = ("DELETE", "/api/anotacoes/{id_publico:path}/{id_anotacao}")
EXERCITADAS = {(metodo, rota) for _, metodo, rota, _, _ in CHAMADAS} | {ROTA_APAGAR_ANOTACAO}


def test_api_inteira_roda_como_radar_api(sessao: Session, config_filtro: Path) -> None:  # noqa: F811
    registrar(
        sessao,
        [
            _registro(ALVO, "Troca de hidrometro e vazamento"),
            _registro("velho/2026", "Conserto de vazamento", encerramento="2026-10-01T10:00:00"),
        ],
    )
    _gravar_analise(sessao, ALVO)
    _gravar_resultado(sessao, "velho/2026")
    _gravar_preco(sessao, "h0", "100")
    _gravar_planilha(sessao, ALVO)
    _perfil_real(sessao)
    gravar_contrato(sessao, "x-1/2026", "SP", AGORA.date() + timedelta(days=60))
    gravar_indicadores(sessao, ler_arquivo(FICTICIOS))
    sessao.add(
        ColetaRetrato(fonte="sanepar", status="falha", iniciado_em=AGORA - timedelta(hours=1))
    )
    sessao.add(
        PcaItem(
            orgao_cnpj="00394460000141",
            ano=2027,
            sequencial=1,
            numero_item=1,
            orgao_nome="SAAE Teste",
            uf="SP",
            data_desejada=AGORA.date() + timedelta(days=60),
            linhas=["perdas"],
            motivo="termo",
            visto_em=AGORA,
        )
    )
    sessao.add(
        PcaBusca(
            orgao_cnpj="00394460000141",
            ano=2027,
            buscado_em=AGORA,
            sequenciais=1,
            itens_lidos=1,
            itens_relevantes=1,
        )
    )
    # Uma linha no talvez: a rota lê o cabeçalho e faz as junções (edital, triagem, análise).
    sessao.add(
        TalvezInteresse(
            fonte="pncp",
            id_na_fonte=ALVO,
            score=0.5,
            similaridade=0.5,
            parecido_fonte="pncp",
            parecido_id_na_fonte="velho/2026",
            metodo="vizinho",
            rotulos=1,
            calculado_em=AGORA,
        )
    )
    sessao.add(
        AvisoDiario(
            chave="k1",
            territorio_ibge="3556206",
            municipio="Valinhos",
            uf="SP",
            data_diario=AGORA.date(),
            linha="redes",
            termo="adutora",
            tipo="aviso_licitacao",
            orgao="SAAE",
            url_diario="https://data.queridodiario.ok.org.br/3556206/x.pdf",
            primeiro_visto_em=AGORA,
            visto_em=AGORA,
        )
    )
    sessao.flush()
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    assert sessao.scalar(text("SELECT current_user")) == "radar_api"

    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(
        criar_app(
            fabrica,
            config_filtro,
            relogio=lambda: AGORA,
            identidade_fixa=Identidade("sub-teste", "ana@exemplo.com"),
        )
    )

    # Permissão negada estoura no TestClient (raise_server_exceptions): nunca vira status.
    respostas = {
        nome: cliente.request(metodo, url, **argumentos)
        for nome, metodo, _, url, argumentos in CHAMADAS
    }

    status = {nome: r.status_code for nome, r in respostas.items()}
    assert all(s in (200, 201, 204) for s in status.values()), status
    assert sessao.scalar(text("SELECT current_user")) == "radar_api"
    assert respostas["historico"].json()["total"] >= 1
    assert len(respostas["avisos_diario"].json()["avisos"]) == 1
    assert respostas["contestaveis"].json()["analisado"] is True
    assert respostas["precos"].json()["referencias"]
    assert respostas["saude_ia"].json()["janelas"][1]["fontes"][0]["editais"] == 1
    sanepar = next(
        f for f in respostas["saude_coletas"].json()["fontes"] if f["fonte"] == "sanepar"
    )
    assert (sanepar["situacao"], sanepar["problema"]) == ("falhou", "outro")
    assert respostas["planilha"].json()["total_linhas"] == 2
    assert len(respostas["vai_sair"].json()["itens"]) == 1
    assert respostas["mercado"].json()["total"] == 2
    assert respostas["preferencias_put"].json()["prioridade"][0] == "local"
    assert respostas["agenda"].text.count("BEGIN:VEVENT") == 1
    [cartao] = respostas["quadro"].json()["etapas"][3]["editais"]
    assert (cartao["id_publico"], cartao["checklist_feitos"]) == (ID_PUB, 1)
    assert cartao["acompanhamento"]["motivo"] == "preco"
    assert [i["item"] for i in respostas["checklist"].json()["itens"]] == ["Garantia de proposta"]
    assert respostas["checklist"].json()["sugestoes"] == [
        {
            "campo": "capital_social_minimo",
            "exigido": "R$ 250.000,00",
            "texto": "Capital social mínimo: R$ 250.000,00",
        }
    ]
    assert [e["id_publico"] for e in respostas["lista_adiados"].json()["editais"]] == [ID_PUB]
    [anotacao] = respostas["anotacoes"].json()
    assert (anotacao["texto"], anotacao["por"], anotacao["minha"]) == (
        "Ligar para o órgão",
        "ana",
        True,
    )
    # O DELETE da anotação vem depois, com o id que o POST devolveu.
    apagada = cliente.delete(f"/api/anotacoes/{ID_PUB}/{anotacao['id']}")
    assert apagada.status_code == 204
    assert cliente.get(f"/api/anotacoes/{ID_PUB}").json() == []
    assert respostas["analise"].json()["contestacoes"] == []
    assert [c["campo"] for c in respostas["analise_contestada"].json()["contestacoes"]] == [
        "capital_social_minimo"
    ]
    assert respostas["agenda_edital"].text.count("BEGIN:VEVENT") == 1
    # Relógio parado: criadas no mesmo instante, saem pela ordem do nome.
    assert respostas["visoes"].json() == [
        {"nome": "Novos", "consulta": "novos=true"},
        {"nome": "Obras de SP", "consulta": "uf=SP&triagem=sem"},
    ]
    assert [v["nome"] for v in respostas["visoes_depois"].json()] == ["Obras de SP"]
    assert [c["id_pncp"] for c in respostas["contratos"].json()["contratos"]] == ["x-1/2026"]
    assert respostas["perfil_vazio"].json()["dados"] is None
    assert respostas["perfil"].json()["dados"]["capital_social"] == "900000"
    assert respostas["perfil"].json()["recalculo_pendente"] is True
    assert [a["por"] for a in respostas["perfil_historico"].json()] == ["ana", "ana"]
    assert respostas["perfil_pendencias"].json() == []
    assert respostas["preferencias"].json()["disponiveis"] == [
        "prazo",
        "aderencia",
        "valor",
        "local",
    ]


def test_papel_cobre_todas_as_rotas(config_filtro: Path) -> None:  # noqa: F811
    fabrica = cast(Callable[[], Session], lambda: None)
    app = criar_app(fabrica, config_filtro)

    rotas = {
        (metodo, r.path) for r in app.routes if isinstance(r, APIRoute) for metodo in r.methods
    }

    assert rotas == EXERCITADAS
