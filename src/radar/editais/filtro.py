"""Filtro dos editais por linha de serviço, UF, modalidade (só PNCP) e prazo."""

import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import (
    ColumnElement,
    FromClause,
    Select,
    String,
    and_,
    case,
    column,
    false,
    func,
    literal,
    literal_column,
    null,
    or_,
    select,
    table,
    true,
    tuple_,
)
from sqlalchemy.dialects.postgresql import JSONB, NUMERIC
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import LateralFromClause

from radar.comum.prazos import SITUACAO_DATA_A_CONFIRMAR
from radar.comum.texto_livre import tem_caractere_invalido
from radar.editais.modelos import (
    MODALIDADE_DISPENSA,
    MODO_DISPENSA_COM_DISPUTA,
    Acompanhamento,
    Edital,
    EditalAdiado,
    Fonte,
    Situacao,
    Triagem,
)
from radar.editais.prioridade import Prioridade
from radar.editais.triagem import TriagemResumo

FUSO = ZoneInfo("America/Sao_Paulo")

FiltroVeredito = Literal["apto", "verificar", "inapto", "sem_analise"]
FiltroTriagem = Literal["avaliando", "participar", "nao_vamos", "sem"]
DIAS_NOVO = 3
# Janelas do painel e da faixa de prazo da prioridade (dias de calendário de Brasília).
DIAS_RETA_FINAL = 7
DIAS_DECIDIR = 20
# A ordem de sempre (faixa de prazo e prazo exato): o padrão de `filtrar`.
PRIORIDADE_PADRAO = Prioridade()

# `editais` não importa `analise`: lê a tabela só pelo nome e pelas colunas usadas.
_ANALISE = table(
    "analise_edital",
    column("id"),
    column("fonte"),
    column("id_na_fonte"),
    column("modelo"),
    column("criada_em"),
    column("veredito"),
    column("comparacao", JSONB),
    column("valor_estimado_edital", NUMERIC()),
    column("orcamento_sigiloso"),
    column("municipio_edital"),
)

_CAMINHO_VERIFICAR: Any = literal_column("""'$.itens[*] ? (@.situacao == "verificar").campo'""")


@dataclass(frozen=True)
class Recorte:
    """Recorte da Lista: prazo em dias de calendário, novos, vereditos e triagem.

    `vereditos` e `triagens` vazios = todos, mas o padrão esconde "Não vamos"
    (`incluir_nao_vamos` traz de volta quando não há `triagens`). A triagem `sem` é a fila de
    decisão: não traz o edital adiado ("ver depois") que está fora dela (`fora_da_fila`).
    `adiados`: só os que têm adiamento valendo (`adiado_ate` preenchido).
    """

    encerra_em_dias: int | None = None
    novos: bool = False
    vereditos: frozenset[str] = frozenset()
    triagens: frozenset[str] = frozenset()
    incluir_nao_vamos: bool = False
    adiados: bool = False


@dataclass(frozen=True)
class Dispensa:
    """Dispensa eletrônica do PNCP que entra na lista: com disputa e valor da fonte ≥ mínimo."""

    modalidades: list[int]
    valor_minimo: Decimal


@dataclass(frozen=True)
class Regra:
    """Termos ambíguos de uma linha: contam só com contexto e sem nenhum termo de fora.

    `contexto` None = o `contexto` padrão dos critérios; vazio = não exige contexto (só o
    `fora` vale). `fora` soma-se ao `contexto_fora` dos critérios.
    """

    linha: str
    termos: list[str]
    contexto: list[str] | None = None
    fora: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Criterios:
    """Linhas de serviço, UFs e modalidades do filtro.

    `linhas`: termos que bastam sozinhos. `regras`: termos ambíguos (fraude, supressão,
    pavimento...) que só contam com um termo de contexto (o da regra ou `contexto`, de
    saneamento) e sem termo de fora (o da regra e `contexto_fora`, como "água mineral").
    `dispensa`: as dispensas eletrônicas que entram (None: não).
    """

    linhas: dict[str, list[str]]
    ufs: list[str]
    modalidades: list[int]
    regras: list[Regra] = field(default_factory=list)
    contexto: list[str] = field(default_factory=list)
    contexto_fora: list[str] = field(default_factory=list)
    dispensa: Dispensa | None = None

    @property
    def modalidades_coleta(self) -> list[int]:
        """As modalidades que a coleta do PNCP pede: as do filtro e as da dispensa."""
        extras = [] if self.dispensa is None else self.dispensa.modalidades
        return [*self.modalidades, *(m for m in extras if m not in self.modalidades)]

    def termos_da_linha(self, nome: str) -> list[str]:
        """Os termos soltos e os das regras da linha (sem contexto): para casamento por
        substring onde o contexto não se aplica (processos da Compesa no TCE-PE)."""
        return [*self.linhas[nome], *(t for r in self.regras if r.linha == nome for t in r.termos)]

    def termos_sem_contexto(self) -> dict[str, list[str]]:
        """Por linha: os termos soltos e os das regras que não exigem contexto (`contexto = []`,
        só o `fora`), como vazamento e religação. Para quem busca por frase e aplica o próprio
        contexto de saneamento (diários oficiais do Querido Diário)."""
        return {
            nome: [
                *termos,
                *(t for r in self.regras if r.linha == nome and r.contexto == [] for t in r.termos),
            ]
            for nome, termos in self.linhas.items()
        }

    def todos_os_termos(self) -> list[str]:
        """Todos os termos (soltos e das regras): superconjunto para pré-filtro."""
        termos = {t for lista in self.linhas.values() for t in lista}
        termos |= {t for regra in self.regras for t in regra.termos}
        return sorted(termos)

    # Só a coleta de contratos (`[contratos]` do filtro.toml): termos a mais por linha, termos
    # que casam sem linha e exclusões.
    contratos_extras: list[str] = field(default_factory=list)
    contratos_linhas: dict[str, list[str]] = field(default_factory=dict)
    contratos_exclusoes: list[str] = field(default_factory=list)
    contratos_exclusoes_fracas: list[str] = field(default_factory=list)


