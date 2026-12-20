"""Saúde das coletas: uma linha por fonte, para a tela que mostra se o dado está em dia.

Lê só `coleta_janela`, `coleta_retrato` e `pagina_bruta`, sem tabela nova. Do que aconteceu sai
a **categoria** do problema (`problema`), nunca o texto do erro: ele traz o endereço da fonte e,
às vezes, um pedaço da página dela.

- `dados_de`: o dado mais novo que já chegou a edital (o mesmo `mais_novo` do frescor).
- `situacao`: `sem_leitura` (a fonte nunca teve rodada), `falhou` (a última leitura terminada
  falhou), `atrasada` (dado com mais de `LIMITE_ATRASO_H`, ou nenhum) ou `em_dia`. A falha vem
  antes do atraso: ela é a causa e é o que a tela explica. A faixa do painel
  (`falhas_de_coleta`) olha primeiro o atraso; a fonte que aparece lá aparece aqui, só o rótulo
  pode ser outro.
- `ultima_execucao` e `ultimo_status`: a rodada mais recente, inclusive a que ainda está em
  andamento. A situação e o problema vêm sempre da última **terminada**.
- `registros`: os da última rodada, só quando ela concluiu. No PNCP a rodada é uma janela (um
  dia e uma modalidade), não o total do dia.
- `pendentes`: o que foi coletado e ainda não chegou a edital. No PNCP, páginas sem processar
  mais janelas paradas (em andamento, sem lease e sem página nova há `JANELA_PARADA_H`); nas
  fontes de retrato, retratos concluídos que o consumidor ainda não gravou.

As linhas de `coleta_retrato` e de `coleta_janela` nunca são apagadas (as limpezas tiram só
páginas brutas já processadas), então a última rodada de cada fonte está sempre lá.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from radar.coleta.frescor import FONTE_PNCP, LIMITE_ATRASO_H, mais_novo
from radar.coleta.janelas import janelas_paradas
from radar.coleta.modelos import ColetaJanela, ColetaRetrato, PaginaBruta
from radar.coleta.retratos import ultimo_retrato

JANELA_PARADA_H = 6.0  # o mesmo corte do `radar status`

SituacaoColeta = Literal["em_dia", "atrasada", "falhou", "sem_leitura"]
StatusExecucao = Literal["concluida", "falha", "em_andamento"]
ProblemaColeta = Literal["conexao", "resposta_invalida", "tempo_esgotado", "outro"]

_ENDERECO = re.compile(r"https?://\S+")
_RESPOSTA_HTTP = re.compile(r"HTTP \d{3}\b")
_TEMPO_ESGOTADO = ("timeout", "timed out")
_CONEXAO = ("connect", "ssl", "dns")
_RESPOSTA_INVALIDA = ("json", "html", "parse", "keyerror")


@dataclass(frozen=True)
class SaudeFonte:
    """A saúde da coleta de uma fonte. `problema` só vem com `situacao == "falhou"`."""

    fonte: str
    situacao: SituacaoColeta
    dados_de: datetime | None
    ultima_execucao: datetime | None
    ultimo_status: StatusExecucao | None
    problema: ProblemaColeta | None
    registros: int | None
    pendentes: int


@dataclass(frozen=True)
class _Terminada:
    """A última rodada terminada da fonte (concluída ou em falha)."""

    falhou: bool
    quando: datetime | None
    registros: int
    erro: str | None


def _classificar_problema(erro: str | None) -> ProblemaColeta:
    """A categoria do erro gravado, por palavra-chave; sem erro ou sem palavra, `outro`.

    O endereço sai antes (um `.html` ou `/connect` na URL não decide nada) e resposta de erro
    da fonte ("HTTP 502: ...") é sempre `outro`: o que vem depois do status é texto da página.
    """
    texto = _ENDERECO.sub("", erro or "")
    if _RESPOSTA_HTTP.match(texto):
        return "outro"
    texto = texto.lower()
    if any(palavra in texto for palavra in _TEMPO_ESGOTADO):
        return "tempo_esgotado"
    if any(palavra in texto for palavra in _CONEXAO):
        return "conexao"
    if any(palavra in texto for palavra in _RESPOSTA_INVALIDA):
        return "resposta_invalida"
    return "outro"


def _terminada_pncp(sessao: Session) -> _Terminada | None:
    # A mesma "última leitura" de `frescor._ultima_leitura_falhou`.
    quando = func.coalesce(ColetaJanela.concluida_em, ColetaJanela.iniciada_em)
    linha = sessao.execute(
        select(ColetaJanela.status, quando, ColetaJanela.registros, ColetaJanela.erro)
        .where(
            ColetaJanela.endpoint == "atualizacao",
            ColetaJanela.status.in_(("concluida", "falha")),
        )
        .order_by(desc(quando), desc(ColetaJanela.id))
        .limit(1)
    ).first()
    if linha is None:
        return None
    status, quando_lido, registros, erro = linha
    return _Terminada(status == "falha", quando_lido, registros, erro)


def _terminada_retrato(sessao: Session, fonte: str) -> _Terminada | None:
    retrato = ultimo_retrato(sessao, fonte)
    if retrato is None:
        return None
    return _Terminada(
        retrato.status == "falha", retrato.iniciado_em, retrato.registros, retrato.erro
    )


def _em_andamento_pncp(sessao: Session) -> datetime | None:
    return sessao.scalar(
        select(func.max(ColetaJanela.iniciada_em)).where(
            ColetaJanela.endpoint == "atualizacao", ColetaJanela.status == "em_andamento"
        )
    )


def _em_andamento_retrato(sessao: Session, fonte: str) -> datetime | None:
    return sessao.scalar(
        select(func.max(ColetaRetrato.iniciado_em)).where(
            ColetaRetrato.fonte == fonte, ColetaRetrato.status == "em_andamento"
        )
    )


def _pendentes_pncp(sessao: Session, agora: datetime) -> int:
    paginas = sessao.scalar(
        select(func.count())
        .select_from(PaginaBruta)
        .where(PaginaBruta.janela_id.is_not(None), PaginaBruta.processada_em.is_(None))
    )
    paradas = janelas_paradas(sessao, agora - timedelta(hours=JANELA_PARADA_H))
    return int(paginas or 0) + len(paradas)


def _pendentes_retrato(sessao: Session, fonte: str) -> int:
    quantos = sessao.scalar(
        select(func.count())
        .select_from(ColetaRetrato)
        .where(
            ColetaRetrato.fonte == fonte,
            ColetaRetrato.status == "concluido",
            ColetaRetrato.processado_em.is_(None),
        )
    )
    return int(quantos or 0)


def _situacao(
    terminada: _Terminada | None,
    em_andamento: datetime | None,
    dados_de: datetime | None,
    agora: datetime,
) -> SituacaoColeta:
    if terminada is None and em_andamento is None:
        return "sem_leitura"
    if terminada is not None and terminada.falhou:
        return "falhou"
    if dados_de is None or (agora - dados_de).total_seconds() > LIMITE_ATRASO_H * 3600:
        return "atrasada"
    return "em_dia"


def _saude(sessao: Session, agora: datetime, fonte: str) -> SaudeFonte:
    if fonte == FONTE_PNCP:
        terminada = _terminada_pncp(sessao)
        em_andamento = _em_andamento_pncp(sessao)
        pendentes = _pendentes_pncp(sessao, agora)
    else:
        terminada = _terminada_retrato(sessao, fonte)
        em_andamento = _em_andamento_retrato(sessao, fonte)
        pendentes = _pendentes_retrato(sessao, fonte)
    dados_de = mais_novo(sessao, fonte)
    situacao = _situacao(terminada, em_andamento, dados_de, agora)

    ultima_execucao: datetime | None = None
    ultimo_status: StatusExecucao | None = None
    registros: int | None = None
    rodando = em_andamento is not None and (
        terminada is None or terminada.quando is None or em_andamento > terminada.quando
    )
    if rodando:
        ultima_execucao, ultimo_status = em_andamento, "em_andamento"
    elif terminada is not None:
        ultima_execucao = terminada.quando
        ultimo_status = "falha" if terminada.falhou else "concluida"
        registros = None if terminada.falhou else terminada.registros
    return SaudeFonte(
        fonte=fonte,
        situacao=situacao,
        dados_de=dados_de,
        ultima_execucao=ultima_execucao,
        ultimo_status=ultimo_status,
        problema=_classificar_problema(terminada.erro)
        if terminada is not None and terminada.falhou
        else None,
        registros=registros,
        pendentes=pendentes,
    )


def saude_das_coletas(sessao: Session, agora: datetime, fontes: Iterable[str]) -> list[SaudeFonte]:
    """A saúde de cada fonte (`pncp` ou o nome de uma fonte de retrato), na ordem de `fontes`.

    Toda fonte pedida volta, inclusive a que nunca rodou (`sem_leitura`). Só leitura.
    """
    return [_saude(sessao, agora, fonte) for fonte in fontes]
