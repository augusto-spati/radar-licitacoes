"""Rodada de resultados da Sanepar: quais detalhes ler, a leitura e a gravação das propostas.

O coletor de retrato (`radar.coleta.sanepar`) só lê as listas de Abertura e Julgamento: quando
a licitação vai para Concluído ela sai da lista, vira `encerrada` ("saiu da lista") e o
detalhe nunca mais é buscado. Esta rodada (semanal, e a carga histórica com `desde` antigo)
escolhe, nesta ordem, até `limite` detalhes:

1. editais do radar (fonte sanepar, `encerrada` ou `em_julgamento`, com linha de serviço) ainda
   sem leitura, ou lidos sem propostas há mais de `DIAS_RELER_SEM_PROPOSTA` dias;
2. encerradas da lista (`Situacao=Concluido`, um termo de objeto por vez, publicadas desde
   `desde`) com linha de serviço e nunca lidas;
3. lidas com contrato, homologadas nos últimos `MESES_CONTRATO_VIVO` meses e lidas há mais de
   `DIAS_RELER_CONTRATO` dias (o total e a vigência mudam com aditivo).

A lista só é percorrida enquanto falta alvo para o limite. 403, 429 e falha de transporte param
a rodada (é bloqueio ou site fora); outro erro HTTP ou layout ilegível num detalhe só conta como
falha. Commit por licitação: uma rodada interrompida não perde o que já leu.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from radar.coleta import ClienteEducado, ErroFonte
from radar.coleta.sanepar_resultados import (
    TERMOS_BUSCA,
    ResultadoLido,
    ler_resultado,
    listar_encerradas,
    numero_do_id,
    url_detalhe,
)
from radar.editais import Criterios
from radar.editais.modelos import Edital
from radar.editais.propostas import (
    FONTE_SANEPAR,
    ContratoNovo,
    LicitacaoNova,
    LicitacaoSanepar,
    PropostaNova,
    gravar_licitacao_sanepar,
    licitacoes_lidas,
)
from radar.precos import processo_de_saneamento

logger = logging.getLogger(__name__)

DIAS_RELER_SEM_PROPOSTA = 7
DIAS_RELER_CONTRATO = 90
MESES_CONTRATO_VIVO = 36
_BLOQUEIO = (403, 429)


@dataclass
class ResumoResultados:
    lidas: int = 0
    com_propostas: int = 0
    propostas: int = 0
    contratos: int = 0
    falhas: int = 0
    requisicoes: int = 0
    alvos: dict[str, int] = field(default_factory=lambda: {"radar": 0, "lista": 0, "contrato": 0})


def linhas_do_objeto(objeto: str, criterios: Criterios) -> list[str]:
    """Linhas do `filtro.toml` com algum termo no objeto (sem acento, mesma regra do TCE-PE)."""
    return [
        nome
        for nome, termos in criterios.linhas.items()
        if processo_de_saneamento({"objeto": objeto}, termos)
    ]


def _alvos_do_radar(
    sessao: Session, criterios: Criterios, lidas: dict[str, LicitacaoSanepar], agora: datetime
) -> list[str]:
    editais = sessao.execute(
        select(Edital.id_na_fonte, Edital.objeto).where(
            Edital.fonte == FONTE_SANEPAR,
            Edital.situacao_normalizada.in_(("encerrada", "em_julgamento")),
        )
    ).all()
    alvos = []
    for id_na_fonte, objeto in editais:
        if numero_do_id(id_na_fonte) is None or not linhas_do_objeto(objeto, criterios):
            continue
        lida = lidas.get(id_na_fonte)
        if lida is None or (
            lida.propostas == 0 and lida.lido_em < agora - timedelta(days=DIAS_RELER_SEM_PROPOSTA)
        ):
            alvos.append(id_na_fonte)
    return sorted(alvos)


def _alvos_de_contrato(lidas: dict[str, LicitacaoSanepar], agora: datetime) -> list[str]:
    vivo = agora.date() - timedelta(days=MESES_CONTRATO_VIVO * 30)
    velho = agora - timedelta(days=DIAS_RELER_CONTRATO)
    return sorted(
        (
            lida.id_na_fonte
            for lida in lidas.values()
            if lida.contratos > 0
            and lida.data_homologacao is not None
            and lida.data_homologacao >= vivo
            and lida.lido_em < velho
        ),
        key=lambda i: lidas[i].lido_em,
    )


def _nova(lido: ResultadoLido, linhas: list[str]) -> LicitacaoNova:
    return LicitacaoNova(
        id_na_fonte=lido.id_na_fonte,
        numero=lido.numero,
        objeto=lido.objeto,
        modalidade=lido.modalidade or None,
        situacao=lido.situacao,
        linhas=linhas,
        valor_maximo=lido.valor_maximo,
        data_publicacao=lido.data_publicacao,
        data_homologacao=lido.data_homologacao,
        propostas=[
            PropostaNova(
                lote=p.lote,
                posicao=p.posicao,
                ordem=p.ordem,
                proponente=p.proponente,
                valor=p.valor,
                situacao=p.situacao,
                valor_estimado=p.valor_estimado,
            )
            for p in lido.propostas
        ],
        contratos=[
            ContratoNovo(
                numero=c.numero,
                contratada=c.contratada,
                vigencia_fim=c.vigencia_fim,
                valor_total=c.valor_total,
                arquivo=c.arquivo,
            )
            for c in lido.contratos
        ],
    )


def rodar_resultados_sanepar(
    sessao: Session,
    cliente: ClienteEducado,
    criterios: Criterios,
    *,
    desde: date,
    limite: int,
    agora: datetime,
    termos: Sequence[str] = TERMOS_BUSCA,
    max_requisicoes: int | None = None,
    relogio: Callable[[], datetime] | None = None,
) -> ResumoResultados:
    """Lê até `limite` detalhes (ver o docstring do módulo) e grava. Commit por licitação.

    `max_requisicoes` é o teto de GETs da rodada inteira (listas e detalhes), para o teste real.
    """
    resumo = ResumoResultados()
    lidas = licitacoes_lidas(sessao)

    def pode_pedir() -> bool:
        if max_requisicoes is not None and resumo.requisicoes >= max_requisicoes:
            return False
        resumo.requisicoes += 1
        return True

    alvos: dict[str, str] = {}  # id_na_fonte → objeto da lista (reserva para as linhas)
    for id_na_fonte in _alvos_do_radar(sessao, criterios, lidas, agora)[:limite]:
        alvos[id_na_fonte] = ""
        resumo.alvos["radar"] += 1
    for termo in termos:
        if len(alvos) >= limite:
            break
        for linha in listar_encerradas(cliente, termo, desde, ao_pedir=pode_pedir):
            id_na_fonte = f"OE-{linha.numero}"
            if id_na_fonte in alvos or id_na_fonte in lidas:
                continue
            if numero_do_id(id_na_fonte) is None or not linhas_do_objeto(linha.objeto, criterios):
                continue
            alvos[id_na_fonte] = linha.objeto
            resumo.alvos["lista"] += 1
            if len(alvos) >= limite:
                break
    for id_na_fonte in _alvos_de_contrato(lidas, agora):
        if len(alvos) >= limite:
            break
        if id_na_fonte not in alvos:
            alvos[id_na_fonte] = lidas[id_na_fonte].objeto
            resumo.alvos["contrato"] += 1

    for id_na_fonte, objeto_lista in alvos.items():
        numero = numero_do_id(id_na_fonte)
        assert numero is not None  # filtrado acima
        if not pode_pedir():
            break
        url = url_detalhe(numero)
        try:
            html = cliente.get(url).text
        except ErroFonte as erro:
            if erro.status is None or erro.status in _BLOQUEIO:
                raise
            resumo.falhas += 1
            logger.warning("resultado_sanepar_falhou", extra={"url": url, "status": erro.status})
            continue
        try:
            lido = ler_resultado(html, numero)
        except ErroFonte:
            resumo.falhas += 1
            logger.warning("resultado_sanepar_ilegivel", extra={"url": url})
            continue
        linhas = linhas_do_objeto(lido.objeto or objeto_lista, criterios)
        gravar_licitacao_sanepar(sessao, _nova(lido, linhas), (relogio or (lambda: agora))())
        sessao.commit()
        resumo.lidas += 1
        resumo.com_propostas += int(bool(lido.propostas))
        resumo.propostas += len(lido.propostas)
        resumo.contratos += len(lido.contratos)
        logger.info(
            "resultado_sanepar_lido",
            extra={
                "id_na_fonte": id_na_fonte,
                "propostas": len(lido.propostas),
                "contratos": len(lido.contratos),
            },
        )
    return resumo