SEPARADOR_ID = "~"


def id_publico(fonte: str, id_na_fonte: str) -> str:
    """Id único entre as fontes: `<fonte>~<id_na_fonte>` (o id da fonte pode ter `/`)."""
    return f"{fonte}{SEPARADOR_ID}{id_na_fonte}"


def separar_id_publico(valor: str) -> tuple[Fonte, str] | None:
    """O inverso de `id_publico`; None se a fonte for desconhecida ou o id vier vazio.

    Também None com NUL ou substituto solto no id (chegam pela URL, `%00`): nenhum edital tem
    id assim, e o Postgres estoura `DataError` ao comparar em vez de não achar."""
    fonte, separador, id_na_fonte = valor.partition(SEPARADOR_ID)
    if not separador or not id_na_fonte or fonte not in Fonte.__members__:
        return None
    if tem_caractere_invalido(id_na_fonte):
        return None
    return Fonte(fonte), id_na_fonte


@dataclass(frozen=True)
class EditalResumo:
    fonte: str
    id_na_fonte: str
    objeto: str
    orgao_nome: str
    uf: str | None
    municipio: str | None
    modalidade_id: int | None
    modalidade_nome: str
    valor_estimado: Decimal | None
    data_encerramento_proposta: datetime | None
    link_origem: str | None
    linhas: list[str]
    veredito: str | None
    motivo_verificar: str | None
    primeiro_visto_em: datetime | None
    triagem: TriagemResumo | None
    prazo_a_confirmar: bool
    # `valor_estimado` e `municipio` são os da fonte; nulos lá, os que a análise tirou do edital
    # (estes marcam quando foi assim). Sigiloso: sem valor nenhum, e o edital diz que é sigiloso.
    valor_do_edital: bool = field(default=False, kw_only=True)
    municipio_do_edital: bool = field(default=False, kw_only=True)
    orcamento_sigiloso: bool = field(default=False, kw_only=True)
    # Última mudança gravada em `edital_mudanca` (o selo "Alterado" do front).
    mudou_em: datetime | None = field(default=None, kw_only=True)
    # "Ver depois" valendo: o dia de Brasília em que o edital volta para a fila. Nulo sem
    # adiamento, com a data já alcançada ou em leitura feita sem `agora`.
    adiado_ate: date | None = field(default=None, kw_only=True)
    # Etapa depois de "Vamos participar" (`proposta_enviada` ou `resultado`), da linha de
    # `acompanhamento`; nula sem etapa gravada. Com ela a triagem não muda (`TriagemComEtapa`).
    etapa: str | None = field(default=None, kw_only=True)

    @property
    def id_publico(self) -> str:
        return id_publico(self.fonte, self.id_na_fonte)


@dataclass(frozen=True)
class EditalDetalhe(EditalResumo):
    orgao_cnpj: str | None
    situacao_nome: str
    situacao_normalizada: Situacao
    data_publicacao: datetime | None
    data_abertura_proposta: datetime | None


