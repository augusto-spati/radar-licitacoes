"""O que mudou no edital: histórico gravado no upsert, relevância, detalhe falho e análise."""

import copy
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from test_api import AGORA, _registro, _SessaoEmprestada
from test_api import config_filtro as config_filtro  # noqa: F401 (fixture)
from test_multifonte import _normalizado

from radar.analise import AnaliseEdital
from radar.api.app import criar_app
from radar.coleta import PaginaColetada
from radar.coleta.sanepar import FonteSanepar
from radar.comum import Outbox
from radar.editais import reconciliar_retrato, registrar, registrar_normalizados
from radar.editais.modelos import Edital, EditalMudanca

CHAVE = ("sanepar", "OE-345/26")
T1 = datetime(2026, 11, 9, 10, tzinfo=UTC)
T2 = datetime(2026, 11, 10, 10, tzinfo=UTC)
T3 = datetime(2026, 11, 11, 10, tzinfo=UTC)
EDITAL = {"nome": "Edital.pdf", "id": "a1"}
ADENDO = {"nome": "Adendo 01 - resposta à impugnação.pdf", "id": "a2"}
DADOS = Path(__file__).resolve().parent.parent / "dados" / "fontes"
BASE = "https://www.sanepar.com.br"


def _mudancas(sessao: Session, fonte: str = "sanepar") -> list[tuple[str, str | None, str | None]]:
    linhas = sessao.execute(
        select(EditalMudanca.campo, EditalMudanca.valor_anterior, EditalMudanca.valor_novo)
        .where(EditalMudanca.fonte == fonte)
        .order_by(EditalMudanca.id)
    )
    return [(c, a, n) for c, a, n in linhas]


def _edital(sessao: Session, chave: tuple[str, str] = CHAVE) -> Edital:
    sessao.expire_all()
    edital = sessao.get(Edital, chave)
    assert edital is not None
    return edital


def _analise(sessao: Session, fonte: str, id_na_fonte: str) -> AnaliseEdital:
    analise = AnaliseEdital(
        fonte=fonte,
        id_na_fonte=id_na_fonte,
        modelo="m",
        versao_prompt="v",
        hash_documentos="h",
        veredito="apto",
        incompleta=False,
        exigencias={},
        comparacao={},
        trechos=1,
        trechos_invalidos=0,
        achados_descartados=0,
        truncado=False,
        tokens_entrada=0,
        tokens_saida=0,
        custo_usd=Decimal(0),
    )
    sessao.add(analise)
    sessao.flush()
    return analise


def _desatualizada(sessao: Session, analise: AnaliseEdital) -> datetime | None:
    sessao.refresh(analise)
    return analise.desatualizada_em


def _degradado(**campos: Any) -> dict[str, Any]:
    return _normalizado(**campos) | {"detalhe_ok": False, "anexos": []}


# --- primeira vez, igual, mudança --------------------------------------------------------


