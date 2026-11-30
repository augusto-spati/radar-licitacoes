"""Propostas de todas as proponentes e contratos do processo (Sanepar), e o agregado por empresa.

Tabelas (migração 0028):
- `licitacao_sanepar`: uma linha por licitação lida (mesmo sem propostas, ou com erro de
  leitura). É o "já li" da carga histórica e da releitura, e guarda o cabeçalho.
- `proposta_licitante`: uma linha por proposta, com o estimado do lote e o desconto calculado.
  Genérica de propósito (`fonte`, `cnpj`): outra fonte com propostas por licitante (atas da DAE,
  ranking do PCP) entra com a sua `fonte` sem migração nova. Sem FK para `edital`: a carga
  histórica traz licitações que nunca foram editais do radar.
- `contrato_sanepar`: contratos do processo, com vigência e total já com aditivos.
- `sanepar_varredura`: checkpoint da varredura da lista de encerradas (termo e página).

Regras da gravação:
- Substitui tudo o que havia da licitação (propostas e contratos): reler o mesmo HTML dá o mesmo
  estado (idempotente), e proposta que sumiu do HTML some daqui.
- **Faixa plausível** (a mesma do TCE-PE e do PNCP, `RAZAO_PLAUSIVEL_MIN/MAX` de
  `radar.comum.desconto`): proposta acima do estimado do lote vira `acima_do_maximo`
  (desclassificada pela regra do edital: Lei 13.303, art. 56); abaixo de 0,3 do estimado,
  `implausivel`. As duas ficam sem desconto, sem posição e fora das medianas. A vencedora fica
  `vencedora` sempre; fora de [0,3; 1,5] fica sem desconto.
- **Posição** é a ordem de preço do lote entre as propostas válidas (com valor e dentro da
  faixa). O portal não informa habilitação nem lances finais: não é a classificação.
- **Pessoa física** (LGPD): a mesma regra do PNCP (`radar.editais.fornecedor`): o nome de pessoa
  física vira "Pessoa física"; o CPF no nome de um MEI sai.

Agregado (`concorrentes`): por empresa (CNPJ raiz quando houver, senão o nome normalizado), nas
licitações de uma linha de serviço e UF. Participação conta por disputa (licitação × lote);
vitória é proposta `vencedora`; desconto mediano e posição média só das propostas válidas.
Pessoa física conta nas disputas, mas não entra na lista.
"""

import statistics
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    delete,
    func,
    select,
)
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from radar.comum import Base
from radar.comum.desconto import RAZAO_PLAUSIVEL_MAX, RAZAO_PLAUSIVEL_MIN
from radar.editais.fornecedor import PESSOA_FISICA, chave_fornecedor, cnpj, nome_exibido
from radar.editais.modelos import Edital

FONTE_SANEPAR = "sanepar"
CNPJ_SANEPAR = "76484013000145"
UF_SANEPAR = "PR"
SITUACOES_PROPOSTA = (
    "vencedora",
    "classificada",
    "desclassificada",
    "inabilitada",
    "participante",
    "acima_do_maximo",
    "implausivel",
)
FORA_DA_FAIXA = ("acima_do_maximo", "implausivel")
_QUATRO_CASAS = Decimal("0.0001")