def carregar_criterios(caminho: Path) -> Criterios:
    with caminho.open("rb") as arquivo:
        dados = tomllib.load(arquivo)
    linhas = {nome: list(termos) for nome, termos in dados["linhas"].items()}
    regras = [
        Regra(
            linha=str(r["linha"]),
            termos=list(r["termos"]),
            contexto=None if "contexto" not in r else list(r["contexto"]),
            fora=list(r.get("fora", [])),
        )
        for r in dados.get("regras", [])
    ]
    sobrando = sorted({r.linha for r in regras} - set(linhas))
    if sobrando:
        raise ValueError(f"regra de linha desconhecida: {', '.join(sobrando)}")
    contexto = list(dados.get("contexto", []))
    if any(r.contexto is None for r in regras) and not contexto:
        raise ValueError("regra sem contexto próprio e sem a lista contexto")
    secao = dados.get("dispensa", {})
    dispensa = (
        Dispensa(
            modalidades=list(secao.get("modalidades", [MODALIDADE_DISPENSA])),
            valor_minimo=Decimal(str(secao.get("valor_minimo", 0))),
        )
        if secao.get("ativa", False)
        else None
    )
    contratos = dados.get("contratos", {})
    return Criterios(
        linhas=linhas,
        ufs=list(dados["ufs"]),
        modalidades=list(dados["modalidades"]),
        regras=regras,
        contexto=contexto,
        contexto_fora=list(dados.get("contexto_fora", [])),
        dispensa=dispensa,
        contratos_extras=list(contratos.get("termos_extras", [])),
        contratos_linhas={n: list(t) for n, t in contratos.get("linhas", {}).items()},
        contratos_exclusoes=list(contratos.get("exclusoes", [])),
        contratos_exclusoes_fracas=list(contratos.get("exclusoes_fracas", [])),
    )


def _casa_termos(termos: list[str]) -> ColumnElement[bool]:
    """Expressão `busca @@ (frase1 || frase2 ...)`; cada termo é uma busca de frase."""
    if not termos:
        return false()
    frases = [func.phraseto_tsquery("portuguese", func.radar_unaccent(t)) for t in termos]
    consulta: Any = frases[0]
    for frase in frases[1:]:
        consulta = consulta.op("||")(frase)
    return Edital.busca.op("@@")(consulta)


# Prazo nulo que a fonte sabe ter mudado (adiamento sem a data nova): o sinal é a situação
# original (`radar.comum.prazos`), sem coluna nova. Só de edital aberto.
_PRAZO_A_CONFIRMAR = and_(
    Edital.situacao_normalizada == "aberta",
    Edital.data_encerramento_proposta.is_(None),
    Edital.situacao_original == SITUACAO_DATA_A_CONFIRMAR,
)

_COLUNAS_RESUMO: list[Any] = [
    Edital.fonte,
    Edital.id_na_fonte,
    Edital.objeto,
    Edital.orgao_nome,
    Edital.uf,
    Edital.modalidade_id,
    Edital.modalidade_nome,
    Edital.data_encerramento_proposta,
    Edital.link_origem,
    Edital.primeiro_visto_em,
    _PRAZO_A_CONFIRMAR.label("prazo_a_confirmar"),
    Edital.mudou_em,
]


def _casa_regra(criterios: Criterios, regra: Regra) -> ColumnElement[bool]:
    condicoes = [_casa_termos(regra.termos)]
    if regra.contexto is None:
        # Contexto de saneamento: o portal da companhia (Sanepar, Compesa...) já é o contexto.
        condicoes.append(or_(_casa_termos(criterios.contexto), Edital.fonte != Fonte.pncp.value))
    elif regra.contexto:
        condicoes.append(_casa_termos(regra.contexto))
    fora = [*regra.fora, *criterios.contexto_fora]
    if fora:
        condicoes.append(_casa_termos(fora).is_(false()))
    return and_(*condicoes)


def _casa_linha(criterios: Criterios, nome: str) -> ColumnElement[bool]:
    """Termo solto da linha (sem termo de `contexto_fora`), ou alguma regra da linha (termo +
    contexto, sem termo de fora)."""
    soltos = _casa_termos(criterios.linhas[nome])
    if criterios.contexto_fora:
        soltos = and_(soltos, _casa_termos(criterios.contexto_fora).is_(false()))
    regras = [_casa_regra(criterios, r) for r in criterios.regras if r.linha == nome]
    return or_(soltos, *regras) if regras else soltos


def _casamentos(criterios: Criterios) -> list[ColumnElement[bool]]:
    return [_casa_linha(criterios, nome) for nome in criterios.linhas]


def _rotulos(casamentos: list[ColumnElement[bool]]) -> list[Any]:
    """Uma coluna booleana `linha_<i>` por linha de serviço: o edital casa com ela?"""
    return [c.label(f"linha_{i}") for i, c in enumerate(casamentos)]


# Valor da fonte ≤ 0 é "sem valor" (o PNCP manda 0 em orçamento sigiloso; o histórico já trata
# assim em `faixa_de_valor`): não vale como valor nem impede o do edital.
_VALOR_DA_FONTE: ColumnElement[Any] = case(
    (Edital.valor_estimado > 0, Edital.valor_estimado), else_=null()
)
_MUNICIPIO_DA_FONTE: ColumnElement[Any] = func.nullif(func.btrim(Edital.municipio), "")


