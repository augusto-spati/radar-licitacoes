"""O que mudou no edital: histórico gravado no upsert, evento na outbox e análise desatualizada."""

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
from radar.comum import Outbox, limpar_outbox, pendencias_outbox, publicar_outbox
from radar.comum.fila import Mensagem, ResultadoEnvio
from radar.editais import reconciliar_retrato, registrar, registrar_normalizados
from radar.editais.modelos import Edital, EditalMudanca

CHAVE = ("sanepar", "OE-345/26")
T1 = datetime(2026, 11, 9, 10, tzinfo=UTC)
T2 = datetime(2026, 11, 10, 10, tzinfo=UTC)
EDITAL = {"nome": "Edital.pdf", "id": "a1"}
ADENDO = {"nome": "Adendo 01 - resposta à impugnação.pdf", "id": "a2"}


def _mudancas(sessao: Session, fonte: str = "sanepar") -> list[tuple[str, str | None, str | None]]:
    linhas = sessao.execute(
        select(EditalMudanca.campo, EditalMudanca.valor_anterior, EditalMudanca.valor_novo)
        .where(EditalMudanca.fonte == fonte)
        .order_by(EditalMudanca.id)
    )
    return [tuple(linha) for linha in linhas]  # type: ignore[misc]


def _eventos(sessao: Session) -> int:
    return int(
        sessao.scalar(select(func.count()).select_from(Outbox).where(Outbox.tipo == "edital_mudou"))
        or 0
    )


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


def test_primeira_insercao_nao_gera_mudanca(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    registrar(sessao, [_registro("novo/2026", "Conserto de vazamento")])

    assert _mudancas(sessao) == [] and _mudancas(sessao, "pncp") == []
    assert _eventos(sessao) == 0
    edital = sessao.get(Edital, CHAVE)
    assert edital is not None and edital.mudou_em is None
    assert edital.anexos == [EDITAL]


def test_sem_mudanca_nao_grava(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    registrar_normalizados(sessao, [_normalizado()], agora=T2)

    assert _mudancas(sessao) == []
    assert _eventos(sessao) == 0


def test_mudanca_de_data_grava_historico_mudou_em_e_evento(sessao: Session) -> None:
    analise = _analise(sessao, *CHAVE)
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    registrar_normalizados(sessao, [_normalizado(encerramento="2026-12-22T09:00:00")], agora=T2)

    assert _mudancas(sessao) == [
        ("data_encerramento_proposta", "2026-12-10T09:00:00", "2026-12-22T09:00:00")
    ]
    sessao.expire_all()
    edital = sessao.get(Edital, CHAVE)
    assert edital is not None and edital.mudou_em == T2
    assert _eventos(sessao) == 1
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


def test_reprocessar_a_mesma_coleta_nao_duplica(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    mudado = _normalizado(encerramento="2026-12-22T09:00:00", anexos=[EDITAL, ADENDO])
    registrar_normalizados(sessao, [mudado], agora=T2)
    registrar_normalizados(sessao, [copy.deepcopy(mudado)], agora=T2 + timedelta(hours=1))

    assert len(_mudancas(sessao)) == 2
    assert _eventos(sessao) == 1


def test_pncp_mais_novo_grava_e_reprocessar_nao_duplica(sessao: Session) -> None:
    original = _registro("x/2026", "Conserto de vazamento")
    registrar(sessao, [original])
    analise = _analise(sessao, "pncp", "x/2026")
    adiado = _registro("x/2026", "Conserto de vazamento", encerramento="2026-12-20T10:00:00")
    adiado["dataAtualizacaoGlobal"] = "2026-11-28T08:00:00"
    registrar(sessao, [adiado], agora=T2)
    registrar(sessao, [copy.deepcopy(adiado)], agora=T2)  # a mesma página de novo

    assert _mudancas(sessao, "pncp") == [
        ("data_encerramento_proposta", "2026-12-11T10:00:00", "2026-12-20T10:00:00")
    ]
    # O PNCP não lista os arquivos: atualização marca a análise (a rodada confere o hash).
    assert _desatualizada(sessao, analise) == T2


def test_anexos_nulos_de_antes_da_migracao_nao_viram_documento_novo(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    sessao.execute(update(Edital).values(anexos=None))
    # Igual ao gravado: só guarda a lista.
    registrar_normalizados(sessao, [_normalizado()], agora=T2)
    sessao.expire_all()
    assert sessao.get(Edital, CHAVE).anexos == [EDITAL]  # type: ignore[union-attr]

    sessao.execute(update(Edital).values(anexos=None, hash_conteudo=None))
    registrar_normalizados(sessao, [_normalizado(anexos=[EDITAL, ADENDO])], agora=T2)
    assert _mudancas(sessao) == []
    # A partir daqui compara: o próximo anexo é percebido.
    terceiro = {"nome": "Errata.pdf", "id": "a3"}
    registrar_normalizados(sessao, [_normalizado(anexos=[EDITAL, ADENDO, terceiro])], agora=T2)
    assert _mudancas(sessao) == [("documento_novo", None, "Errata.pdf")]


def test_detalhe_que_falhou_mantem_os_anexos(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    registrar_normalizados(sessao, [_normalizado(anexos=[])], agora=T2)
    registrar_normalizados(sessao, [_normalizado()], agora=T2)

    assert _mudancas(sessao) == []
    sessao.expire_all()
    assert sessao.get(Edital, CHAVE).anexos == [EDITAL]  # type: ignore[union-attr]


def test_reconciliacao_grava_a_situacao(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    reconciliar_retrato(sessao, "sanepar", {"OE-999/26"}, T2)

    origem = sessao.scalars(select(EditalMudanca.origem)).all()
    assert _mudancas(sessao) == [("situacao", "Abertura", "saiu da lista")]
    assert origem == ["reconciliacao"]


class _FilaQueAceita:
    def __init__(self) -> None:
        self.tipos: list[str] = []

    def enviar_lote(self, mensagens: list[Mensagem]) -> ResultadoEnvio:
        self.tipos += [m.tipo for m in mensagens]
        return ResultadoEnvio(aceitas={m.outbox_id for m in mensagens}, recusadas={})


def test_evento_fica_na_outbox_fora_do_relay_e_das_pendencias(sessao: Session) -> None:
    registrar_normalizados(sessao, [_normalizado()], agora=T1)
    registrar_normalizados(sessao, [_normalizado(encerramento="2026-12-22T09:00:00")], agora=T2)
    sessao.execute(update(Outbox).values(criada_em=T2))
    fila = _FilaQueAceita()

    publicar_outbox(sessao, fila)

    assert "edital_mudou" not in fila.tipos
    assert pendencias_outbox(sessao)[0] == 0
    assert limpar_outbox(sessao, T2 + timedelta(days=8)) >= 1
    assert _eventos(sessao) == 0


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
    assert detalhe["mudancas"][0]["momento"].endswith("-03:00")
