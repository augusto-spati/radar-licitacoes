"""Propostas de todas as proponentes e contratos do processo (Sanepar), e o agregado por empresa.

Tabelas (migração 0028):
- `licitacao_sanepar`: uma linha por licitação lida (mesmo sem propostas). É o "já li" da carga
  histórica e da releitura semanal, e guarda o cabeçalho (objeto, linhas, máximo, homologação).
- `proposta_licitante`: uma linha por proposta, com o estimado do lote e o desconto calculado.
  Genérica de propósito (`fonte`, `cnpj`): outra fonte com propostas por licitante (atas da DAE,
  ranking do PCP) entra com a sua `fonte` sem migração nova. Sem FK para `edital`: a carga
  histórica traz licitações que nunca foram editais do radar.
- `contrato_sanepar`: contratos do processo, com vigência e total já com aditivos.

A gravação de uma licitação substitui tudo o que havia dela (propostas e contratos): reler o
mesmo HTML dá o mesmo estado (idempotente), e proposta que sumiu do HTML some daqui.

Agregado (`concorrentes`): por empresa (nome normalizado; CNPJ quando houver), nas licitações de
uma linha de serviço e UF. Participação conta por disputa (licitação × lote); vitória é proposta
`vencedora`; desconto mediano e posição média sobre as propostas com valor.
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
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    any_,
    delete,
    func,
    literal,
    select,
)
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from radar.comum import Base

FONTE_SANEPAR = "sanepar"
CNPJ_SANEPAR = "76484013000145"
UF_SANEPAR = "PR"
SITUACOES_PROPOSTA = ("vencedora", "classificada", "desclassificada", "inabilitada", "participante")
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
        CheckConstraint("posicao >= 1 AND ordem >= 1", name="ck_proposta_licitante_posicao"),
        Index("ix_proposta_licitante_edital", "fonte", "id_na_fonte"),
        Index("ix_proposta_licitante_linhas", "linhas", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    fonte: Mapped[str] = mapped_column(Text)
    id_na_fonte: Mapped[str] = mapped_column(Text)  # o mesmo `edital.id_na_fonte`, se houver
    lote: Mapped[str] = mapped_column(Text)
    posicao: Mapped[int] = mapped_column(Integer)  # 1 = menor valor no lote
    ordem: Mapped[int] = mapped_column(Integer)  # ordem na fonte
    proponente: Mapped[str] = mapped_column(Text)
    cnpj: Mapped[str | None] = mapped_column(Text)
    valor: Mapped[Decimal | None] = mapped_column(Numeric)
    situacao: Mapped[str] = mapped_column(Text)
    valor_estimado: Mapped[Decimal | None] = mapped_column(Numeric)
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
    contratada: Mapped[str] = mapped_column(Text)
    cnpj: Mapped[str | None] = mapped_column(Text)
    vigencia_fim: Mapped[date | None] = mapped_column(Date)
    valor_total: Mapped[Decimal | None] = mapped_column(Numeric)
    arquivo: Mapped[str | None] = mapped_column(Text)
    objeto: Mapped[str] = mapped_column(Text)
    linhas: Mapped[list[str]] = mapped_column(ARRAY(Text))
    gravado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- Gravação ---


@dataclass(frozen=True)
class PropostaNova:
    lote: str
    posicao: int
    ordem: int
    proponente: str
    valor: Decimal | None
    situacao: str
    valor_estimado: Decimal | None
    cnpj: str | None = None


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


def desconto(valor: Decimal | None, estimado: Decimal | None) -> Decimal | None:
    """`1 − valor ÷ estimado`, 4 casas; sem um dos dois, ou estimado ≤ 0, None."""
    if valor is None or estimado is None or estimado <= 0:
        return None
    return (1 - valor / estimado).quantize(_QUATRO_CASAS)


def gravar_licitacao_sanepar(sessao: Session, lida: LicitacaoNova, agora: datetime) -> None:
    """Substitui o que havia da licitação (cabeçalho, propostas, contratos). Sem commit.

    Contrato que mudou de licitação (não deveria) fica com a última que o trouxe.
    """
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
        "propostas": len(lida.propostas),
        "contratos": len(lida.contratos),
        "lido_em": agora,
    }
    insercao = insert(LicitacaoSanepar).values(cabecalho)
    sessao.execute(
        insercao.on_conflict_do_update(
            index_elements=["id_na_fonte"],
            set_={c: insercao.excluded[c] for c in cabecalho if c != "id_na_fonte"},
        )
    )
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
                        "posicao": p.posicao,
                        "ordem": p.ordem,
                        "proponente": p.proponente,
                        "cnpj": p.cnpj,
                        "valor": p.valor,
                        "situacao": p.situacao,
                        "valor_estimado": p.valor_estimado,
                        "desconto": desconto(p.valor, p.valor_estimado),
                        "orgao_cnpj": CNPJ_SANEPAR,
                        "uf": UF_SANEPAR,
                        "linhas": list(lida.linhas),
                        "data_resultado": lida.data_homologacao,
                        "gravado_em": agora,
                    }
                    for p in lida.propostas
                ]
            )
        )
    sessao.execute(delete(ContratoSanepar).where(ContratoSanepar.id_na_fonte == lida.id_na_fonte))
    contratos = {c.numero: c for c in lida.contratos}  # repetido no HTML: vale o último
    if contratos:
        insercao_c = insert(ContratoSanepar).values(
            [
                {
                    "numero": c.numero,
                    "id_na_fonte": lida.id_na_fonte,
                    "contratada": c.contratada,
                    "cnpj": c.cnpj,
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


def licitacoes_lidas(sessao: Session) -> dict[str, LicitacaoSanepar]:
    return {lida.id_na_fonte: lida for lida in sessao.scalars(select(LicitacaoSanepar)).all()}


# --- Leitura ---


@dataclass(frozen=True)
class Proposta:
    lote: str
    posicao: int
    proponente: str
    cnpj: str | None
    valor: Decimal | None
    situacao: str
    valor_estimado: Decimal | None
    desconto: Decimal | None


def propostas_do_edital(sessao: Session, fonte: str, id_na_fonte: str) -> list[Proposta]:
    """Propostas da licitação, por lote e posição (vazio sem dados)."""
    linhas = sessao.scalars(
        select(PropostaLicitante)
        .where(PropostaLicitante.fonte == fonte, PropostaLicitante.id_na_fonte == id_na_fonte)
        .order_by(PropostaLicitante.lote, PropostaLicitante.posicao, PropostaLicitante.ordem)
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


def nome_normalizado(nome: str) -> str:
    """Caixa alta, espaços simples e sem pontuação final: "F. IMM. BRASIL LTDA." ≈ "F. IMM. BRASIL
    LTDA". Só para agrupar; o nome mostrado é o mais recente."""
    return " ".join(nome.upper().split()).rstrip(".")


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
        consulta = consulta.where(literal(linha) == any_(PropostaLicitante.linhas))
    if uf is not None:
        consulta = consulta.where(PropostaLicitante.uf == uf)
    if desde is not None:
        consulta = consulta.where(
            (PropostaLicitante.data_resultado.is_(None))
            | (PropostaLicitante.data_resultado >= desde)
        )
    propostas = sessao.scalars(consulta).all()
    grupos: dict[str, list[PropostaLicitante]] = defaultdict(list)
    for p in propostas:
        grupos[p.cnpj or nome_normalizado(p.proponente)].append(p)
    lista: list[ConcorrentePropostas] = []
    for itens in grupos.values():
        recente = max(itens, key=lambda p: (p.data_resultado or date.min, p.gravado_em))
        descontos = [p.desconto for p in itens if p.desconto is not None]
        posicoes = [p.posicao for p in itens if p.valor is not None]
        datas = [p.data_resultado for p in itens if p.data_resultado is not None]
        lista.append(
            ConcorrentePropostas(
                proponente=recente.proponente,
                cnpj=recente.cnpj,
                participacoes=len({(p.fonte, p.id_na_fonte, p.lote) for p in itens}),
                vitorias=sum(p.situacao == "vencedora" for p in itens),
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