def valor_efetivo(lateral: LateralFromClause | None) -> ColumnElement[Any]:
    """O valor estimado da fonte (> 0); sem ele, o que a análise mais nova tirou do edital."""
    if lateral is None:
        return _VALOR_DA_FONTE
    return func.coalesce(_VALOR_DA_FONTE, lateral.c.valor_estimado_edital)


def _colunas_dados(lateral: LateralFromClause | None) -> list[Any]:
    """Valor e município efetivos (fonte, senão edital) e de onde vieram."""
    if lateral is None:
        return [
            valor_efetivo(None).label("valor_estimado"),
            _MUNICIPIO_DA_FONTE.label("municipio"),
            false().label("valor_do_edital"),
            false().label("municipio_do_edital"),
            false().label("orcamento_sigiloso"),
        ]
    sem_valor_da_fonte = _VALOR_DA_FONTE.is_(None)
    return [
        valor_efetivo(lateral).label("valor_estimado"),
        func.coalesce(_MUNICIPIO_DA_FONTE, lateral.c.municipio_edital).label("municipio"),
        and_(sem_valor_da_fonte, lateral.c.valor_estimado_edital.is_not(None)).label(
            "valor_do_edital"
        ),
        and_(_MUNICIPIO_DA_FONTE.is_(None), lateral.c.municipio_edital.is_not(None)).label(
            "municipio_do_edital"
        ),
        and_(
            sem_valor_da_fonte,
            lateral.c.valor_estimado_edital.is_(None),
            lateral.c.orcamento_sigiloso.is_(True),
        ).label("orcamento_sigiloso"),
    ]


_CHAVES_DADOS = (
    "valor_estimado",
    "municipio",
    "valor_do_edital",
    "municipio_do_edital",
    "orcamento_sigiloso",
)


def _colunas_analise(modelo: str | None) -> tuple[list[Any], LateralFromClause | None]:
    """Colunas `veredito` e `motivo_verificar` da análise mais nova do modelo, valor e município
    efetivos (`_colunas_dados`) e o lateral."""
    if modelo is None:
        colunas = [null().label("veredito"), null().label("motivo_verificar")]
        return [*colunas, *_colunas_dados(None)], None
    ultima = (
        select(
            _ANALISE.c.veredito,
            _ANALISE.c.comparacao,
            _ANALISE.c.valor_estimado_edital,
            _ANALISE.c.orcamento_sigiloso,
            _ANALISE.c.municipio_edital,
        )
        .where(
            _ANALISE.c.fonte == Edital.fonte,
            _ANALISE.c.id_na_fonte == Edital.id_na_fonte,
            _ANALISE.c.modelo == modelo,
        )
        .order_by(_ANALISE.c.criada_em.desc(), _ANALISE.c.id.desc())
        .limit(1)
        .lateral("ultima")
    )
    motivo = func.jsonb_path_query_first(ultima.c.comparacao, _CAMINHO_VERIFICAR).op("#>>")(
        literal_column("'{}'")
    )
    colunas = [ultima.c.veredito.label("veredito"), motivo.label("motivo_verificar")]
    return [*colunas, *_colunas_dados(ultima)], ultima


# A triagem e a etapa que vem depois dela: quem lê o resumo por `_origem` leva as duas (o
# "talvez interesse" inclusive, que reusa esta lista e `_campos_resumo`).
_COLUNAS_TRIAGEM: list[Any] = [
    Triagem.estado.label("triagem_estado"),
    Triagem.motivo.label("triagem_motivo"),
    Triagem.alterado_por.label("triagem_alterado_por"),
    Triagem.alterado_em.label("triagem_alterado_em"),
    Acompanhamento.etapa.label("etapa"),
]


def _origem(lateral: LateralFromClause | None) -> FromClause:
    """`edital` com a triagem, o adiamento e a etapa de acompanhamento (LEFT JOIN pela chave
    primária de cada uma: no máximo uma linha por edital, em tabelas pequenas) e, se houver, o
    lateral da análise."""
    origem: FromClause = (
        Edital.__table__.outerjoin(
            Triagem.__table__,
            and_(Triagem.fonte == Edital.fonte, Triagem.id_na_fonte == Edital.id_na_fonte),
        )
        .outerjoin(
            EditalAdiado.__table__,
            and_(
                EditalAdiado.fonte == Edital.fonte, EditalAdiado.id_na_fonte == Edital.id_na_fonte
            ),
        )
        .outerjoin(
            Acompanhamento.__table__,
            and_(
                Acompanhamento.fonte == Edital.fonte,
                Acompanhamento.id_na_fonte == Edital.id_na_fonte,
            ),
        )
    )
    return origem if lateral is None else origem.outerjoin(lateral, true())


