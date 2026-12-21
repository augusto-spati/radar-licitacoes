"""Tabelas da análise. Sem chave estrangeira para `edital`: `analise` não importa `editais`."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, get_args

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Identity,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy import false as sa_false
from sqlalchemy import true as sa_true
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, REAL
from sqlalchemy.orm import Mapped, mapped_column

from radar.comum import Base

# `parcial`: PDF lido só até o prazo de extração (o texto lido entra; a análise fica incompleta).
StatusDocumento = Literal["extraido", "parcial", "sem_texto", "nao_pdf", "grande_demais", "falha"]
STATUS_DOCUMENTO: tuple[str, ...] = get_args(StatusDocumento)
Veredito = Literal["apto", "inapto", "verificar"]
VEREDITOS: tuple[str, ...] = get_args(Veredito)


def _lista_sql(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


class DocumentoEdital(Base):
    """Metadados de um documento baixado; o PDF e o texto ficam no armazém (`sha256`)."""

    __tablename__ = "documento_edital"
    __table_args__ = (
        UniqueConstraint("fonte", "id_na_fonte", "sequencial", name="uq_documento_edital"),
        CheckConstraint(
            f"status IN ({_lista_sql(STATUS_DOCUMENTO)})", name="ck_documento_edital_status"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    fonte: Mapped[str] = mapped_column(Text)
    id_na_fonte: Mapped[str] = mapped_column(Text)
    sequencial: Mapped[int] = mapped_column(Integer)
    titulo: Mapped[str] = mapped_column(Text)
    tipo_nome: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    # Documento lido: sha do conteúdo aberto (a entrada do ZIP), chave do armazém. `falha` ou
    # `grande_demais` depois do download: sha do arquivo baixado, só para dizer que baixou
    # (nada lê o armazém por ele). Nulo: não baixou.
    sha256: Mapped[str | None] = mapped_column(Text)
    tamanho: Mapped[int | None] = mapped_column(BigInteger)
    paginas: Mapped[int | None] = mapped_column(Integer)
    paginas_sem_texto: Mapped[int | None] = mapped_column(Integer)
    # Só na leitura parcial (`parcial`): quantas páginas o PDF tem (`paginas` = as lidas).
    paginas_total: Mapped[int | None] = mapped_column(Integer)
    # Onde o documento começa no texto juntado dos documentos do edital (as páginas das
    # análises são desse texto); nulo se o documento não entrou no texto (sem texto, zip...).
    pagina_inicial: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text)
    erro: Mapped[str | None] = mapped_column(Text)
    baixado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AnaliseEdital(Base):
    __tablename__ = "analise_edital"
    __table_args__ = (
        UniqueConstraint(
            "fonte", "id_na_fonte", "modelo", "versao_prompt", name="uq_analise_edital"
        ),
        # Ascendente: o btree é varrido de trás para frente e serve o ORDER BY ... DESC.
        Index("ix_analise_edital_ultima", "fonte", "id_na_fonte", "modelo", "criada_em", "id"),
        Index("ix_analise_edital_modelo_criada_em", "modelo", "criada_em"),
        CheckConstraint(f"veredito IN ({_lista_sql(VEREDITOS)})", name="ck_analise_veredito"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    fonte: Mapped[str] = mapped_column(Text)
    id_na_fonte: Mapped[str] = mapped_column(Text)
    modelo: Mapped[str] = mapped_column(Text)
    versao_prompt: Mapped[str] = mapped_column(Text)
    hash_documentos: Mapped[str] = mapped_column(Text)
    veredito: Mapped[str] = mapped_column(Text)
    incompleta: Mapped[bool] = mapped_column(Boolean)
    exigencias: Mapped[dict[str, Any]] = mapped_column(JSONB)
    comparacao: Mapped[dict[str, Any]] = mapped_column(JSONB)
    trechos: Mapped[int] = mapped_column(Integer)
    trechos_invalidos: Mapped[int] = mapped_column(Integer)
    achados_descartados: Mapped[int] = mapped_column(Integer)
    truncado: Mapped[bool] = mapped_column(Boolean)
    tokens_entrada: Mapped[int] = mapped_column(Integer)
    tokens_saida: Mapped[int] = mapped_column(Integer)
    custo_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    # Valor estimado, orçamento sigiloso e município tirados do texto do edital (evidência em
    # `exigencias`). Ficam aqui, e não em `edital`, porque o upsert da coleta reescreve o edital;
    # quem lê usa o da fonte e, só se ele for nulo, estes.
    valor_estimado_edital: Mapped[Decimal | None] = mapped_column(Numeric)
    orcamento_sigiloso: Mapped[bool] = mapped_column(Boolean, server_default=sa_false())
    municipio_edital: Mapped[str | None] = mapped_column(Text)
    # A coleta marca (pelo nome da tabela: `editais` não importa `analise`) quando os documentos
    # do edital podem ter mudado. A rodada seguinte refaz a análise só se o hash dos documentos
    # mudou; senão só limpa a marca. Gravar a análise também limpa.
    desatualizada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # O que esta análise leu, gravado na hora (nulo nas anteriores à 0022): documentos com texto
    # (`extraido`) de quantos havia para ler (ZIP só com anexos que a análise não lê não conta).
    documentos_lidos: Mapped[int | None] = mapped_column(Integer)
    documentos_disponiveis: Mapped[int | None] = mapped_column(Integer)
    # Vezes que a linha foi gravada: a reanálise na mesma versão do prompt sobrescreve a linha.
    execucoes: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PerfilResumo(Base):
    """Resumo não sensível do perfil, numa linha só (o painel lê; a análise grava)."""

    __tablename__ = "perfil_resumo"
    __table_args__ = (CheckConstraint("id = 1", name="ck_perfil_resumo_uma_linha"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, default=1, autoincrement=False)
    exemplo: Mapped[bool] = mapped_column(Boolean)
    uf_sede: Mapped[str | None] = mapped_column(CHAR(2))
    valor_maximo_obra: Mapped[Decimal | None] = mapped_column(Numeric)
    # Bloco `[aderencia]` do perfil e `depende_de_consorcio` (a pontuação de aderência da API).
    # Adiada: `sessao.get` não a seleciona, e a leitura dela (perfil_resumo) aguenta o banco
    # ainda sem a migração 0026.
    aderencia: Mapped[dict[str, Any] | None] = mapped_column(JSONB, deferred=True)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PerfilEmpresa(Base):
    """O perfil da empresa, numa linha só (`id` é sempre true). Dado privado: a tela grava (API,
    papel `radar_api`) e as tarefas leem; o `perfil_resumo` continua sendo o recorte não sensível.

    `dados` é o `Perfil` em JSON (números decimais como texto). `alterado_por` é o e-mail de quem
    gravou (a API só devolve a parte antes do `@`) ou "importado do arquivo" na carga inicial.
    `recomparado_em` nulo ou anterior a `alterado_em`: os vereditos gravados ainda são do perfil
    anterior, e o próximo `radar analisar` começa recomparando.
    """

    __tablename__ = "perfil_empresa"
    __table_args__ = (CheckConstraint("id", name="ck_perfil_empresa_uma_linha"),)

    id: Mapped[bool] = mapped_column(
        Boolean, primary_key=True, default=True, server_default=sa_true(), autoincrement=False
    )
    dados: Mapped[dict[str, Any]] = mapped_column(JSONB)
    alterado_por: Mapped[str] = mapped_column(Text)
    alterado_por_sub: Mapped[str] = mapped_column(Text)
    alterado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recomparado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PerfilEmpresaHistorico(Base):
    """A versão anterior do perfil a cada gravação (só acrescenta: ninguém apaga pela API)."""

    __tablename__ = "perfil_empresa_historico"
    __table_args__ = (Index("ix_perfil_empresa_historico_alterado_em", "alterado_em", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    dados: Mapped[dict[str, Any]] = mapped_column(JSONB)
    alterado_por: Mapped[str] = mapped_column(Text)
    alterado_por_sub: Mapped[str] = mapped_column(Text)
    alterado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RespostaLLM(Base):
    """Cache das respostas do provedor (e base do gasto do mês)."""

    __tablename__ = "resposta_llm"
    __table_args__ = (Index("ix_resposta_llm_criada_em", "criada_em"),)

    chave: Mapped[str] = mapped_column(Text, primary_key=True)
    modelo: Mapped[str] = mapped_column(Text)
    resposta: Mapped[str] = mapped_column(Text)
    tokens_entrada: Mapped[int] = mapped_column(Integer)
    tokens_saida: Mapped[int] = mapped_column(Integer)
    custo_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    latencia_ms: Mapped[int] = mapped_column(Integer)
    # Resposta cobrada mas inutilizável (ErroProvedor): só conta no gasto, nunca é reusada.
    invalida: Mapped[bool] = mapped_column(Boolean, server_default=sa_false())
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EditalEmbedding(Base):
    """Vetor do objeto do edital (talvez interesse). Sem FK para `edital`, como o resto daqui.

    `vetor` é `real[]` normalizado (norma 1), não `vector` do pgvector: o banco dos testes é o
    postgres:17 sem a extensão e o volume (milhares de linhas) cabe na similaridade em Python.
    `hash_texto` é o sha256 do texto embedado: objeto igual (mesmo em outro edital) não paga.
    """

    __tablename__ = "edital_embedding"
    __table_args__ = (
        PrimaryKeyConstraint("fonte", "id_na_fonte", "modelo", name="pk_edital_embedding"),
        Index("ix_edital_embedding_hash", "modelo", "dim", "hash_texto"),
        CheckConstraint("cardinality(vetor) = dim", name="ck_edital_embedding_dim"),
    )

    fonte: Mapped[str] = mapped_column(Text)
    id_na_fonte: Mapped[str] = mapped_column(Text)
    modelo: Mapped[str] = mapped_column(Text)
    dim: Mapped[int] = mapped_column(SmallInteger)
    vetor: Mapped[list[float]] = mapped_column(ARRAY(REAL))
    hash_texto: Mapped[str] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
