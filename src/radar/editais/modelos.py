from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal, get_args

from sqlalchemy import (
    CHAR,
    REAL,
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    false,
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


# PNCP: dispensa de licitação e o modo de disputa da dispensa eletrônica ("Dispensa Com
# Disputa"). Sem disputa, a dispensa é contratação direta já decidida: não é oportunidade.
MODALIDADE_DISPENSA = 8
MODO_DISPENSA_COM_DISPUTA = 4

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
    # Anexos vistos por último (`{"nome", "id"}`), para achar o documento novo na próxima coleta.
    # Nulo = nunca comparado (PNCP, que não lista anexos, ou edital de antes da 0020).
    anexos: Mapped[list[dict[str, str]] | None] = mapped_column(JSONB)
    # Quando entrou a última mudança relevante de `edital_mudanca` (só `editais.mudancas` grava).
    mudou_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Gravado com os dados da lista porque o detalhe falhou: o primeiro detalhe bom só vira a
    # referência, sem comparar (senão o 09:30 do detalhe contra o 10:30 da lista viraria mudança).
    detalhe_ausente: Mapped[bool] = mapped_column(Boolean, server_default=false())
    busca: Mapped[str | None] = mapped_column(
        TSVECTOR, Computed("to_tsvector('portuguese', radar_unaccent(objeto))", persisted=True)
    )


CampoMudanca = Literal[
    "data_encerramento_proposta",
    "data_abertura_proposta",
    "situacao",
    "valor_estimado",
    "objeto",
    "modalidade",
    "documento_novo",
]
CAMPOS_MUDANCA = get_args(CampoMudanca)
OrigemMudanca = Literal["coleta", "reconciliacao"]
ORIGENS_MUDANCA = get_args(OrigemMudanca)
TipoDocumento = Literal["resposta", "errata", "retificacao", "adendo", "republicacao"]
TIPOS_DOCUMENTO = get_args(TipoDocumento)


class EditalMudanca(Base):
    """Uma diferença entre o edital gravado e o que a coleta trouxe, ou um documento novo.

    `situacao` guarda a situação original (o texto da fonte); datas em ISO sem fuso (Brasília);
    valor como decimal em texto. Em `documento_novo`, `valor_novo` é o nome do anexo e
    `tipo_documento` a classe tirada do nome (adendo, errata...).
    """

    __tablename__ = "edital_mudanca"
    __table_args__ = (
        ForeignKeyConstraint(
            ["fonte", "id_na_fonte"],
            ["edital.fonte", "edital.id_na_fonte"],
            name="fk_edital_mudanca_edital",
            ondelete="CASCADE",
        ),
        CheckConstraint(f"campo IN ({_lista_sql(CAMPOS_MUDANCA)})", name="ck_edital_mudanca_campo"),
        CheckConstraint(
            f"origem IN ({_lista_sql(ORIGENS_MUDANCA)})", name="ck_edital_mudanca_origem"
        ),
        CheckConstraint(
            f"tipo_documento IS NULL OR tipo_documento IN ({_lista_sql(TIPOS_DOCUMENTO)})",
            name="ck_edital_mudanca_tipo_documento",
        ),
        Index("ix_edital_mudanca_edital", "fonte", "id_na_fonte", "momento"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    fonte: Mapped[str] = mapped_column(Text)
    id_na_fonte: Mapped[str] = mapped_column(Text)
    momento: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    campo: Mapped[str] = mapped_column(Text)
    valor_anterior: Mapped[str | None] = mapped_column(Text)
    valor_novo: Mapped[str | None] = mapped_column(Text)
    tipo_documento: Mapped[str | None] = mapped_column(Text)
    origem: Mapped[str] = mapped_column(Text)
    # Acende `edital.mudou_em` (o selo "alterado"): prazo, valor, objeto, modalidade, documento
    # novo e situação fora do ciclo normal. Abertura → julgamento e a reconciliação não acendem.
    relevante: Mapped[bool] = mapped_column(Boolean)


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


# O que vem depois de "Vamos participar" (a triagem não ganha estado): tabela `acompanhamento`.
ETAPAS_ACOMPANHAMENTO = ("proposta_enviada", "resultado")
RESULTADOS_ACOMPANHAMENTO = ("vencemos", "perdemos")
MOTIVOS_PERDA = (
    "preco",
    "inabilitacao",
    "desclassificacao",
    "prazo_perdido",
    "cancelada",
    "outro",
)
OBSERVACAO_MAX = 200
ITEM_CHECKLIST_MAX = 120


class Acompanhamento(Base):
    """Etapa do edital depois de "Vamos participar": proposta enviada ou resultado.

    Uma linha por edital, da empresa (como a triagem) e sem FK para `edital`. Sem linha, o
    edital está na etapa da triagem. `resultado` só existe na etapa `resultado`; `motivo` (lista
    fechada) só em `perdemos`; `observacao` (texto livre curto) só na etapa `resultado`.
    """

    __tablename__ = "acompanhamento"
    __table_args__ = (
        CheckConstraint(
            f"etapa IN ({_lista_sql(ETAPAS_ACOMPANHAMENTO)})", name="ck_acompanhamento_etapa"
        ),
        CheckConstraint(
            f"resultado IS NULL OR resultado IN ({_lista_sql(RESULTADOS_ACOMPANHAMENTO)})",
            name="ck_acompanhamento_resultado",
        ),
        CheckConstraint(
            "(etapa = 'resultado') = (resultado IS NOT NULL)",
            name="ck_acompanhamento_resultado_so_na_etapa",
        ),
        CheckConstraint(
            f"motivo IS NULL OR motivo IN ({_lista_sql(MOTIVOS_PERDA)})",
            name="ck_acompanhamento_motivo",
        ),
        CheckConstraint(
            "motivo IS NULL OR resultado = 'perdemos'",
            name="ck_acompanhamento_motivo_so_perdemos",
        ),
        CheckConstraint(
            f"observacao IS NULL OR char_length(observacao) <= {OBSERVACAO_MAX}",
            name="ck_acompanhamento_observacao_curta",
        ),
        CheckConstraint(
            "observacao IS NULL OR etapa = 'resultado'",
            name="ck_acompanhamento_observacao_so_resultado",
        ),
    )

    fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    id_na_fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    etapa: Mapped[str] = mapped_column(Text)
    resultado: Mapped[str | None] = mapped_column(Text)
    motivo: Mapped[str | None] = mapped_column(Text)
    observacao: Mapped[str | None] = mapped_column(Text)
    alterado_por: Mapped[str] = mapped_column(Text)
    alterado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ChecklistItem(Base):
    """Item do checklist de um edital: lista livre da empresa, sem FK para `edital`.

    `criado_em` só entra na inserção: é a ordem da lista (marcar e desmarcar não a muda).
    """

    __tablename__ = "checklist_item"
    __table_args__ = (
        CheckConstraint(
            f"char_length(item) BETWEEN 1 AND {ITEM_CHECKLIST_MAX}",
            name="ck_checklist_item_tamanho",
        ),
    )

    fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    id_na_fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    item: Mapped[str] = mapped_column(Text, primary_key=True)
    feito: Mapped[bool] = mapped_column(Boolean)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    alterado_por: Mapped[str] = mapped_column(Text)
    alterado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# Ações no edital (UI nova, fase 2): ver depois, anotações e "a análise está errada".
ANOTACAO_MAX = 1000
CAMPO_CONTESTACAO_MAX = 80
TRECHO_CONTESTACAO_MAX = 500
TEXTO_CONTESTACAO_MAX = 500
TIPOS_CONTESTACAO = ("errado", "faltou")


class EditalAdiado(Base):
    """ "Ver depois": o edital sem triagem fica fora da fila de decisão até o dia `ate`.

    Uma linha por edital, da empresa (como a triagem) e sem FK para `edital`. A linha vencida
    fica guardada e não vale nada: quem decide é a consulta (`radar.editais.filtro`).
    """

    __tablename__ = "edital_adiado"

    fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    id_na_fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    # Dia de Brasília em que o edital volta para a fila (nesse dia ele já está de volta).
    ate: Mapped[date] = mapped_column(Date)
    por: Mapped[str] = mapped_column(Text)
    em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class EditalAnotacao(Base):
    """Anotação livre da empresa num edital. Sem FK para `edital`.

    `por` é o e-mail de quem escreveu (a API só mostra a parte antes do `@`); `por_sub` é o
    `sub` do JWT, que decide quem pode apagar.
    """

    __tablename__ = "edital_anotacao"
    __table_args__ = (
        CheckConstraint(
            f"char_length(texto) BETWEEN 1 AND {ANOTACAO_MAX}", name="ck_edital_anotacao_tamanho"
        ),
        Index("ix_edital_anotacao_edital", "fonte", "id_na_fonte", "em"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    fonte: Mapped[str] = mapped_column(Text)
    id_na_fonte: Mapped[str] = mapped_column(Text)
    texto: Mapped[str] = mapped_column(Text)
    por: Mapped[str] = mapped_column(Text)
    por_sub: Mapped[str] = mapped_column(Text)
    em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AnaliseContestacao(Base):
    """ "A análise está errada": registro da empresa sobre um ponto da análise por IA.

    Ancorado no edital, no `campo` e no `trecho` (nunca no id da análise): a análise refeita
    continua mostrando o registro. `errado`: o que a análise leu não confere; `faltou`: o edital
    exige algo que ela não trouxe. Não muda veredito; sem FK para `edital`.
    """

    __tablename__ = "analise_contestacao"
    __table_args__ = (
        CheckConstraint(
            f"char_length(campo) BETWEEN 1 AND {CAMPO_CONTESTACAO_MAX}",
            name="ck_analise_contestacao_campo",
        ),
        CheckConstraint(
            f"char_length(trecho) <= {TRECHO_CONTESTACAO_MAX}",
            name="ck_analise_contestacao_trecho",
        ),
        CheckConstraint(
            f"tipo IN ({_lista_sql(TIPOS_CONTESTACAO)})", name="ck_analise_contestacao_tipo"
        ),
        CheckConstraint(
            f"texto IS NULL OR char_length(texto) BETWEEN 1 AND {TEXTO_CONTESTACAO_MAX}",
            name="ck_analise_contestacao_texto",
        ),
        Index("ix_analise_contestacao_edital", "fonte", "id_na_fonte", "em"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    fonte: Mapped[str] = mapped_column(Text)
    id_na_fonte: Mapped[str] = mapped_column(Text)
    campo: Mapped[str] = mapped_column(Text)
    # Vazio quando o ponto não tem trecho (item sem trecho, ou `faltou` só com o texto).
    trecho: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text)
    texto: Mapped[str | None] = mapped_column(Text)
    por: Mapped[str] = mapped_column(Text)
    por_sub: Mapped[str] = mapped_column(Text)
    em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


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


# Visões salvas da lista (UI nova, fase 2).
NOME_VISAO_MAX = 40
CONSULTA_VISAO_MAX = 500


class VisaoSalva(Base):
    """Um recorte da lista que o usuário guardou com um nome; dele (`sub` do JWT), como a
    preferência, e não da empresa.

    `chave` é o nome sem distinção de maiúsculas (`radar.editais.visoes`): com o `sub`, garante
    um nome só por usuário. `nome` é a grafia mostrada. `consulta` é a query string da lista,
    validada e normalizada pela API.
    """

    __tablename__ = "visao_salva"
    __table_args__ = (
        CheckConstraint("char_length(chave) >= 1", name="ck_visao_salva_chave"),
        CheckConstraint(
            f"char_length(nome) BETWEEN 1 AND {NOME_VISAO_MAX}", name="ck_visao_salva_nome"
        ),
        CheckConstraint(
            f"char_length(consulta) <= {CONSULTA_VISAO_MAX}", name="ck_visao_salva_consulta"
        ),
    )

    sub: Mapped[str] = mapped_column(Text, primary_key=True)
    chave: Mapped[str] = mapped_column(Text, primary_key=True)
    nome: Mapped[str] = mapped_column(Text)
    consulta: Mapped[str] = mapped_column(Text)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ResumoEnviado(Base):
    """Um resumo diário por destinatário e dia (Brasília): a trava contra envio duplo.

    A linha entra na mesma transação do envio e só é commitada depois do SES aceitar; falha do
    envio desfaz a linha e a próxima execução tenta de novo. Só a CLI (dono do banco) escreve:
    `radar_api` não tem grant.
    """

    __tablename__ = "resumo_enviado"

    dia: Mapped[date] = mapped_column(Date, primary_key=True)
    destinatario: Mapped[str] = mapped_column(Text, primary_key=True)
    enviado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Id do SES (nulo até o envio voltar).
    id_mensagem: Mapped[str | None] = mapped_column(Text)


METODOS_TALVEZ = ("vizinho", "sementes", "centroides")


class TalvezInteresse(Base):
    """Edital fora do filtro de palavras parecido com o que foi triado (`radar talvez calcular`).

    Recalculada inteira a cada rodada. Nunca descarta nada: é só uma lista ordenada por `score`.
    `parecido_*` é o edital triado (ou a semente do filtro) mais parecido; sem FK, como a triagem.
    """

    __tablename__ = "talvez_interesse"
    __table_args__ = (
        CheckConstraint(
            f"metodo IN ({_lista_sql(METODOS_TALVEZ)})", name="ck_talvez_interesse_metodo"
        ),
        Index("ix_talvez_interesse_score", "score"),
    )

    fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    id_na_fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    score: Mapped[float] = mapped_column(REAL)
    similaridade: Mapped[float] = mapped_column(REAL)
    parecido_fonte: Mapped[str] = mapped_column(Text)
    parecido_id_na_fonte: Mapped[str] = mapped_column(Text)
    metodo: Mapped[str] = mapped_column(Text)
    rotulos: Mapped[int] = mapped_column(Integer)
    calculado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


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