def _lista_sql(valores: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


class LicitacaoSanepar(Base):
    """Licitação da Sanepar cujo detalhe foi lido para resultado (com ou sem propostas)."""

    __tablename__ = "licitacao_sanepar"

    id_na_fonte: Mapped[str] = mapped_column(Text, primary_key=True)  # "OE-115/26"
    numero: Mapped[str] = mapped_column(Text)
    objeto: Mapped[str] = mapped_column(Text)
    modalidade: Mapped[str | None] = mapped_column(Text)
    situacao: Mapped[str] = mapped_column(Text)  # selo do detalhe ("Concluído")
    linhas: Mapped[list[str]] = mapped_column(ARRAY(Text))
    valor_maximo: Mapped[Decimal | None] = mapped_column(Numeric)
    data_publicacao: Mapped[datetime | None] = mapped_column(DateTime())
    data_homologacao: Mapped[date | None] = mapped_column(Date)
    propostas: Mapped[int] = mapped_column(Integer)
    contratos: Mapped[int] = mapped_column(Integer)
    erro: Mapped[str | None] = mapped_column(Text)  # leitura que falhou (layout, valor ambíguo)
    lido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PropostaLicitante(Base):
    """Uma proposta de uma empresa numa licitação (todas, não só a vencedora)."""

    __tablename__ = "proposta_licitante"
    __table_args__ = (
        UniqueConstraint(
            "fonte", "id_na_fonte", "lote", "ordem", name="uq_proposta_licitante_ordem"
        ),
        CheckConstraint(
            f"situacao IN ({_lista_sql(SITUACOES_PROPOSTA)})", name="ck_proposta_licitante_situacao"
        ),
        CheckConstraint(
            "(posicao IS NULL OR posicao >= 1) AND ordem >= 1",
            name="ck_proposta_licitante_posicao",
        ),
        Index("ix_proposta_licitante_edital", "fonte", "id_na_fonte"),
        Index("ix_proposta_licitante_linhas", "linhas", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    fonte: Mapped[str] = mapped_column(Text)
    id_na_fonte: Mapped[str] = mapped_column(Text)  # o mesmo `edital.id_na_fonte`, se houver
    lote: Mapped[str] = mapped_column(Text)
    posicao: Mapped[int | None] = mapped_column(Integer)  # ordem de preço entre as válidas
    ordem: Mapped[int] = mapped_column(Integer)  # ordem na fonte, dentro do lote
    proponente: Mapped[str] = mapped_column(Text)  # "Pessoa física" para PF
    cnpj: Mapped[str | None] = mapped_column(Text)
    valor: Mapped[Decimal | None] = mapped_column(Numeric)
    situacao: Mapped[str] = mapped_column(Text)
    valor_estimado: Mapped[Decimal | None] = mapped_column(Numeric)
    estimado_do_processo: Mapped[bool] = mapped_column(Boolean, server_default="false")
    desconto: Mapped[Decimal | None] = mapped_column(Numeric)
    orgao_cnpj: Mapped[str | None] = mapped_column(Text)
    uf: Mapped[str | None] = mapped_column(CHAR(2))
    linhas: Mapped[list[str]] = mapped_column(ARRAY(Text))
    data_resultado: Mapped[date | None] = mapped_column(Date)  # homologação
    gravado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ContratoSanepar(Base):
    """Contrato do bloco "Contratos do Processo" do detalhe (total e vigência com aditivos)."""

    __tablename__ = "contrato_sanepar"
    __table_args__ = (Index("ix_contrato_sanepar_vigencia_fim", "vigencia_fim"),)

    numero: Mapped[str] = mapped_column(Text, primary_key=True)  # "70906"
    id_na_fonte: Mapped[str] = mapped_column(Text, index=True)  # licitação de origem
    contratada: Mapped[str] = mapped_column(Text)  # "Pessoa física" para PF
    cnpj: Mapped[str | None] = mapped_column(Text)
    vigencia_fim: Mapped[date | None] = mapped_column(Date)
    valor_total: Mapped[Decimal | None] = mapped_column(Numeric)
    arquivo: Mapped[str | None] = mapped_column(Text)
    objeto: Mapped[str] = mapped_column(Text)
    linhas: Mapped[list[str]] = mapped_column(ARRAY(Text))
    gravado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SaneparVarredura(Base):
    """Checkpoint da varredura das encerradas: até onde cada termo foi, para qual `desde`."""

    __tablename__ = "sanepar_varredura"

    termo: Mapped[str] = mapped_column(Text, primary_key=True)
    desde: Mapped[date] = mapped_column(Date)  # o mais antigo já pedido para o termo
    proxima_pagina: Mapped[int] = mapped_column(Integer)
    concluida: Mapped[bool] = mapped_column(Boolean)  # chegou ao `desde` (ou ao fim da lista)
    falhas: Mapped[int] = mapped_column(Integer, server_default="0")  # páginas com erro seguidas
    # Publicação mais nova vista no termo: a passada do topo de um termo concluído para nela
    # (com margem), em vez de reler tudo até o `desde`.
    mais_nova: Mapped[date | None] = mapped_column(Date)
    erro: Mapped[str | None] = mapped_column(Text)
    atualizada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# --- Gravação ---


@dataclass(frozen=True)
class PropostaNova:
    lote: str
    ordem: int
    proponente: str
    valor: Decimal | None
    vencedora: bool
    valor_estimado: Decimal | None
    cnpj: str | None = None
    estimado_do_processo: bool = False


@dataclass(frozen=True)
class ContratoNovo:
    numero: str
    contratada: str
    vigencia_fim: date | None
    valor_total: Decimal | None
    arquivo: str | None
    cnpj: str | None = None


@dataclass(frozen=True)
class LicitacaoNova:
    id_na_fonte: str
    numero: str
    objeto: str
    modalidade: str | None
    situacao: str
    linhas: list[str]
    valor_maximo: Decimal | None
    data_publicacao: datetime | None
    data_homologacao: date | None
    propostas: list[PropostaNova]
    contratos: list[ContratoNovo]


def razao(valor: Decimal | None, estimado: Decimal | None) -> Decimal | None:
    if valor is None or estimado is None or estimado <= 0:
        return None
    return valor / estimado


def plausivel(valor: Decimal | None, estimado: Decimal | None) -> bool:
    """`valor ÷ estimado` em [0,3; 1,5] (a faixa do TCE-PE e do PNCP)."""
    r = razao(valor, estimado)
    return r is not None and RAZAO_PLAUSIVEL_MIN <= r <= RAZAO_PLAUSIVEL_MAX


def desconto(valor: Decimal | None, estimado: Decimal | None) -> Decimal | None:
    """`1 − valor ÷ estimado`, 4 casas; fora da faixa plausível (ou sem um dos dois), None."""
    if not plausivel(valor, estimado):
        return None
    assert valor is not None and estimado is not None
    return (1 - valor / estimado).quantize(_QUATRO_CASAS)


def situacao_da_proposta(p: PropostaNova) -> str:
    """`vencedora`; `acima_do_maximo` (valor > estimado); `implausivel` (< 0,3 do estimado);
    senão `participante` (o portal não diz se foi classificada ou inabilitada)."""
    if p.vencedora:
        return "vencedora"
    r = razao(p.valor, p.valor_estimado)
    if r is not None and r > 1:
        return "acima_do_maximo"
    if r is not None and r < RAZAO_PLAUSIVEL_MIN:
        return "implausivel"
    return "participante"


def classificar(propostas: Sequence[PropostaNova]) -> list[tuple[PropostaNova, str, int | None]]:
    """(proposta, situação, posição): posição é a ordem de preço no lote, só entre as válidas
    (com valor e dentro da faixa); empate segue a ordem do HTML."""
    situacoes = [situacao_da_proposta(p) for p in propostas]
    validas = [
        (p.lote, p.valor, p.ordem, i)
        for i, (p, s) in enumerate(zip(propostas, situacoes, strict=True))
        if s not in FORA_DA_FAIXA and p.valor is not None
    ]
    posicoes: dict[int, int] = {}
    por_lote: dict[str, int] = defaultdict(int)
    for lote, _, _, i in sorted(validas, key=lambda v: (v[0], v[1], v[2])):
        por_lote[lote] += 1
        posicoes[i] = por_lote[lote]
    return [
        (p, s, posicoes.get(i)) for i, (p, s) in enumerate(zip(propostas, situacoes, strict=True))
    ]


def _nome(ni: str | None, nome: str) -> str:
    return nome_exibido(ni, nome) or nome


def gravar_licitacao_sanepar(sessao: Session, lida: LicitacaoNova, agora: datetime) -> None:
    """Substitui o que havia da licitação (cabeçalho, propostas, contratos). Sem commit.

    Contrato que mudou de licitação (não deveria) fica com a última que o trouxe.
    """
    contratos = {c.numero: c for c in lida.contratos}  # repetido no HTML: vale o último
    _gravar_cabecalho(sessao, lida, agora, len(lida.propostas), len(contratos), None)
    sessao.execute(
        delete(PropostaLicitante).where(
            PropostaLicitante.fonte == FONTE_SANEPAR,
            PropostaLicitante.id_na_fonte == lida.id_na_fonte,
        )
    )
    if lida.propostas:
        sessao.execute(
            insert(PropostaLicitante).values(
                [
                    {
                        "fonte": FONTE_SANEPAR,
                        "id_na_fonte": lida.id_na_fonte,
                        "lote": p.lote,
                        "posicao": posicao,
                        "ordem": p.ordem,
                        "proponente": _nome(p.cnpj, p.proponente),
                        "cnpj": cnpj(p.cnpj),
                        "valor": p.valor,
                        "situacao": situacao,
                        "valor_estimado": p.valor_estimado,
                        "estimado_do_processo": p.estimado_do_processo,
                        "desconto": None
                        if situacao in FORA_DA_FAIXA
                        else desconto(p.valor, p.valor_estimado),
                        "orgao_cnpj": CNPJ_SANEPAR,
                        "uf": UF_SANEPAR,
                        "linhas": list(lida.linhas),
                        "data_resultado": lida.data_homologacao,
                        "gravado_em": agora,
                    }
                    for p, situacao, posicao in classificar(lida.propostas)
                ]
            )
        )
    sessao.execute(delete(ContratoSanepar).where(ContratoSanepar.id_na_fonte == lida.id_na_fonte))
    if contratos:
        insercao_c = insert(ContratoSanepar).values(
            [
                {
                    "numero": c.numero,
                    "id_na_fonte": lida.id_na_fonte,
                    "contratada": _nome(c.cnpj, c.contratada),
                    "cnpj": cnpj(c.cnpj),
                    "vigencia_fim": c.vigencia_fim,
                    "valor_total": c.valor_total,
                    "arquivo": c.arquivo,
                    "objeto": lida.objeto,
                    "linhas": list(lida.linhas),
                    "gravado_em": agora,
                }
                for c in contratos.values()
            ]
        )
        sessao.execute(
            insercao_c.on_conflict_do_update(
                index_elements=["numero"],
                set_={
                    c: insercao_c.excluded[c]
                    for c in (
                        "id_na_fonte",
                        "contratada",
                        "cnpj",
                        "vigencia_fim",
                        "valor_total",
                        "arquivo",
                        "objeto",
                        "linhas",
                        "gravado_em",
                    )
                },
            )
        )


def _gravar_cabecalho(
    sessao: Session,
    lida: LicitacaoNova,
    agora: datetime,
    propostas: int,
    contratos: int,
    erro: str | None,
) -> None:
    cabecalho: dict[str, Any] = {
        "id_na_fonte": lida.id_na_fonte,
        "numero": lida.numero,
        "objeto": lida.objeto,
        "modalidade": lida.modalidade,
        "situacao": lida.situacao,
        "linhas": list(lida.linhas),
        "valor_maximo": lida.valor_maximo,
        "data_publicacao": lida.data_publicacao,
        "data_homologacao": lida.data_homologacao,
        "propostas": propostas,
        "contratos": contratos,
        "erro": erro,
        "lido_em": agora,
    }
    insercao = insert(LicitacaoSanepar).values(cabecalho)
    sessao.execute(
        insercao.on_conflict_do_update(
            index_elements=["id_na_fonte"],
            set_={c: insercao.excluded[c] for c in cabecalho if c != "id_na_fonte"},
        )
    )


def registrar_erro_de_leitura(
    sessao: Session, id_na_fonte: str, numero: str, objeto: str, erro: str, agora: datetime
) -> None:
    """Licitação cujo detalhe não deu para ler: fica registrada (com o erro), sem tocar no que já
    havia dela (propostas e contratos de uma leitura boa anterior continuam). Sem commit."""
    existente = sessao.get(LicitacaoSanepar, id_na_fonte)
    if existente is not None:
        existente.erro = erro[:500]
        existente.lido_em = agora
        return
    vazia = LicitacaoNova(
        id_na_fonte, numero, objeto, None, "erro de leitura", [], None, None, None, [], []
    )
    _gravar_cabecalho(sessao, vazia, agora, 0, 0, erro[:500])


def editais_sanepar_encerrados(sessao: Session) -> list[tuple[str, str]]:
    """(id_na_fonte, objeto) dos editais Sanepar do radar já encerrados ou em julgamento."""
    return [
        (id_na_fonte, objeto)
        for id_na_fonte, objeto in sessao.execute(
            select(Edital.id_na_fonte, Edital.objeto).where(
                Edital.fonte == FONTE_SANEPAR,
                Edital.situacao_normalizada.in_(("encerrada", "em_julgamento")),
            )
        ).all()
    ]


def licitacoes_lidas(sessao: Session) -> dict[str, LicitacaoSanepar]:
    return {lida.id_na_fonte: lida for lida in sessao.scalars(select(LicitacaoSanepar)).all()}


# --- Leitura ---


@dataclass(frozen=True)
class Proposta:
    lote: str
    posicao: int | None
    proponente: str
    cnpj: str | None
    valor: Decimal | None
    situacao: str
    valor_estimado: Decimal | None
    estimado_do_processo: bool
    desconto: Decimal | None


def propostas_do_edital(sessao: Session, fonte: str, id_na_fonte: str) -> list[Proposta]:
    """Propostas da licitação: por lote (numérico: "2" antes de "10"), as válidas pela posição,
    depois as fora da faixa pela ordem do HTML. Vazio sem dados."""
    linhas = sessao.scalars(
        select(PropostaLicitante)
        .where(PropostaLicitante.fonte == fonte, PropostaLicitante.id_na_fonte == id_na_fonte)
        .order_by(
            func.length(PropostaLicitante.lote),
            PropostaLicitante.lote,
            PropostaLicitante.posicao.asc().nulls_last(),
            PropostaLicitante.ordem,
        )
    ).all()
    return [
        Proposta(
            lote=p.lote,
            posicao=p.posicao,
            proponente=p.proponente,
            cnpj=p.cnpj,
            valor=p.valor,
            situacao=p.situacao,
            valor_estimado=p.valor_estimado,
            estimado_do_processo=p.estimado_do_processo,
            desconto=p.desconto,
        )
        for p in linhas
    ]


@dataclass(frozen=True)
class ConcorrentePropostas:
    proponente: str
    cnpj: str | None
    participacoes: int
    vitorias: int
    fora_da_faixa: int  # propostas acima do máximo ou implausíveis (fora das medianas)
    desconto_mediano: Decimal | None
    posicao_media: Decimal | None
    ultima_participacao: date | None


@dataclass(frozen=True)
class ConcorrenciaPropostas:
    linha: str | None
    uf: str | None
    licitacoes: int
    disputas: int
    concorrentes: list[ConcorrentePropostas]


def concorrentes(
    sessao: Session,
    linha: str | None = None,
    uf: str | None = None,
    *,
    desde: date | None = None,
    limite: int = 50,
) -> ConcorrenciaPropostas:
    """Empresas que disputaram licitações da linha (e UF), da mais frequente para a menos.

    Empate em participações: mais vitórias, depois o nome. `desde` filtra pela homologação
    (proposta sem data de homologação fica dentro: é licitação recente ainda sem a data).
    """
    consulta = select(PropostaLicitante)
    if linha is not None:
        consulta = consulta.where(PropostaLicitante.linhas.contains([linha]))  # usa o GIN
    if uf is not None:
        consulta = consulta.where(PropostaLicitante.uf == uf)
    if desde is not None:
        consulta = consulta.where(
            (PropostaLicitante.data_resultado.is_(None))
            | (PropostaLicitante.data_resultado >= desde)
        )
    propostas = sessao.scalars(consulta).all()
    grupos: dict[tuple[str, str], list[PropostaLicitante]] = defaultdict(list)
    for p in propostas:
        if p.proponente == PESSOA_FISICA:
            continue
        grupos[chave_fornecedor(p.cnpj, p.proponente)].append(p)
    lista: list[ConcorrentePropostas] = []
    for itens in grupos.values():
        recente = max(itens, key=lambda p: (p.data_resultado or date.min, p.gravado_em))
        validas = [p for p in itens if p.situacao not in FORA_DA_FAIXA]
        descontos = [p.desconto for p in validas if p.desconto is not None]
        posicoes = [p.posicao for p in validas if p.posicao is not None]
        datas = [p.data_resultado for p in itens if p.data_resultado is not None]
        lista.append(
            ConcorrentePropostas(
                proponente=recente.proponente,
                cnpj=recente.cnpj,
                participacoes=len({(p.fonte, p.id_na_fonte, p.lote) for p in itens}),
                vitorias=sum(p.situacao == "vencedora" for p in itens),
                fora_da_faixa=len(itens) - len(validas),
                desconto_mediano=Decimal(statistics.median(descontos)).quantize(_QUATRO_CASAS)
                if descontos
                else None,
                posicao_media=Decimal(statistics.fmean(posicoes)).quantize(Decimal("0.1"))
                if posicoes
                else None,
                ultima_participacao=max(datas) if datas else None,
            )
        )
    lista.sort(key=lambda c: (-c.participacoes, -c.vitorias, c.proponente))
    return ConcorrenciaPropostas(
        linha=linha,
        uf=uf,
        licitacoes=len({(p.fonte, p.id_na_fonte) for p in propostas}),
        disputas=len({(p.fonte, p.id_na_fonte, p.lote) for p in propostas}),
        concorrentes=lista[:limite],
    )
