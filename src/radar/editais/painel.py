"""Separação do painel (home) em cinco seções: função pura sobre a base dos abertos."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from radar.editais.filtro import (
    DIAS_DECIDIR,
    DIAS_NOVO,
    DIAS_RETA_FINAL,
    FUSO,
    EditalResumo,
    fora_da_fila,
    limite_encerra_em,
)

LIMITE_SECAO = 30
LIMITE_NAO_VAMOS = 5

ChaveSecao = Literal["reta_final", "decidir", "acompanhando", "mais_adiante", "nao_vamos"]


@dataclass(frozen=True)
class Secao:
    chave: ChaveSecao
    total: int
    editais: list[EditalResumo]


@dataclass(frozen=True)
class Painel:
    secoes: list[Secao]
    reta_final: int
    decidir: int
    novos: int
    abertos: int


def dias_ate_encerrar(encerramento: datetime, agora: datetime) -> int:
    """Dias de calendário de Brasília até o encerramento (sem fuso); 0 = hoje."""
    return (encerramento.date() - agora.astimezone(FUSO).date()).days


def eh_novo(primeiro_visto_em: datetime | None, agora: datetime) -> bool:
    return primeiro_visto_em is not None and primeiro_visto_em >= agora - timedelta(days=DIAS_NOVO)


def separar_painel(
    editais: list[EditalResumo],
    agora: datetime,
    considerar_veredito: bool,
    limite_secao: int = LIMITE_SECAO,
) -> Painel:
    """Divide a base dos abertos (na ordem da prioridade) nas cinco seções do painel.

    As janelas são as do recorte `encerra_em_dias` da Lista (`limite_encerra_em`), para o
    contador e a Lista filtrada darem o mesmo número. Cada edital cai numa seção só; o triado
    nunca vai para Decidir/Mais adiante, e "Não vamos" só aparece na última seção. Cada seção
    mantém a ordem da entrada; os "Não vamos" recentes seguem por `alterado_em`.

    O edital adiado ("ver depois") que está fora da fila (`fora_da_fila`) não entra em Decidir,
    em Mais adiante nem em `novos`, como não entra na Lista com `triagem=sem`; continua contado
    em `abertos` (a Lista sem recorte o mostra, com `adiado_ate`).
    """
    corte_reta = limite_encerra_em(agora, DIAS_RETA_FINAL)
    corte_decidir = limite_encerra_em(agora, DIAS_DECIDIR)
    reta: list[EditalResumo] = []
    decidir: list[EditalResumo] = []
    acompanhando: list[EditalResumo] = []
    adiante: list[EditalResumo] = []
    nao_vamos: list[EditalResumo] = []
    for edital in editais:
        prazo = edital.data_encerramento_proposta
        triagem = edital.triagem
        if triagem is not None:
            if triagem.estado == "nao_vamos":
                nao_vamos.append(edital)
            elif prazo is not None and prazo < corte_reta:
                reta.append(edital)
            else:
                acompanhando.append(edital)
            continue
        if fora_da_fila(edital, agora):
            continue
        if considerar_veredito and edital.veredito == "inapto":
            continue
        (decidir if prazo is not None and prazo < corte_decidir else adiante).append(edital)
    recentes = sorted(nao_vamos, key=_alterado_em, reverse=True)[:LIMITE_NAO_VAMOS]
    secoes = [
        Secao("reta_final", len(reta), reta[:limite_secao]),
        Secao("decidir", len(decidir), decidir[:limite_secao]),
        Secao("acompanhando", len(acompanhando), acompanhando[:limite_secao]),
        Secao("mais_adiante", len(adiante), adiante[:limite_secao]),
        Secao("nao_vamos", len(nao_vamos), recentes),
    ]
    return Painel(
        secoes=secoes,
        reta_final=len(reta),
        decidir=len(decidir),
        novos=sum(
            e.triagem is None and not fora_da_fila(e, agora) and eh_novo(e.primeiro_visto_em, agora)
            for e in editais
        ),
        abertos=len(editais) - len(nao_vamos),
    )


def _alterado_em(edital: EditalResumo) -> datetime:
    assert edital.triagem is not None
    return edital.triagem.alterado_em
