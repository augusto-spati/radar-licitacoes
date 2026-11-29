from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from radar.coleta import ClienteEducado, FonteCaesb, executar_retrato, paginas_do_retrato
from radar.coleta.modelos import PaginaBruta
from radar.editais import registrar_normalizados
from radar.editais.modelos import Edital

DADOS = Path(__file__).resolve().parent.parent / "dados" / "fontes"
LISTA = {n: (DADOS / f"caesb-lista-p{n}.html").read_text(encoding="utf-8") for n in (1, 2, 3, 4)}
DETALHE = (DADOS / "caesb-detalhe-524461.html").read_text(encoding="utf-8")
AGORA = datetime(2026, 11, 29, 9, tzinfo=UTC)


def _portal(requisicao: httpx.Request) -> httpx.Response:
    if requisicao.url.path == "/processos":
        return httpx.Response(200, text=LISTA.get(int(requisicao.url.params["pagina"]), LISTA[4]))
    return httpx.Response(200, text=DETALHE.replace("524461", requisicao.url.path.rsplit("-")[-1]))


def test_retrato_grava_detalhe_reduzido_e_registra_sem_mudanca_na_segunda(
    sessao: Session,
) -> None:
    fonte = FonteCaesb()
    cliente = ClienteEducado(
        httpx.Client(transport=httpx.MockTransport(_portal)), dormir=lambda _s: None
    )
    with cliente:
        resumo = executar_retrato(sessao, fonte, cliente, AGORA)

    assert (resumo.status, resumo.registros) == ("concluido", 14)
    assert resumo.retrato_id is not None
    formatos = sessao.scalars(
        select(PaginaBruta.formato).where(PaginaBruta.retrato_id == resumo.retrato_id)
    ).all()
    assert sorted(formatos) == ["html"] * 3 + ["json"] * 15  # com a lista aceita

    normalizados = fonte.extrair(paginas_do_retrato(sessao, resumo.retrato_id))
    primeiro = registrar_normalizados(sessao, normalizados)
    segundo = registrar_normalizados(sessao, normalizados)

    assert (primeiro.inseridos, primeiro.invalidos) == (14, 0)
    assert (segundo.atualizados, segundo.ignorados) == (0, 14)
    edital = sessao.scalars(
        select(Edital).where(Edital.fonte == "caesb", Edital.id_na_fonte == "CAESB-524461")
    ).one()
    assert edital.situacao_normalizada == "aberta"
    assert (edital.uf, edital.municipio, edital.orgao_cnpj) == ("DF", "Brasília", "00082024000137")
    assert edital.valor_estimado is None
    assert edital.data_encerramento_proposta == datetime(2026, 12, 11, 8, 59)
    assert edital.bruto["detalhe"]["orcamento_sigiloso"] is True