def test_primeira_insercao_nao_gera_mudanca(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    registrar(sessao, [_registro("novo/2026", "Conserto de vazamento")])

    assert _mudancas(sessao) == [] and _mudancas(sessao, "pncp") == []
    edital = _edital(sessao)
    assert edital.mudou_em is None and edital.anexos == [EDITAL]
    assert not edital.detalhe_ausente


def test_sem_mudanca_nao_grava(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    registrar_normalizados(sessao, [_normalizado()], agora=T2)

    assert _mudancas(sessao) == []


def test_nada_vai_para_a_outbox(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    registrar_normalizados(sessao, [_normalizado(encerramento="2026-12-22T09:00:00")], agora=T2)

    assert sessao.scalar(select(func.count()).select_from(Outbox)) == 0


def test_mudanca_de_data_acende_mudou_em_sem_desatualizar(sessao: Session) -> None:
    analise = _analise(sessao, *CHAVE)
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    registrar_normalizados(sessao, [_normalizado(encerramento="2026-12-22T09:00:00")], agora=T2)

    assert _mudancas(sessao) == [
        ("data_encerramento_proposta", "2026-12-10T09:00:00", "2026-12-22T09:00:00")
    ]
    assert _edital(sessao).mudou_em == T2
    # Só a data mudou, os anexos não: a análise continua valendo.
    assert _desatualizada(sessao, analise) is None


def test_documento_novo_grava_tipo_e_desatualiza_a_analise(sessao: Session) -> None:
    analise = _analise(sessao, *CHAVE)
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    registrar_normalizados(sessao, [_normalizado(anexos=[EDITAL, ADENDO])], agora=T2)

    tipos = sessao.execute(
        select(EditalMudanca.campo, EditalMudanca.valor_novo, EditalMudanca.tipo_documento)
    ).all()
    assert [tuple(t) for t in tipos] == [("documento_novo", ADENDO["nome"], "resposta")]
    assert _desatualizada(sessao, analise) == T2
    assert _edital(sessao).mudou_em == T2


def test_anexos_em_outra_ordem_nao_sao_mudanca(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado(anexos=[EDITAL, ADENDO])], agora=T1)
    registrar_normalizados(sessao, [_normalizado(anexos=[ADENDO, EDITAL])], agora=T2)

    assert _mudancas(sessao) == []


def test_situacao_so_muda_caixa_e_acento_nao_e_mudanca(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado() | {"situacao_original": "Em Análise"}], T1)
    registrar_normalizados(sessao, [_normalizado() | {"situacao_original": "em analise"}], T2)

    assert _mudancas(sessao) == []


def test_reprocessar_a_mesma_coleta_nao_duplica(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    mudado = _normalizado(encerramento="2026-12-22T09:00:00", anexos=[EDITAL, ADENDO])
    registrar_normalizados(sessao, [mudado], agora=T2)
    registrar_normalizados(sessao, [copy.deepcopy(mudado)], agora=T2 + timedelta(hours=1))

    assert len(_mudancas(sessao)) == 2


# --- PNCP ---------------------------------------------------------------------------------


def test_pncp_mais_novo_grava_e_reprocessar_nao_duplica(sessao: Session) -> None:
    registrar(sessao, [_registro("x/2026", "Conserto de vazamento")])
    analise = _analise(sessao, "pncp", "x/2026")
    adiado = _registro("x/2026", "Conserto de vazamento", encerramento="2026-12-20T10:00:00")
    adiado["dataAtualizacaoGlobal"] = "2026-11-28T08:00:00"
    registrar(sessao, [adiado], agora=T2)
    registrar(sessao, [copy.deepcopy(adiado)], agora=T2)  # a mesma página de novo

    assert _mudancas(sessao, "pncp") == [
        ("data_encerramento_proposta", "2026-12-11T10:00:00", "2026-12-20T10:00:00")
    ]
    assert _desatualizada(sessao, analise) == T2


def test_pncp_atualizado_sem_diferenca_nao_marca_a_analise(sessao: Session) -> None:
    registrar(sessao, [_registro("x/2026", "Conserto de vazamento")])
    analise = _analise(sessao, "pncp", "x/2026")
    so_data = _registro("x/2026", "Conserto de vazamento")
    so_data["dataAtualizacaoGlobal"] = "2026-11-28T08:00:00"
    registrar(sessao, [so_data], agora=T2)

    assert _mudancas(sessao, "pncp") == []
    assert _desatualizada(sessao, analise) is None


def test_pncp_valor_float_igual_ao_decimal_gravado_nao_e_mudanca(sessao: Session) -> None:
    registrar(sessao, [_registro("x/2026", "Conserto de vazamento", valor=1369661.52)])
    mesmo = _registro("x/2026", "Conserto de vazamento", valor=1369661.520)
    mesmo["dataAtualizacaoGlobal"] = "2026-11-28T08:00:00"
    registrar(sessao, [mesmo], agora=T2)
    outro = _registro("x/2026", "Conserto de vazamento", valor=1369700.0)
    outro["dataAtualizacaoGlobal"] = "2026-11-29T08:00:00"
    registrar(sessao, [outro], agora=T3)

    assert _mudancas(sessao, "pncp") == [("valor_estimado", "1369661.52", "1369700")]


# --- detalhe falho (C1, C2) ---------------------------------------------------------------


def _paginas_sanepar(com_detalhe: bool) -> list[PaginaColetada]:
    lista = (DADOS / "lista-oe-abertura-p1.html").read_text(encoding="utf-8")
    paginas = [PaginaColetada(f"{BASE}/licitacoes?Tipo=OE&Situacao=Abertura&page=0", "html", lista)]
    if com_detalhe:
        detalhe = (DADOS / "detalhe-345-26-vazamentos.html").read_text(encoding="utf-8")
        paginas.append(PaginaColetada(f"{BASE}/licitacao/detalhe/352/26", "html", detalhe))
    return paginas


def test_detalhe_que_falha_e_volta_nao_gera_mudanca(sessao: Session) -> None:
    """Caso da LE 345/26: propostas 09:30 no detalhe, abertura 10:30 na lista."""
    fonte = FonteSanepar()
    chave = ("sanepar", "OE-352/26")
    registrar_normalizados(sessao, fonte.extrair(_paginas_sanepar(True)), agora=T1)
    completo = _edital(sessao, chave)
    prazo, modalidade = completo.data_encerramento_proposta, completo.modalidade_nome
    assert prazo is not None and prazo.time().isoformat() == "09:30:00"

    registrar_normalizados(sessao, fonte.extrair(_paginas_sanepar(False)), agora=T2)
    durante = _edital(sessao, chave)
    assert (durante.data_encerramento_proposta, durante.modalidade_nome) == (prazo, modalidade)
    assert durante.anexos == completo.anexos

    registrar_normalizados(sessao, fonte.extrair(_paginas_sanepar(True)), agora=T3)

    assert _mudancas(sessao) == []
    assert _edital(sessao, chave).mudou_em is None


def test_primeiro_detalhe_bom_so_vira_referencia(sessao: Session) -> None:
    fonte = FonteSanepar()
    chave = ("sanepar", "OE-352/26")
    registrar_normalizados(sessao, fonte.extrair(_paginas_sanepar(False)), agora=T1)
    so_lista = _edital(sessao, chave)
    assert so_lista.anexos is None and so_lista.detalhe_ausente
    assert so_lista.data_encerramento_proposta is not None
    assert so_lista.data_encerramento_proposta.time().isoformat() == "10:30:00"

    registrar_normalizados(sessao, fonte.extrair(_paginas_sanepar(True)), agora=T2)

    assert _mudancas(sessao) == []
    referencia = _edital(sessao, chave)
    assert referencia.anexos and not referencia.detalhe_ausente
    assert referencia.mudou_em is None


def test_lista_vazia_de_detalhe_falho_nao_vira_documento_novo(sessao: Session) -> None:
    registrar_normalizados(sessao, [_degradado()], agora=T1)
    registrar_normalizados(sessao, [_normalizado(anexos=[EDITAL])], agora=T2)
    registrar_normalizados(sessao, [_normalizado(anexos=[EDITAL, ADENDO])], agora=T3)

    assert _mudancas(sessao) == [("documento_novo", None, ADENDO["nome"])]


def test_fechamento_por_fallback_nao_fecha_nem_grava(sessao: Session) -> None:
    """Caesb sem detalhe: a situação vira o selo do cartão, e o valor some."""
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    registrar_normalizados(
        sessao,
        [_degradado(situacao="encerrada") | {"situacao_original": "Finalizado"}],
        agora=T2,
    )

    edital = _edital(sessao)
    assert (edital.situacao_normalizada, edital.situacao_original) == ("aberta", "Abertura")
    assert _mudancas(sessao) == []
    assert edital.visto_em == T2


def test_fechado_pela_reconciliacao_volta_mesmo_com_detalhe_falho(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    reconciliar_retrato(sessao, "sanepar", {"OE-999/26"}, T2)
    registrar_normalizados(sessao, [_degradado()], agora=T3)

    edital = _edital(sessao)
    assert edital.situacao_normalizada == "aberta"
    assert _mudancas(sessao) == [
        ("situacao", "Abertura", "saiu da lista"),
        ("situacao", "saiu da lista", "Abertura"),
    ]
    # Reaberto é fora do ciclo: acende. O fechamento pela reconciliação, não.
    assert edital.mudou_em == T3


def test_anexos_nulos_de_antes_da_migracao_nao_viram_documento_novo(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    sessao.execute(update(Edital).values(anexos=None))
    # Igual ao gravado: só guarda a lista.
    registrar_normalizados(sessao, [_normalizado()], agora=T2)
    assert _edital(sessao).anexos == [EDITAL]

    sessao.execute(update(Edital).values(anexos=None, hash_conteudo=None))
    registrar_normalizados(sessao, [_normalizado(anexos=[EDITAL, ADENDO])], agora=T2)
    assert _mudancas(sessao) == []
    terceiro = {"nome": "Errata.pdf", "id": "a3"}
    registrar_normalizados(sessao, [_normalizado(anexos=[EDITAL, ADENDO, terceiro])], agora=T2)
    assert _mudancas(sessao) == [("documento_novo", None, "Errata.pdf")]


# --- relevância (ciclo de vida e reconciliação) --------------------------------------------


def test_ciclo_normal_fica_no_historico_sem_acender(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    julgamento = _normalizado(situacao="em_julgamento") | {"situacao_original": "Julgamento"}
    registrar_normalizados(sessao, [julgamento], agora=T2)
    reconciliar_retrato(sessao, "sanepar", {"OE-999/26"}, T3)

    relevantes = sessao.scalars(select(EditalMudanca.relevante).order_by(EditalMudanca.id)).all()
    assert _mudancas(sessao) == [
        ("situacao", "Abertura", "Julgamento"),
        ("situacao", "Julgamento", "saiu da lista"),
    ]
    assert relevantes == [False, False]
    assert _edital(sessao).mudou_em is None


def test_situacao_anormal_acende(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    suspensa = _normalizado(situacao="outra") | {"situacao_original": "Suspensa"}
    registrar_normalizados(sessao, [suspensa], agora=T2)

    assert _mudancas(sessao) == [("situacao", "Abertura", "Suspensa")]
    assert _edital(sessao).mudou_em == T2


def test_reconciliacao_grava_sem_acender(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    reconciliar_retrato(sessao, "sanepar", {"OE-999/26"}, T2)

    origem = sessao.scalars(select(EditalMudanca.origem)).all()
    assert _mudancas(sessao) == [("situacao", "Abertura", "saiu da lista")]
    assert origem == ["reconciliacao"]
    assert _edital(sessao).mudou_em is None


# --- API ----------------------------------------------------------------------------------


def test_api_detalhe_traz_mudancas_e_lista_mudou_em(
    sessao: Session,
    config_filtro: Path,  # noqa: F811
) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    registrar_normalizados(
        sessao,
        [_normalizado(encerramento="2026-12-22T09:00:00", anexos=[EDITAL, ADENDO])],
        agora=T2,
    )
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, config_filtro, relogio=lambda: AGORA))

    lista: list[dict[str, Any]] = cliente.get("/api/editais").json()["editais"]
    detalhe = cliente.get("/api/editais/sanepar~OE-345/26").json()

    (item,) = [e for e in lista if e["id_publico"] == "sanepar~OE-345/26"]
    assert datetime.fromisoformat(item["mudou_em"]) == T2
    assert [(m["campo"], m["valor_novo"], m["tipo_documento"]) for m in detalhe["mudancas"]] == [
        ("data_encerramento_proposta", "2026-12-22T09:00:00", None),
        ("documento_novo", ADENDO["nome"], "resposta"),
    ]
    assert detalhe["mudancas"][0]["origem"] == "coleta"
    assert detalhe["mudancas"][0]["relevante"] is True
    assert detalhe["mudancas"][0]["momento"].endswith("-03:00")
