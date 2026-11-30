from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal, get_args

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from radar.comum import Base


class Fonte(StrEnum):
    """Fonte do edital. Vira o enum `Fonte` do OpenAPI (uma união no TypeScript)."""

    pncp = "pncp"
    sanepar = "sanepar"
    compesa = "compesa"
    dae_jundiai = "dae_jundiai"
    caesb = "caesb"


Situacao = Literal["aberta", "em_julgamento", "encerrada", "outra"]
SITUACOES = get_args(Situacao)


def _lista_sql(valores: list[str] | tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


class Edital(Base):
    __tablename__ = "edital"
    __table_args__ = (
        Index("ix_edital_uf", "uf"),
        Index("ix_edital_orgao_cnpj", "orgao_cnpj"),
        Index("ix_edital_data_encerramento_proposta", "data_encerramento_proposta"),
        Index("ix_edital_busca", "busca", postgresql_using="gin"),
        Index(
            "ix_edital_situacao_encerramento", "situacao_normalizada", "data_encerramento_proposta"
        ),
        CheckConstraint(
            f"fonte IN ({_lista_sql([f.value for f in Fonte])})", name="ck_edital_fonte"
        ),
        CheckConstraint(
            f"situacao_normalizada IN ({_lista_sql(SITUACOES)})", name="ck_edital_situacao"
        ),
    )

    fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    id_na_fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    objeto: Mapped[str] = mapped_column(Text)
    orgao_cnpj: Mapped[str | None] = mapped_column(Text)
    orgao_nome: Mapped[str] = mapped_column(Text)
    uf: Mapped[str | None] = mapped_column(CHAR(2))
    municipio: Mapped[str | None] = mapped_column(Text)
    # Só o PNCP tem os códigos; as outras fontes trazem só o nome.
    modalidade_id: Mapped[int | None] = mapped_column(Integer)
    modalidade_nome: Mapped[str] = mapped_column(Text)
    situacao_id: Mapped[int | None] = mapped_column(Integer)
    situacao_original: Mapped[str] = mapped_column(Text)
    situacao_normalizada: Mapped[str] = mapped_column(Text)
    valor_estimado: Mapped[Decimal | None] = mapped_column(Numeric)
    data_publicacao: Mapped[datetime | None] = mapped_column(DateTime())
    data_abertura_proposta: Mapped[datetime | None] = mapped_column(DateTime())
    data_encerramento_proposta: Mapped[datetime | None] = mapped_column(DateTime())
    # PNCP: dataAtualizacaoGlobal. Outras fontes: quando o conteúdo mudou no nosso banco.
    data_atualizacao: Mapped[datetime] = mapped_column(DateTime())
    link_origem: Mapped[str | None] = mapped_column(Text)
    visto_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Quando o radar viu o edital pela primeira vez; só na inserção (ver `_SO_NA_INSERCAO`).
    primeiro_visto_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    hash_conteudo: Mapped[str | None] = mapped_column(Text)
    bruto: Mapped[dict[str, Any]] = mapped_column(JSONB)
    busca: Mapped[str | None] = mapped_column(
        TSVECTOR, Computed("to_tsvector('portuguese', radar_unaccent(objeto))", persisted=True)
    )


SituacaoResultado = Literal[
    "homologada", "fracassada", "deserta", "parcial", "em_andamento", "sem_itens", "anulada"
]
SITUACOES_RESULTADO = get_args(SituacaoResultado)


class ResultadoItem(Base):
    """Um item da contratação com o resultado (vencedor e valor homologado), se houver."""

    __tablename__ = "resultado_item"
    __table_args__ = (
        UniqueConstraint("fonte", "id_na_fonte", "numero_item", name="uq_resultado_item"),
        ForeignKeyConstraint(
            ["fonte", "id_na_fonte"],
            ["edital.fonte", "edital.id_na_fonte"],
            name="fk_resultado_item_edital",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    fonte: Mapped[str] = mapped_column(Text)
    id_na_fonte: Mapped[str] = mapped_column(Text)
    numero_item: Mapped[int] = mapped_column(Integer)
    descricao: Mapped[str] = mapped_column(Text)
    unidade: Mapped[str | None] = mapped_column(Text)
    quantidade: Mapped[Decimal | None] = mapped_column(Numeric)
    valor_unitario_estimado: Mapped[Decimal | None] = mapped_column(Numeric)
    valor_total_estimado: Mapped[Decimal | None] = mapped_column(Numeric)
    orcamento_sigiloso: Mapped[bool] = mapped_column(Boolean)
    situacao: Mapped[str] = mapped_column(Text)
    fornecedor_ni: Mapped[str | None] = mapped_column(Text)
    fornecedor_nome: Mapped[str | None] = mapped_column(Text)
    fornecedor_porte: Mapped[str | None] = mapped_column(Text)
    quantidade_homologada: Mapped[Decimal | None] = mapped_column(Numeric)
    valor_unitario_homologado: Mapped[Decimal | None] = mapped_column(Numeric)
    valor_total_homologado: Mapped[Decimal | None] = mapped_column(Numeric)
    data_resultado: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ResultadoBusca(Base):
    """Resumo por contratação da última busca de resultados."""

    __tablename__ = "resultado_busca"
    __table_args__ = (
        ForeignKeyConstraint(
            ["fonte", "id_na_fonte"],
            ["edital.fonte", "edital.id_na_fonte"],
            name="fk_resultado_busca_edital",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            f"situacao IN ({_lista_sql(SITUACOES_RESULTADO)})",
            name="ck_resultado_busca_situacao",
        ),
        Index("ix_resultado_busca_situacao", "situacao"),
    )

    fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    id_na_fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    buscado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    itens: Mapped[int] = mapped_column(Integer)
    situacao: Mapped[str] = mapped_column(Text)
    desconto: Mapped[Decimal | None] = mapped_column(Numeric)
    valor_estimado_considerado: Mapped[Decimal | None] = mapped_column(Numeric)
    valor_homologado_considerado: Mapped[Decimal | None] = mapped_column(Numeric)
    vencedor_ni: Mapped[str | None] = mapped_column(Text)
    vencedor_nome: Mapped[str | None] = mapped_column(Text)
    vencedor_porte: Mapped[str | None] = mapped_column(Text)


FontesExternas = Literal["tce_pe"]
FONTES_EXTERNAS = get_args(FontesExternas)


class ResultadoExterno(Base):
    """Contratação de fora do PNCP que entra no histórico do órgão (etapa 7a.3: TCE-PE).

    Não é edital do radar (não tem prazo nem aparece na lista): é um caso já resolvido, com o
    resumo no formato de `resultado_busca`. `linhas` vem do `config/filtro.toml` aplicado ao
    objeto na gravação (o objeto do TCE-PE tem U+FFFD no lugar do acento, que o tsvector não
    casaria). `numero` ("213/2026") liga o caso ao edital do portal do órgão, para a régua do
    próprio edital não se medir.
    """

    __tablename__ = "resultado_externo"
    __table_args__ = (
        CheckConstraint(
            f"fonte IN ({_lista_sql(FONTES_EXTERNAS)})", name="ck_resultado_externo_fonte"
        ),
        CheckConstraint(
            f"situacao IN ({_lista_sql(SITUACOES_RESULTADO)})",
            name="ck_resultado_externo_situacao",
        ),
        Index("ix_resultado_externo_orgao_cnpj", "orgao_cnpj"),
    )

    fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    id_na_fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    orgao_cnpj: Mapped[str] = mapped_column(Text)
    orgao_nome: Mapped[str] = mapped_column(Text)
    uf: Mapped[str] = mapped_column(CHAR(2))
    objeto: Mapped[str] = mapped_column(Text)
    modalidade_nome: Mapped[str | None] = mapped_column(Text)
    numero: Mapped[str | None] = mapped_column(Text)
    linhas: Mapped[list[str]] = mapped_column(ARRAY(Text))
    # Sessão de abertura (hora de Brasília sem fuso, como `edital.data_encerramento_proposta`).
    data: Mapped[datetime] = mapped_column(DateTime())
    data_resultado: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    situacao: Mapped[str] = mapped_column(Text)
    valor_estimado: Mapped[Decimal | None] = mapped_column(Numeric)
    valor_homologado: Mapped[Decimal | None] = mapped_column(Numeric)
    desconto: Mapped[Decimal | None] = mapped_column(Numeric)
    vencedor_ni: Mapped[str | None] = mapped_column(Text)
    vencedor_nome: Mapped[str | None] = mapped_column(Text)
    vencedor_porte: Mapped[str | None] = mapped_column(Text)
    gravado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


ESTADOS_TRIAGEM = ("avaliando", "participar", "nao_vamos")
MOTIVO_MAX = 200


class Triagem(Base):
    """Decisão do Augusto sobre um edital (etapa 8b).

    Sem FK para `edital`: a triagem de um edital que sumiu da fonte continua guardada.
    """

    __tablename__ = "triagem"
    __table_args__ = (
        CheckConstraint(f"estado IN ({_lista_sql(ESTADOS_TRIAGEM)})", name="ck_triagem_estado"),
        CheckConstraint(
            f"motivo IS NULL OR char_length(motivo) <= {MOTIVO_MAX}",
            name="ck_triagem_motivo_curto",
        ),
        CheckConstraint(
            "motivo IS NULL OR estado = 'nao_vamos'", name="ck_triagem_motivo_so_nao_vamos"
        ),
    )

    fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    id_na_fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    estado: Mapped[str] = mapped_column(Text)
    motivo: Mapped[str | None] = mapped_column(Text)
    alterado_por: Mapped[str] = mapped_column(Text)
    alterado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


CRITERIOS = ("prazo", "aderencia", "valor", "local")


class PreferenciaUsuario(Base):
    """Ordem dos critérios de prioridade de um usuário, chaveada pelo `sub` do JWT (etapa 8c)."""

    __tablename__ = "preferencia_usuario"
    __table_args__ = (
        CheckConstraint(
            f"prioridade @> ARRAY[{_lista_sql(CRITERIOS)}]::text[] AND cardinality(prioridade) = 4",
            name="ck_preferencia_permutacao",
        ),
    )

    sub: Mapped[str] = mapped_column(Text, primary_key=True)
    prioridade: Mapped[list[str]] = mapped_column(ARRAY(Text))
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class IndicadorMunicipio(Base):
    """Indicadores de água do município num ano de referência (SINISA/SNIS), para prospecção.

    Percentuais de 0 a 100; `perdas_por_ligacao` em litros por ligação por dia. `fonte` é o
    rótulo mostrado na tela ("SINISA 2023"). `municipio_chave` casa com `edital.municipio`
    (ver `radar.editais.mercado.chave_municipio`).
    """

    __tablename__ = "indicador_municipio"
    __table_args__ = (
        CheckConstraint(
            "codigo_ibge BETWEEN 1000000 AND 9999999", name="ck_indicador_municipio_ibge"
        ),
        Index("ix_indicador_municipio_uf_chave", "uf", "municipio_chave"),
    )

    codigo_ibge: Mapped[int] = mapped_column(Integer, primary_key=True)
    ano: Mapped[int] = mapped_column(Integer, primary_key=True)
    uf: Mapped[str] = mapped_column(CHAR(2))
    municipio: Mapped[str] = mapped_column(Text)
    municipio_chave: Mapped[str] = mapped_column(Text)
    prestador: Mapped[str | None] = mapped_column(Text)
    sigla_prestador: Mapped[str | None] = mapped_column(Text)
    natureza_juridica: Mapped[str | None] = mapped_column(Text)
    populacao_total: Mapped[int | None] = mapped_column(Integer)
    populacao_atendida: Mapped[int | None] = mapped_column(Integer)
    perdas_distribuicao: Mapped[Decimal | None] = mapped_column(Numeric)
    perdas_por_ligacao: Mapped[Decimal | None] = mapped_column(Numeric)
    hidrometracao: Mapped[Decimal | None] = mapped_column(Numeric)
    perdas_faturamento: Mapped[Decimal | None] = mapped_column(Numeric)
    instrumento_delegacao: Mapped[str | None] = mapped_column(Text)
    termino_delegacao: Mapped[date | None] = mapped_column(Date)
    fonte: Mapped[str] = mapped_column(Text)
    carregado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