def limite_encerra_em(agora: datetime, dias: int) -> datetime:
    """Limite exclusivo (Brasília, sem fuso) de "encerra em até `dias` dias de calendário".

    O dia `hoje + dias` entra inteiro (até 23:59); 00:00 do dia seguinte já não.
    """
    hoje = agora.astimezone(FUSO).date()
    return datetime.combine(hoje, time()) + timedelta(days=dias + 1)


def _hoje(agora: datetime) -> date:
    return agora.astimezone(FUSO).date()


def _coluna_adiado(agora: datetime | None) -> Any:
    """`adiado_ate`: o dia de volta do "ver depois" enquanto ele vale (`ate` depois de hoje, em
    Brasília). A regra mora na consulta: passada a data o edital volta sozinho, sem job, e a
    linha vencida não vale nada. Sem `agora` (leitura que não mostra o adiamento), nulo."""
    if agora is None:
        return null().label("adiado_ate")
    return case((EditalAdiado.ate > _hoje(agora), EditalAdiado.ate), else_=null()).label(
        "adiado_ate"
    )


def _na_fila(agora: datetime) -> ColumnElement[bool]:
    """O contrário de `fora_da_fila`, em SQL: sem adiamento, com a data de volta alcançada ou
    encerrando em até `DIAS_RETA_FINAL` dias. Prazo nulo (data a confirmar) não é reta final:
    a comparação dá nulo e o adiado continua fora."""
    return or_(
        EditalAdiado.ate.is_(None),
        EditalAdiado.ate <= _hoje(agora),
        Edital.data_encerramento_proposta < limite_encerra_em(agora, DIAS_RETA_FINAL),
    )


def fora_da_fila(edital: EditalResumo, agora: datetime) -> bool:
    """O edital está adiado ("ver depois") e por isso fora da fila de decisão: das seções
    Decidir e Mais adiante do painel, dos contadores delas e do filtro `triagem=sem`.

    Salvo se encerra em até `DIAS_RETA_FINAL` dias de calendário: aí ele volta, mesmo com a data
    de volta no futuro (adiar não pode fazer perder o prazo). A mesma regra de `_na_fila`, para
    o contador do painel e a Lista filtrada darem o mesmo número.
    """
    if edital.adiado_ate is None:
        return False
    prazo = edital.data_encerramento_proposta
    return prazo is None or prazo >= limite_encerra_em(agora, DIAS_RETA_FINAL)


def _condicoes_recorte(
    recorte: Recorte, agora: datetime, veredito: ColumnElement[Any]
) -> list[ColumnElement[bool]]:
    condicoes: list[ColumnElement[bool]] = []
    if recorte.encerra_em_dias is not None:
        condicoes.append(
            Edital.data_encerramento_proposta < limite_encerra_em(agora, recorte.encerra_em_dias)
        )
    if recorte.novos:
        condicoes.append(Edital.primeiro_visto_em >= agora - timedelta(days=DIAS_NOVO))
    if recorte.vereditos:
        nomes = [v for v in recorte.vereditos if v != "sem_analise"]
        opcoes: list[ColumnElement[bool]] = [veredito.in_(nomes)] if nomes else []
        if "sem_analise" in recorte.vereditos:
            opcoes.append(veredito.is_(None))
        condicoes.append(or_(*opcoes))
    if recorte.triagens:
        estados = [t for t in recorte.triagens if t != "sem"]
        escolhas: list[ColumnElement[bool]] = [Triagem.estado.in_(estados)] if estados else []
        if "sem" in recorte.triagens:
            escolhas.append(and_(Triagem.estado.is_(None), _na_fila(agora)))
        condicoes.append(or_(*escolhas))
    elif not recorte.incluir_nao_vamos:
        condicoes.append(Triagem.estado.is_distinct_from("nao_vamos"))
    if recorte.adiados:
        condicoes.append(EditalAdiado.ate > _hoje(agora))
    return condicoes


def _campos_resumo(linha: Any, criterios: Criterios) -> dict[str, Any]:
    campos = {coluna.key: linha._mapping[coluna.key] for coluna in _COLUNAS_RESUMO}
    campos["veredito"] = linha._mapping["veredito"]
    campos["motivo_verificar"] = linha._mapping["motivo_verificar"]
    mapa = linha._mapping
    campos.update({chave: mapa[chave] for chave in _CHAVES_DADOS})
    campos["adiado_ate"] = mapa["adiado_ate"]
    campos["etapa"] = mapa["etapa"]
    campos["triagem"] = (
        None
        if mapa["triagem_estado"] is None
        else TriagemResumo(
            mapa["triagem_estado"],
            mapa["triagem_motivo"],
            mapa["triagem_alterado_por"],
            mapa["triagem_alterado_em"],
        )
    )
    campos["linhas"] = [
        nome for i, nome in enumerate(criterios.linhas) if linha._mapping[f"linha_{i}"]
    ]
    return campos


