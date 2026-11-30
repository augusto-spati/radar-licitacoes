"""Rodada de resultados da Sanepar: quais detalhes ler, a leitura e a gravação das propostas.

O coletor de retrato (`radar.coleta.sanepar`) só lê as listas de Abertura e Julgamento: quando
a licitação vai para Concluído ela sai da lista, vira `encerrada` ("saiu da lista") e o
detalhe nunca mais é buscado. Esta rodada (semanal, e a carga histórica com `desde` antigo) lê,
nesta ordem e até `limite` detalhes:

1. editais do radar (fonte sanepar, `encerrada` ou `em_julgamento`, com linha de serviço) ainda
   sem leitura, ou lidos sem propostas (ou com erro) há mais de `DIAS_RELER` dias;
2. lidas com propostas e ainda sem contrato, até `DIAS_ESPERA_CONTRATO` dias depois da
   homologação (sem homologação: até um ano depois da publicação), lidas há mais de
   `DIAS_RELER` dias; no máximo `MAX_ESPERA_CONTRATO` por rodada;
3. encerradas da lista (`Situacao=Concluido`, um termo de objeto por vez, publicadas desde
   `desde`) com linha de serviço e nunca lidas. A varredura grava o checkpoint (termo e página)
   em `sanepar_varredura`: a carga histórica continua de onde parou, até `MAX_PAGINAS_BUSCA`
   páginas por termo e rodada. Termo já varrido até o `desde` só relê do começo (as novas);
4. lidas com contrato, homologadas (ou publicadas) nos últimos `MESES_CONTRATO_VIVO` meses e
   lidas há mais de `DIAS_RELER_CONTRATO` dias (o total e a vigência mudam com aditivo).

Erros: 403, 429 e falha de transporte param a rodada (é bloqueio ou site fora). Outro erro HTTP
numa página da lista para só aquele termo (o checkpoint fica onde estava); num detalhe, conta
como falha. Detalhe ilegível (layout, valor ambíguo) ou que não grava fica registrado em
`licitacao_sanepar.erro` e é pulado. Commit por licitação e por página: uma rodada interrompida
não perde o que já leu. `max_requisicoes` é o teto de GETs; `renovar` (a trava) é chamado antes
de cada GET e, se devolver False, a rodada para (`TravaPerdida`).
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from radar.coleta import ClienteEducado, ErroFonte
from radar.coleta.sanepar_resultados import (
    MAX_PAGINAS_BUSCA,
    TERMOS_BUSCA,
    ResultadoLido,
    ler_resultado,
    numero_do_id,
    pagina_encerradas,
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
    SaneparVarredura,
    gravar_licitacao_sanepar,
    licitacoes_lidas,
    registrar_erro_de_leitura,
)
from radar.precos import processo_de_saneamento

logger = logging.getLogger(__name__)

DIAS_RELER = 7
DIAS_ESPERA_CONTRATO = 120
DIAS_ESPERA_CONTRATO_SEM_HOMOLOGACAO = 365
MAX_ESPERA_CONTRATO = 15
DIAS_RELER_CONTRATO = 90
MESES_CONTRATO_VIVO = 36
_BLOQUEIO = (403, 429)

Lidas = dict[str, LicitacaoSanepar]


class TravaPerdida(Exception):
    """A trava da Sanepar venceu ou foi tomada: a rodada para antes do próximo GET."""


@dataclass
class ResumoResultados:
    lidas: int = 0
    com_propostas: int = 0
    propostas: int = 0
    contratos: int = 0
    falhas: int = 0  # detalhes que falharam (HTTP, ilegível, gravação)
    falhas_lista: int = 0  # páginas da lista com erro (o termo parou ali)
    requisicoes: int = 0
    teto_atingido: bool = False
    alvos: dict[str, int] = field(
        default_factory=lambda: {"radar": 0, "sem_contrato": 0, "lista": 0, "contrato": 0}
    )


def linhas_do_objeto(objeto: str, criterios: Criterios) -> list[str]:
    """Linhas do `filtro.toml` com algum termo no objeto (sem acento, mesma regra do TCE-PE)."""
    return [
        nome
        for nome, termos in criterios.linhas.items()
        if processo_de_saneamento({"objeto": objeto}, termos)
    ]


def _velha(lida: LicitacaoSanepar, agora: datetime, dias: int) -> bool:
    return lida.lido_em < agora - timedelta(days=dias)


def _alvos_do_radar(
    sessao: Session, criterios: Criterios, lidas: Lidas, agora: datetime
) -> list[tuple[str, str]]:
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
        if lida is None or (lida.propostas == 0 and _velha(lida, agora, DIAS_RELER)):
            alvos.append((id_na_fonte, objeto))
    return sorted(alvos)


def _alvos_sem_contrato(lidas: Lidas, agora: datetime) -> list[str]:
    hoje = agora.date()
    alvos = []
    for lida in lidas.values():
        if lida.propostas == 0 or lida.contratos > 0 or not _velha(lida, agora, DIAS_RELER):
            continue
        if lida.data_homologacao is not None:
            dentro = lida.data_homologacao >= hoje - timedelta(days=DIAS_ESPERA_CONTRATO)
        else:
            dentro = lida.data_publicacao is not None and lida.data_publicacao.date() >= hoje - (
                timedelta(days=DIAS_ESPERA_CONTRATO_SEM_HOMOLOGACAO)
            )
        if dentro:
            alvos.append(lida.id_na_fonte)
    return sorted(alvos, key=lambda i: lidas[i].lido_em)[:MAX_ESPERA_CONTRATO]


def _alvos_de_contrato(lidas: Lidas, agora: datetime) -> list[str]:
    vivo = agora.date() - timedelta(days=MESES_CONTRATO_VIVO * 30)

    def referencia(lida: LicitacaoSanepar) -> date | None:
        if lida.data_homologacao is not None:
            return lida.data_homologacao
        return None if lida.data_publicacao is None else lida.data_publicacao.date()

    return sorted(
        (
            lida.id_na_fonte
            for lida in lidas.values()
            if lida.contratos > 0
            and (ref := referencia(lida)) is not None
            and ref >= vivo
            and _velha(lida, agora, DIAS_RELER_CONTRATO)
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
                ordem=p.ordem,
                proponente=p.proponente,
                valor=p.valor,
                vencedora=p.vencedora,
                valor_estimado=p.valor_estimado,
                estimado_do_processo=p.estimado_do_processo,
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


class _Rodada:
    def __init__(
        self,
        sessao: Session,
        cliente: ClienteEducado,
        criterios: Criterios,
        agora: datetime,
        max_requisicoes: int | None,
        renovar: Callable[[], bool] | None,
        relogio: Callable[[], datetime],
    ) -> None:
        self.sessao = sessao
        self.cliente = cliente
        self.criterios = criterios
        self.agora = agora
        self.max_requisicoes = max_requisicoes
        self.renovar = renovar
        self.relogio = relogio
        self.resumo = ResumoResultados()
        self.lidas = licitacoes_lidas(sessao)
        self.feitos: set[str] = set()

    def pode_pedir(self) -> bool:
        if self.max_requisicoes is not None and self.resumo.requisicoes >= self.max_requisicoes:
            self.resumo.teto_atingido = True
            return False
        if self.renovar is not None and not self.renovar():
            raise TravaPerdida("trava da Sanepar perdida")
        self.resumo.requisicoes += 1
        return True

    def ler(self, id_na_fonte: str, objeto_reserva: str) -> bool:
        """Lê e grava um detalhe; False se o teto de requisições acabou."""
        numero = numero_do_id(id_na_fonte)
        assert numero is not None  # filtrado por quem chama
        if not self.pode_pedir():
            return False
        self.feitos.add(id_na_fonte)
        url = url_detalhe(numero)
        try:
            html = self.cliente.get(url).text
        except ErroFonte as erro:
            if erro.status is None or erro.status in _BLOQUEIO:
                raise
            self.resumo.falhas += 1
            logger.warning("resultado_sanepar_falhou", extra={"url": url, "status": erro.status})
            return True
        try:
            lido = ler_resultado(html, numero)
            linhas = linhas_do_objeto(lido.objeto or objeto_reserva, self.criterios)
            gravar_licitacao_sanepar(self.sessao, _nova(lido, linhas), self.relogio())
            self.sessao.commit()
        except (ErroFonte, IntegrityError, DataError) as erro:
            self.sessao.rollback()
            self.resumo.falhas += 1
            logger.warning(
                "resultado_sanepar_ilegivel",
                extra={"url": url, "erro": f"{type(erro).__name__}: {erro}"[:300]},
            )
            registrar_erro_de_leitura(
                self.sessao,
                id_na_fonte,
                numero,
                objeto_reserva,
                f"{type(erro).__name__}: {erro}",
                self.relogio(),
            )
            self.sessao.commit()
            return True
        self.resumo.lidas += 1
        self.resumo.com_propostas += int(bool(lido.propostas))
        self.resumo.propostas += len(lido.propostas)
        self.resumo.contratos += len(lido.contratos)
        logger.info(
            "resultado_sanepar_lido",
            extra={
                "id_na_fonte": id_na_fonte,
                "propostas": len(lido.propostas),
                "contratos": len(lido.contratos),
            },
        )
        return True

    def ler_varios(self, alvos: Sequence[tuple[str, str]], limite: int, chave: str) -> bool:
        """Lê os alvos ainda não feitos nesta rodada, até `limite` no total; False no teto."""
        for id_na_fonte, objeto in alvos:
            if len(self.feitos) >= limite:
                return True
            if id_na_fonte in self.feitos:
                continue
            self.resumo.alvos[chave] += 1
            if not self.ler(id_na_fonte, objeto):
                return False
        return True

    def _estado(self, termo: str, desde: date) -> SaneparVarredura:
        estado = self.sessao.get(SaneparVarredura, termo)
        if estado is None or desde < estado.desde:
            # Primeira vez, ou um `desde` mais antigo do que o já varrido: recomeça do topo.
            if estado is None:
                estado = SaneparVarredura(termo=termo, falhas=0)
                self.sessao.add(estado)
            estado.desde = desde
            estado.proxima_pagina = 0
            estado.concluida = False
            estado.erro = None
            estado.atualizada_em = self.relogio()
        return estado

    def varrer(self, termo: str, desde: date, limite: int) -> bool:
        """Varre um termo (com checkpoint) lendo as novas; False se o teto acabou."""
        estado = self._estado(termo, desde)
        incremental = estado.concluida  # já chegou ao `desde`: só as novas, do topo
        pagina = 0 if incremental else estado.proxima_pagina
        ate = desde if incremental else estado.desde
        for _ in range(MAX_PAGINAS_BUSCA):
            if len(self.feitos) >= limite:
                return True
            if not self.pode_pedir():
                return False
            try:
                lida = pagina_encerradas(self.cliente, termo, pagina, ate)
            except ErroFonte as erro:
                layout = erro.status is None and str(erro).startswith("layout")
                if erro.status in _BLOQUEIO or (erro.status is None and not layout):
                    raise
                self.resumo.falhas_lista += 1
                estado.falhas += 1
                estado.erro = str(erro)[:300]
                estado.atualizada_em = self.relogio()
                self.sessao.commit()
                logger.warning(
                    "varredura_sanepar_falhou",
                    extra={"termo": termo, "pagina": pagina, "status": erro.status},
                )
                return True  # o termo para aqui; o checkpoint fica nesta página
            novas = [
                (f"OE-{linha.numero}", linha.objeto)
                for linha in lida.linhas
                if f"OE-{linha.numero}" not in self.lidas
                and f"OE-{linha.numero}" not in self.feitos
                and numero_do_id(f"OE-{linha.numero}") is not None
                and linhas_do_objeto(linha.objeto, self.criterios)
            ]
            for id_na_fonte, objeto in novas:
                if len(self.feitos) >= limite:
                    # O limite acabou no meio da página: a próxima rodada volta a ela.
                    self._salvar(estado, pagina, False, incremental)
                    return True
                self.resumo.alvos["lista"] += 1
                if not self.ler(id_na_fonte, objeto):
                    self._salvar(estado, pagina, False, incremental)
                    return False
            if lida.fim:
                self._salvar(estado, 0, True, incremental)
                return True
            pagina += 1
            self._salvar(estado, pagina, False, incremental)
        logger.warning(
            "varredura_sanepar_teto",
            extra={"termo": termo, "pagina": pagina, "teto": MAX_PAGINAS_BUSCA},
        )
        return True

    def _salvar(
        self, estado: SaneparVarredura, pagina: int, concluida: bool, incremental: bool
    ) -> None:
        if not incremental:  # a varredura do topo não mexe no checkpoint da carga funda
            estado.proxima_pagina = pagina
            estado.concluida = concluida
        estado.falhas = 0
        estado.erro = None
        estado.atualizada_em = self.relogio()
        self.sessao.commit()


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
    renovar: Callable[[], bool] | None = None,
    relogio: Callable[[], datetime] | None = None,
) -> ResumoResultados:
    """Lê até `limite` detalhes (ver o docstring do módulo) e grava."""
    rodada = _Rodada(
        sessao, cliente, criterios, agora, max_requisicoes, renovar, relogio or (lambda: agora)
    )
    lidas = rodada.lidas
    # Os alvos saem antes de qualquer commit (que expira os objetos lidos).
    do_radar = _alvos_do_radar(sessao, criterios, lidas, agora)
    sem_contrato = [(i, lidas[i].objeto) for i in _alvos_sem_contrato(lidas, agora)]
    de_contrato = [(i, lidas[i].objeto) for i in _alvos_de_contrato(lidas, agora)]
    rodada.lidas = {i: lidas[i] for i in lidas}  # só as chaves importam daqui em diante
    sessao.commit()  # só leitura até aqui: nada aberto durante a rede
    if not rodada.ler_varios(do_radar, limite, "radar"):
        return rodada.resumo
    if not rodada.ler_varios(sem_contrato, limite, "sem_contrato"):
        return rodada.resumo
    for termo in termos:
        if len(rodada.feitos) >= limite:
            break
        if not rodada.varrer(termo, desde, limite):
            return rodada.resumo
    rodada.ler_varios(de_contrato, limite, "contrato")
    return rodada.resumo