def _faixa_prazo(
    prioridade: Prioridade, agora: datetime, veredito: ColumnElement[Any], valor: ColumnElement[Any]
) -> list[ColumnElement[Any]]:
    """Prazo exato, do que encerra antes (prazo nulo por último).

    Data exata e não faixa: com faixas, "encerra amanhã" ficava atrás de um de 7 dias que
    ganhava em aderência ou valor (02/12/2026)."""
    return [Edital.data_encerramento_proposta.asc().nulls_last()]


def _faixa_aderencia(
    prioridade: Prioridade, agora: datetime, veredito: ColumnElement[Any], valor: ColumnElement[Any]
) -> list[ColumnElement[Any]]:
    """Apto; verificar; sem análise; inapto."""
    return [
        case(
            (veredito == "apto", 0),
            (veredito == "verificar", 1),
            (veredito == "inapto", 3),
            else_=2,
        )
    ]


def _faixa_valor(
    prioridade: Prioridade, agora: datetime, veredito: ColumnElement[Any], valor: ColumnElement[Any]
) -> list[ColumnElement[Any]]:
    """Com `valor_maximo_obra`: cabe (igual cabe), do maior valor para o menor; acima; sem valor.

    A faixa vem primeiro e o valor só ordena dentro de "cabe": fora dela a chave é nula,
    o que empata e deixa o desempate para os próximos critérios. Sem `valor_maximo_obra`:
    com valor, do maior para o menor; sem valor por último. `valor` é o efetivo
    (`valor_efetivo`: o da fonte, senão o tirado do edital) em todas as leituras.
    """
    if prioridade.valor_maximo_obra is None:
        return [case((valor.is_not(None), 0), else_=1), valor.desc().nulls_last()]
    maximo: ColumnElement[Any] = literal(prioridade.valor_maximo_obra, NUMERIC())
    faixa = case((valor <= maximo, 0), (valor > maximo, 1), else_=2)
    maior_primeiro = case((valor <= maximo, valor), else_=None).desc().nulls_last()
    return [faixa, maior_primeiro]


def _faixa_local(
    prioridade: Prioridade, agora: datetime, veredito: ColumnElement[Any], valor: ColumnElement[Any]
) -> list[ColumnElement[Any]]:
    """UF igual a `uf_sede`; outras (UF nula entra em outras)."""
    return [case((Edital.uf == literal(prioridade.uf_sede, String()), 0), else_=1)]


# Dicionário fixo: o critério só escolhe as expressões (faixa e, se houver, chave contínua);
# UF e valor entram como parâmetros ligados.
_Faixa = Callable[
    [Prioridade, datetime, ColumnElement[Any], ColumnElement[Any]], list[ColumnElement[Any]]
]
_FAIXAS: dict[str, _Faixa] = {
    "prazo": _faixa_prazo,
    "aderencia": _faixa_aderencia,
    "valor": _faixa_valor,
    "local": _faixa_local,
}


def _ordenacao(
    prioridade: Prioridade,
    agora: datetime,
    veredito: ColumnElement[Any],
    valor: ColumnElement[Any] | None = None,
) -> list[ColumnElement[Any]]:
    """As faixas na ordem da prioridade, depois prazo exato (nulo por último), fonte e id.

    `valor` é o da faixa de valor; sem ele, o da fonte."""
    valor = valor_efetivo(None) if valor is None else valor
    faixas: list[ColumnElement[Any]] = [
        expressao
        for criterio in prioridade.ordem
        for expressao in _FAIXAS[criterio](prioridade, agora, veredito, valor)
    ]
    return [
        *faixas,
        Edital.data_encerramento_proposta.asc().nulls_last(),
        Edital.fonte.asc(),
        Edital.id_na_fonte.asc(),
    ]


def _modalidade_aceita(criterios: Criterios) -> ColumnElement[bool]:
    """As modalidades do filtro.toml são códigos do PNCP; as outras fontes passam direto.

    Dispensa (se ligada): só com disputa (dispensa eletrônica) e valor da fonte ≥ o mínimo.
    """
    aceitas: ColumnElement[bool] = Edital.modalidade_id.in_(criterios.modalidades)
    dispensa = criterios.dispensa
    if dispensa is not None and dispensa.modalidades:
        aceitas = or_(
            aceitas,
            and_(
                Edital.modalidade_id.in_(dispensa.modalidades),
                Edital.bruto["modoDisputaId"].as_integer() == MODO_DISPENSA_COM_DISPUTA,
                _VALOR_DA_FONTE >= literal(dispensa.valor_minimo, NUMERIC()),
            ),
        )
    return or_(Edital.fonte != Fonte.pncp.value, aceitas)


def _aberto(agora: datetime) -> ColumnElement[bool]:
    """Aberto = situação normalizada `aberta` e prazo no futuro (Brasília).

    Prazo nulo não é, salvo o "data a confirmar" (`_PRAZO_A_CONFIRMAR`): adiado sem a data nova
    continua na lista (ordenado por último), em vez de sumir.
    """
    agora_brasilia = agora.astimezone(FUSO).replace(tzinfo=None)
    return or_(
        and_(
            Edital.situacao_normalizada == "aberta",
            Edital.data_encerramento_proposta > agora_brasilia,
        ),
        _PRAZO_A_CONFIRMAR,
    )


def _montar_consulta(
    criterios: Criterios,
    agora: datetime,
    somente_abertos: bool,
    limite: int | None,
    modelo_analise: str | None,
    recorte: Recorte,
    prioridade: Prioridade,
    incluir_triados: bool = True,
) -> Select[tuple[Any, ...]]:
    casamentos = _casamentos(criterios)
    # Triado é decisão explícita e vale mais que palavra: o edital marcado a partir do "talvez
    # interesse" (fora dos termos) continua no Painel e na Lista.
    entra = [*casamentos, Triagem.estado.is_not(None)] if incluir_triados else casamentos
    colunas, lateral = _colunas_analise(modelo_analise)
    veredito = null() if lateral is None else lateral.c.veredito
    # Só as colunas do EditalResumo: `bruto` e `busca` são pesados e não são lidos aqui.
    consulta = (
        select(
            *_COLUNAS_RESUMO,
            *_COLUNAS_TRIAGEM,
            _coluna_adiado(agora),
            *colunas,
            *_rotulos(casamentos),
        )
        .select_from(_origem(lateral))
        .where(or_(*entra) if entra else false())
        .where(Edital.uf.in_(criterios.ufs))
        .where(_modalidade_aceita(criterios))
        .where(*_condicoes_recorte(recorte, agora, veredito))
        .order_by(*_ordenacao(prioridade, agora, veredito, valor_efetivo(lateral)))
    )
    if limite is not None:
        consulta = consulta.limit(limite)
    if somente_abertos:
        consulta = consulta.where(_aberto(agora))
    return consulta


def filtrar(
    sessao: Session,
    criterios: Criterios,
    agora: datetime,
    somente_abertos: bool = True,
    limite: int | None = 200,
    modelo_analise: str | None = None,
    recorte: Recorte = Recorte(),
    prioridade: Prioridade = PRIORIDADE_PADRAO,
    incluir_triados: bool = True,
) -> list[EditalResumo]:
    """Editais das linhas de serviço, ordenados pela prioridade antes do `limite`.

    Com `incluir_triados`, entra também o edital triado que não casa com nenhum termo (UF,
    modalidade e recorte continuam valendo). Quem filtra por uma linha passa False.
    """
    consulta = _montar_consulta(
        criterios,
        agora,
        somente_abertos,
        limite,
        modelo_analise,
        recorte,
        prioridade,
        incluir_triados,
    )
    linhas = sessao.execute(consulta)
    return [EditalResumo(**_campos_resumo(linha, criterios)) for linha in linhas]


_COLUNAS_DETALHE: list[Any] = [
    Edital.orgao_cnpj,
    Edital.situacao_original.label("situacao_nome"),
    Edital.situacao_normalizada,
    Edital.data_publicacao,
    Edital.data_abertura_proposta,
]


def _detalhe(linha: Any, criterios: Criterios) -> EditalDetalhe:
    return EditalDetalhe(
        **_campos_resumo(linha, criterios),
        **{coluna.key: linha._mapping[coluna.key] for coluna in _COLUNAS_DETALHE},
    )


def obter_edital(
    sessao: Session,
    fonte: str,
    id_na_fonte: str,
    criterios: Criterios,
    modelo_analise: str | None = None,
    agora: datetime | None = None,
) -> EditalDetalhe | None:
    """Um edital pela chave, com as linhas que casam (mesma regra de `filtrar`).

    Não aplica UF, modalidade nem prazo: quem pede um edital pela chave o recebe. `adiado_ate`
    só vem com `agora` (quem não mostra o "ver depois" não precisa passar).
    """
    colunas, lateral = _colunas_analise(modelo_analise)
    consulta = (
        select(
            *_COLUNAS_RESUMO,
            *_COLUNAS_TRIAGEM,
            _coluna_adiado(agora),
            *colunas,
            *_COLUNAS_DETALHE,
            *_rotulos(_casamentos(criterios)),
        )
        .select_from(_origem(lateral))
        .where(Edital.fonte == fonte, Edital.id_na_fonte == id_na_fonte)
    )
    linha = sessao.execute(consulta).first()
    return None if linha is None else _detalhe(linha, criterios)


def obter_editais_nas_ufs(
    sessao: Session,
    chaves: list[tuple[str, str]],
    criterios: Criterios,
    modelo_analise: str | None = None,
    com_etapa_de_qualquer_uf: bool = False,
) -> list[EditalDetalhe]:
    """Os editais das `chaves` nas UFs dos critérios, numa consulta só, sem filtro de aberto,
    linha ou modalidade (como `obter_edital`).

    `com_etapa_de_qualquer_uf`: o edital com etapa de acompanhamento vem também de UF fora dos
    critérios (o quadro: a triagem dele fica presa enquanto houver etapa, e é lá que se desfaz).
    """
    if not chaves:
        return []
    na_uf: ColumnElement[bool] = Edital.uf.in_(criterios.ufs)
    if com_etapa_de_qualquer_uf:
        na_uf = or_(na_uf, Acompanhamento.etapa.is_not(None))
    colunas, lateral = _colunas_analise(modelo_analise)
    consulta = (
        select(
            *_COLUNAS_RESUMO,
            *_COLUNAS_TRIAGEM,
            _coluna_adiado(None),
            *colunas,
            *_COLUNAS_DETALHE,
            *_rotulos(_casamentos(criterios)),
        )
        .select_from(_origem(lateral))
        .where(tuple_(Edital.fonte, Edital.id_na_fonte).in_(chaves))
        .where(na_uf)
        .order_by(Edital.data_encerramento_proposta.asc().nulls_last(), Edital.id_na_fonte)
    )
    return [_detalhe(linha, criterios) for linha in sessao.execute(consulta)]


def bruto_do_edital(sessao: Session, fonte: str, id_na_fonte: str) -> dict[str, Any] | None:
    """O registro bruto da fonte (anexos da Sanepar, por exemplo); None se o edital não existe."""
    return sessao.scalar(
        select(Edital.bruto).where(Edital.fonte == fonte, Edital.id_na_fonte == id_na_fonte)
    )


def datas_sessao_dae_jundiai(sessao: Session) -> dict[tuple[str, str], dict[str, Any]]:
    """Cache da data da sessão lida do PDF do edital da DAE Jundiaí, dos editais abertos.

    `{(cdcompra, arquivo do edital): bruto.detalhe.data_sessao_edital}` (sem migração: o valor
    mora no bruto, `{"arquivo", "data": iso | None, "conferido_em": iso}`). Quem decide se a
    entrada ainda vale é o coletor.
    """
    brutos = sessao.scalars(
        select(Edital.bruto).where(
            Edital.fonte == Fonte.dae_jundiai.value, Edital.situacao_normalizada == "aberta"
        )
    )
    datas: dict[tuple[str, str], dict[str, Any]] = {}
    for bruto in brutos:
        lista = bruto.get("lista") if isinstance(bruto, dict) else None
        detalhe = bruto.get("detalhe") if isinstance(bruto, dict) else None
        lido = detalhe.get("data_sessao_edital") if isinstance(detalhe, dict) else None
        if not isinstance(lista, dict) or not isinstance(lido, dict):
            continue
        cdcompra, arquivo = lista.get("cdcompra"), lido.get("arquivo")
        if cdcompra and arquivo:
            datas[(str(cdcompra), str(arquivo))] = lido
    return datas


def listar_abertos(
    sessao: Session,
    criterios: Criterios,
    agora: datetime,
    limite: int,
    modelo_analise: str | None = None,
) -> list[EditalDetalhe]:
    """Editais abertos em qualquer linha (só UF e modalidade dos critérios), por prazo.

    `linhas` vem preenchida quando o edital casa com alguma linha; fica vazia se não.
    """
    colunas, lateral = _colunas_analise(modelo_analise)
    consulta = (
        select(
            *_COLUNAS_RESUMO,
            *_COLUNAS_TRIAGEM,
            _coluna_adiado(None),
            *colunas,
            *_COLUNAS_DETALHE,
            *_rotulos(_casamentos(criterios)),
        )
        .select_from(_origem(lateral))
        .where(Edital.uf.in_(criterios.ufs))
        .where(_modalidade_aceita(criterios))
        .where(_aberto(agora))
        .order_by(Edital.data_encerramento_proposta.asc().nulls_last())
        .limit(limite)
    )
    return [_detalhe(linha, criterios) for linha in sessao.execute(consulta)]
