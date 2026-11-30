"""Contratos do PNCP: varredura por dia de publicação, filtro local e termos (aditivos).

A API de consulta (`/contratos`) só filtra por data de publicação: não há filtro por UF (o
parâmetro `uf` é ignorado) nem por texto. Por isso a coleta lê o dia inteiro em páginas de 500
e guarda só o que casa com as UFs e as linhas do filtro, fora empenhos e compras de material.
O progresso de cada dia fica em `contrato_coleta_dia` (página seguinte, commit por página).

Termos (`/termos` da pncp-api): o PNCP **não** atualiza a vigência do contrato quando sai um
aditivo, então a vigência efetiva vem dos termos: a maior data entre os de prorrogação (um
aditivo só de valor não a reduz). Uma rescisão encerra o contrato (`rescindido_em`), que
continua na lista como oportunidade. Também saem dos termos o número de aditivos, o valor atual
e o fornecedor novo quando um termo o troca.

Cortesia: User-Agent do projeto, uma requisição por vez com pelo menos 1,5 s entre elas (o
PNCP devolve 429 a ~1,1 s), `Retry-After` respeitado e um orçamento de requisições por rodada,
retentativas incluídas.
"""

import logging
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from radar.coleta.historico import _normalizar
from radar.coleta.modelos import Contrato, ContratoColetaDia
from radar.coleta.tcepe import link_tcepe

logger = logging.getLogger(__name__)

FONTE_CONTRATOS = "pncp_contratos"
URL_CONSULTA = "https://pncp.gov.br/api/consulta/v1/contratos"
URL_PNCP_API = "https://pncp.gov.br/pncp-api/v1"
URL_APP = "https://pncp.gov.br/app/contratos"
USER_AGENT = "radar-licitacoes (github.com/augusto-spati/radar-licitacoes)"
TIMEOUT_SEGUNDOS = 90.0
TAMANHO_PAGINA = 500  # aceito em /contratos (o mínimo é 10)
PAUSA_S = 1.5
STATUS_RETENTAVEIS = frozenset({429, 500, 502, 503, 504})
ESPERA_429_S = 30.0
RETRY_AFTER_MAX_S = 300.0  # Retry-After maior que isto: desiste da rodada em vez de esperar
MAX_PAGINAS_DIA = 200  # trava contra totalPaginas absurdo
# Tipos que não são contrato de serviço: 7 Empenho (nota de empenho, vigência de um dia) e, pelo
# nome, comodato, convênio, acordo de cooperação, termo de compromisso e descentralização.
TIPOS_EXCLUIDOS = frozenset({7})
NOMES_TIPO_EXCLUIDOS = (
    "empenho",
    "comodato",
    "convenio",
    "cooperacao",
    "compromisso",
    "descentraliz",
)
# Categorias que não são serviço: 1 Cessão, 2 Compras, 3 Informática (TIC), 5 Locação Imóveis,
# 11 Alienação.
CATEGORIAS_EXCLUIDAS = frozenset({1, 2, 3, 5, 11})


def _palavras(*palavras: str) -> frozenset[str]:
    """As palavras como ficam depois de `_normalizar` (que tira o "e" final: rede → red)."""
    return frozenset(_normalizar(p) for p in palavras)


# Palavra "rede" só conta com contexto de saneamento (fora rede lógica, elétrica, de frio...).
REDE = _normalizar("rede")
CONTEXTO_REDE = _palavras("agua", "esgoto", "coletora", "coletor", "distribuicao", "adutora")
# Palavras de água e esgoto: com "rede" ou "ligacao", casam a linha `redes` sem termo exato.
AGUA_ESGOTO = _palavras("agua", "esgoto")
REDE_OU_LIGACAO = _palavras("rede", "ligacao")
# "religacao" (comercial) só sem energia: religação de energia elétrica não é saneamento.
RELIGACAO = _normalizar("religacao")
SEM_ENERGIA = _palavras("energia", "eletrica", "eletrico")
# Termos de quem nunca teve os termos lidos: até 5 anos para trás (serviço contínuo é
# prorrogado ano a ano, até 10 anos pela Lei 14.133). Releitura: só o que venceu há até 1 ano.
RECUO_TERMOS_NUNCA_LIDOS = timedelta(days=5 * 365)
RECUO_TERMOS_RELEITURA = timedelta(days=365)
REVISAR_TERMOS = timedelta(days=14)
# Rescindidos aparecem na lista (como oportunidade) por este tempo depois da rescisão.
MESES_RESCINDIDOS = 12
MESES_VENCIDOS_TCEPE = 60  # em execução no TCE-PE com data vencida há até 5 anos


class ErroContratos(Exception):
    pass


class OrcamentoEsgotado(Exception):
    """A rodada gastou o limite de requisições; o que falta fica para a próxima."""


@dataclass(frozen=True)
class CriteriosContrato:
    """Linhas (nome → termos), termos extras sem linha, exclusões e as UFs aceitas.

    `linhas` já junta as do filtro de editais com as `[contratos.linhas]` do `filtro.toml`.
    """

    linhas: dict[str, list[str]]
    ufs: list[str]
    extras: list[str] = field(default_factory=list)
    exclusoes: list[str] = field(default_factory=list)
    # Só valem sem termo forte de saneamento no objeto (rede elétrica, energia elétrica).
    exclusoes_fracas: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PaginaContratos:
    registros: list[dict[str, Any]]
    total_paginas: int


def criar_http_contratos() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT_SEGUNDOS, headers={"User-Agent": USER_AGENT})


def _retry_after(resposta: httpx.Response) -> float | None:
    """Segundos do `Retry-After` (só o formato em segundos); None se ausente ou inválido."""
    valor = resposta.headers.get("Retry-After", "").strip()
    if not re.fullmatch(r"\d+(\.\d+)?", valor):
        return None
    return float(valor)


class ClienteContratosPNCP:
    """GETs no PNCP, um por vez, com pausa mínima e orçamento de requisições (com retentativas)."""

    def __init__(
        self,
        http: httpx.Client,
        limite_requisicoes: int,
        pausa_s: float = PAUSA_S,
        tentativas: int = 3,
        espera_base_s: float = 5.0,
        dormir: Callable[[float], None] = time.sleep,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self.limite = limite_requisicoes
        self.requisicoes = 0
        self._pausa = pausa_s
        self._tentativas = tentativas
        self._espera_base = espera_base_s
        self._dormir = dormir
        self._relogio = relogio
        self._ultima: float | None = None

    def fechar(self) -> None:
        self._http.close()

    @property
    def restantes(self) -> int:
        return max(0, self.limite - self.requisicoes)

    def pagina_contratos(self, dia: date, pagina: int) -> PaginaContratos:
        texto = dia.strftime("%Y%m%d")
        params = {
            "dataInicial": texto,
            "dataFinal": texto,
            "pagina": pagina,
            "tamanhoPagina": TAMANHO_PAGINA,
        }
        corpo = self._obter(URL_CONSULTA, params)
        if corpo is None:  # 204: dia sem contratos
            return PaginaContratos([], 0)
        registros = corpo.get("data") if isinstance(corpo, dict) else None
        total = corpo.get("totalPaginas") if isinstance(corpo, dict) else None
        if not isinstance(registros, list) or not isinstance(total, int) or isinstance(total, bool):
            raise ErroContratos(f"formato inesperado em /contratos: {str(corpo)[:200]}")
        return PaginaContratos(registros, total)

    def termos(self, cnpj: str, ano: int, sequencial: int) -> list[dict[str, Any]]:
        corpo = self._obter(f"{URL_PNCP_API}/orgaos/{cnpj}/contratos/{ano}/{sequencial}/termos")
        if corpo is None:
            return []
        if not isinstance(corpo, list):
            raise ErroContratos(f"formato inesperado em /termos: {str(corpo)[:200]}")
        return [t for t in corpo if isinstance(t, dict)]

    def _obter(self, url: str, params: dict[str, Any] | None = None) -> Any:
        """JSON do 200; None para 204 e 404. Cada tentativa gasta uma requisição do orçamento."""
        motivo = ""
        for tentativa in range(1, self._tentativas + 1):
            if self.requisicoes >= self.limite:
                raise OrcamentoEsgotado(f"{self.limite} requisições")
            self._pausar()
            self.requisicoes += 1
            status: int | None = None
            pedido_de_espera: float | None = None
            try:
                resposta = self._http.get(url, params=params)
                status = resposta.status_code
            except (httpx.TimeoutException, httpx.TransportError) as erro:
                motivo = f"{type(erro).__name__}: {erro}"
            finally:
                logger.info(
                    "requisicao_http",
                    extra={"fonte": FONTE_CONTRATOS, "status": status, "tentativa": tentativa},
                )
            if status is not None:
                if status in STATUS_RETENTAVEIS:
                    motivo = f"HTTP {status}"
                    pedido_de_espera = _retry_after(resposta)
                elif status in (204, 404):
                    return None
                elif status >= 400:
                    raise ErroContratos(f"HTTP {status}: {resposta.text[:200]}")
                else:
                    try:
                        return resposta.json()
                    except ValueError as erro:
                        raise ErroContratos(
                            f"resposta não é JSON: {resposta.text[:200]!r}"
                        ) from erro
            if tentativa < self._tentativas:
                espera = self._espera_base * 2 ** (tentativa - 1)
                if status == 429:
                    espera = max(espera, ESPERA_429_S)
                if pedido_de_espera is not None:
                    if pedido_de_espera > RETRY_AFTER_MAX_S:
                        raise ErroContratos(
                            f"PNCP pediu {pedido_de_espera:.0f} s de espera (Retry-After)"
                        )
                    espera = max(espera, pedido_de_espera)
                logger.warning(
                    "pncp_contratos_retentativa",
                    extra={"tentativa": tentativa, "motivo": motivo, "espera_s": espera},
                )
                self._dormir(espera)
        raise ErroContratos(f"PNCP falhou após {self._tentativas} tentativas: {motivo}")

    def _pausar(self) -> None:
        if self._ultima is not None:
            restante = self._pausa - (self._relogio() - self._ultima)
            if restante > 0:
                self._dormir(restante)
        self._ultima = self._relogio()


# --- interpretação -----------------------------------------------------------------------


def _data(valor: Any) -> date | None:
    if not isinstance(valor, str) or len(valor) < 10:
        return None
    try:
        return date.fromisoformat(valor[:10])
    except ValueError:
        return None


def _decimal(valor: Any) -> Decimal | None:
    if valor is None or isinstance(valor, bool):
        return None
    try:
        return Decimal(str(valor))
    except InvalidOperation:
        return None


def _id(dicionario: Any) -> int | None:
    valor = dicionario.get("id") if isinstance(dicionario, dict) else None
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else None


def _nome(dicionario: Any) -> str | None:
    valor = dicionario.get("nome") if isinstance(dicionario, dict) else None
    return valor if isinstance(valor, str) else None


def _dicionario(valor: Any) -> dict[str, Any]:
    return valor if isinstance(valor, dict) else {}


def _tem(texto: str, termo: str) -> bool:
    """`termo` (já normalizado) aparece em `texto` (normalizado) com fronteira de palavra."""
    return bool(termo) and f" {termo} " in f" {texto} "


def _termo_vale(termo: str, palavras: set[str]) -> bool:
    """Regras de contexto: "rede" só com água/esgoto/coletora/distribuição; "religacao" com
    energia só se o objeto também fala de água ou esgoto."""
    partes = set(termo.split())
    if REDE in partes and not (CONTEXTO_REDE & palavras):
        return False
    return not (RELIGACAO in partes and SEM_ENERGIA & palavras and not AGUA_ESGOTO & palavras)


def linhas_do_objeto(objeto: str, criterios: CriteriosContrato) -> list[str] | None:
    """Linhas cujo termo casa no objeto; [] se só um extra casou; None: fica de fora.

    Casa por palavra inteira, depois da normalização (sem acento, singular, sem palavras vazias).
    Uma exclusão (rede lógica, telhado, curso...) tira o objeto de vez; uma exclusão fraca (rede
    elétrica, energia elétrica) só tira quando nenhum termo de linha (termo forte de saneamento)
    casou: "redes de água e esgoto e rede elétrica da ETA" fica.
    """
    texto = _normalizar(objeto)
    palavras = set(texto.split())
    if any(_tem(texto, _normalizar(e)) for e in criterios.exclusoes):
        return None
    linhas = []
    for nome, termos in criterios.linhas.items():
        normalizados = (_normalizar(t) for t in termos)
        if any(_tem(texto, t) and _termo_vale(t, palavras) for t in normalizados):
            linhas.append(nome)
    if not linhas and any(_tem(texto, _normalizar(e)) for e in criterios.exclusoes_fracas):
        return None
    # "redes de distribuição de água", "ligações domiciliares de esgoto": sem termo exato.
    if (
        "redes" in criterios.linhas
        and "redes" not in linhas
        and (REDE_OU_LIGACAO & palavras)
        and (AGUA_ESGOTO & palavras)
    ):
        linhas.append("redes")
    if linhas:
        return [nome for nome in criterios.linhas if nome in linhas]
    if any(_tem(texto, _normalizar(t)) for t in criterios.extras):
        return []
    return None


def _tipo_excluido(tipo: Any) -> bool:
    if _id(tipo) in TIPOS_EXCLUIDOS:
        return True
    nome = _normalizar(_nome(tipo) or "")
    return any(parte in nome for parte in NOMES_TIPO_EXCLUIDOS)


def interpretar_contrato(
    bruto: dict[str, Any], criterios: CriteriosContrato
) -> dict[str, Any] | None:
    """Linha de `contrato` do registro do PNCP, ou None se ele fica de fora do filtro."""
    if _tipo_excluido(bruto.get("tipoContrato")):
        return None
    if _id(bruto.get("categoriaProcesso")) in CATEGORIAS_EXCLUIDAS:
        return None
    unidade = _dicionario(bruto.get("unidadeOrgao"))
    uf = unidade.get("ufSigla")
    if uf not in criterios.ufs:
        return None
    objeto = bruto.get("objetoContrato")
    if not isinstance(objeto, str) or not objeto.strip():
        return None
    linhas = linhas_do_objeto(objeto, criterios)
    if linhas is None:
        return None
    orgao = _dicionario(bruto.get("orgaoEntidade"))
    id_pncp = bruto.get("numeroControlePNCP")
    ano = bruto.get("anoContrato")
    sequencial = bruto.get("sequencialContrato")
    cnpj = orgao.get("cnpj")
    if not (
        isinstance(id_pncp, str)
        and isinstance(ano, int)
        and isinstance(sequencial, int)
        and isinstance(cnpj, str)
    ):
        logger.warning("contrato_sem_chave", extra={"id_pncp": id_pncp})
        return None
    return {
        "id_pncp": id_pncp,
        "orgao_cnpj": cnpj,
        "orgao_nome": orgao.get("razaoSocial") or cnpj,
        "unidade_nome": unidade.get("nomeUnidade"),
        "uf": uf,
        "municipio": unidade.get("municipioNome"),
        "ano": ano,
        "sequencial": sequencial,
        "numero": bruto.get("numeroContratoEmpenho"),
        "tipo": _nome(bruto.get("tipoContrato")),
        "categoria": _nome(bruto.get("categoriaProcesso")),
        "id_compra": bruto.get("numeroControlePncpCompra"),
        "fornecedor_cnpj": bruto.get("niFornecedor"),
        "fornecedor_nome": bruto.get("nomeRazaoSocialFornecedor"),
        "objeto": objeto.strip(),
        "valor_global": _decimal(bruto.get("valorGlobal")),
        "valor_acumulado": _decimal(bruto.get("valorAcumulado")),
        "data_assinatura": _data(bruto.get("dataAssinatura")),
        "vigencia_inicio": _data(bruto.get("dataVigenciaInicio")),
        "vigencia_fim": _data(bruto.get("dataVigenciaFim")),
        "data_publicacao": _data(bruto.get("dataPublicacaoPncp")),
        "linhas": linhas,
        "bruto": bruto,
    }


@dataclass(frozen=True)
class ResumoTermos:
    aditivos: int
    # Maior fim de vigência entre os termos de prorrogação (None: nenhum prorrogou).
    vigencia_fim: date | None
    # Data da rescisão (a assinatura, ou o fim de vigência informado se for antes).
    rescindido_em: date | None
    fornecedor_cnpj: str | None
    fornecedor_nome: str | None
    # `valorGlobal` do último termo que o informa (o valor do contrato depois dos aditivos).
    valor_atual: Decimal | None
    termos: list[dict[str, Any]]


_CAMPOS_TERMO = (
    "sequencialTermoContrato",
    "numeroTermoContrato",
    "tipoTermoContratoNome",
    "dataAssinatura",
    "dataVigenciaInicio",
    "dataVigenciaFim",
    "qualificacaoVigencia",
    "qualificacaoFornecedor",
    "niFornecedor",
    "nomeRazaoSocialFornecedor",
    "valorAcrescido",
    "valorGlobal",
    "prazoAditadoDias",
    "objetoTermoContrato",
)


def _ordem_termo(termo: dict[str, Any]) -> tuple[int, str]:
    sequencial = termo.get("sequencialTermoContrato")
    return (
        sequencial if isinstance(sequencial, int) else 0,
        str(termo.get("dataAssinatura") or ""),
    )


def _eh_rescisao(termo: dict[str, Any]) -> bool:
    return "rescis" in _normalizar(str(termo.get("tipoTermoContratoNome") or ""))


def _data_rescisao(termo: dict[str, Any]) -> date | None:
    datas = [
        d
        for d in (_data(termo.get("dataAssinatura")), _data(termo.get("dataVigenciaFim")))
        if d is not None
    ]
    return min(datas) if datas else None


# Data de vigência de termo fora disto é erro de digitação (ano 2205, 0026): descartada.
ANO_MINIMO_VIGENCIA = 1990
ANOS_MAXIMOS_A_FRENTE = 15


def _vigencia_plausivel(termo: dict[str, Any]) -> date | None:
    """`dataVigenciaFim` do termo, ou None se antes de 1990 ou mais de 15 anos depois da data
    do termo (assinatura, senão início de vigência); o descarte vai para o log."""
    fim = _data(termo.get("dataVigenciaFim"))
    if fim is None:
        return None
    base = _data(termo.get("dataAssinatura")) or _data(termo.get("dataVigenciaInicio"))
    teto = None if base is None else somar_meses(base, 12 * ANOS_MAXIMOS_A_FRENTE)
    if fim.year < ANO_MINIMO_VIGENCIA or (teto is not None and fim > teto):
        logger.warning(
            "contratos_termo_vigencia_descartada",
            extra={
                "sequencial": termo.get("sequencialTermoContrato"),
                "vigencia_fim": fim.isoformat(),
                "data_termo": None if base is None else base.isoformat(),
            },
        )
        return None
    return fim


def resumir_termos(termos: Iterable[dict[str, Any]]) -> ResumoTermos:
    """Aditivos, vigência (a maior das prorrogações), rescisão, valor e fornecedor atuais.

    Prorrogação = termo que não é rescisão, com `dataVigenciaFim` e `qualificacaoVigencia`
    verdadeiro (ou ausente). Um aditivo só de valor que repete uma data antiga não a reduz.
    """
    ordenados = sorted(termos, key=_ordem_termo)
    aditivos = sum(
        1 for t in ordenados if "aditivo" in str(t.get("tipoTermoContratoNome") or "").lower()
    )
    prorrogacoes = [
        fim
        for t in ordenados
        if not _eh_rescisao(t)
        and t.get("qualificacaoVigencia") is not False
        and (fim := _vigencia_plausivel(t)) is not None
    ]
    rescisoes = [d for t in ordenados if _eh_rescisao(t) and (d := _data_rescisao(t))]
    cnpj: str | None = None
    nome: str | None = None
    valor: Decimal | None = None
    for termo in ordenados:
        if termo.get("qualificacaoFornecedor") and isinstance(termo.get("niFornecedor"), str):
            cnpj = termo["niFornecedor"]
            nome = termo.get("nomeRazaoSocialFornecedor") or None
        valor = _decimal(termo.get("valorGlobal")) or valor
    reduzidos = [{c: t.get(c) for c in _CAMPOS_TERMO} for t in ordenados]
    return ResumoTermos(
        aditivos=aditivos,
        vigencia_fim=max(prorrogacoes) if prorrogacoes else None,
        rescindido_em=rescisoes[-1] if rescisoes else None,
        fornecedor_cnpj=cnpj,
        fornecedor_nome=nome,
        valor_atual=valor,
        termos=reduzidos,
    )


# --- gravação ----------------------------------------------------------------------------

_CAMPOS_DO_REGISTRO = (
    "orgao_cnpj",
    "orgao_nome",
    "unidade_nome",
    "uf",
    "municipio",
    "ano",
    "sequencial",
    "numero",
    "tipo",
    "categoria",
    "id_compra",
    "fornecedor_cnpj",
    "fornecedor_nome",
    "objeto",
    "valor_global",
    "valor_acumulado",
    "data_assinatura",
    "vigencia_inicio",
    "vigencia_fim",
    "data_publicacao",
    "linhas",
    "bruto",
)


def gravar_contratos(sessao: Session, linhas: list[dict[str, Any]], agora: datetime) -> int:
    """Upsert por `id_pncp`; os campos dos termos e o `primeiro_visto_em` não mudam."""
    unicos = {linha["id_pncp"]: linha for linha in linhas}
    if not unicos:
        return 0
    valores = [
        {**linha, "primeiro_visto_em": agora, "atualizado_em": agora} for linha in unicos.values()
    ]
    comando = pg_insert(Contrato).values(valores)
    comando = comando.on_conflict_do_update(
        index_elements=[Contrato.id_pncp],
        set_={
            **{c: comando.excluded[c] for c in _CAMPOS_DO_REGISTRO},
            "atualizado_em": comando.excluded.atualizado_em,
        },
    )
    sessao.execute(comando)
    return len(valores)


def planejar_dias(sessao: Session, dias: Iterable[date], agora: datetime) -> int:
    """Cria o checkpoint dos dias que ainda não têm (pendentes); devolve quantos criou."""
    valores = [
        {"dia": dia, "status": "pendente", "atualizada_em": agora} for dia in sorted(set(dias))
    ]
    if not valores:
        return 0
    criados = 0
    for inicio in range(0, len(valores), 1000):  # carga de anos: lotes, não um INSERT gigante
        comando = (
            pg_insert(ContratoColetaDia)
            .values(valores[inicio : inicio + 1000])
            .on_conflict_do_nothing(index_elements=[ContratoColetaDia.dia])
            .returning(ContratoColetaDia.dia)
        )
        criados += len(sessao.execute(comando).all())
    sessao.commit()
    return criados


@dataclass
class ResumoContratos:
    dias_concluidos: int = 0
    paginas: int = 0
    lidos: int = 0
    gravados: int = 0
    falhas: int = 0
    termos_consultados: int = 0
    dias_pendentes: int = 0
    orcamento_esgotado: bool = False


def coletar_dias(
    sessao: Session,
    cliente: ClienteContratosPNCP,
    criterios: CriteriosContrato,
    agora: Callable[[], datetime],
    resumo: ResumoContratos | None = None,
) -> ResumoContratos:
    """Lê os dias não concluídos, do mais novo ao mais antigo, até o orçamento acabar.

    Commit por página (checkpoint em `proxima_pagina`). Uma falha do PNCP marca o dia como
    `falha` (volta a ser tentado na próxima rodada) e encerra a varredura: PNCP fora do ar não
    vira o orçamento inteiro em retentativas.
    """
    resumo = resumo or ResumoContratos()
    dias = sessao.scalars(
        select(ContratoColetaDia)
        .where(ContratoColetaDia.status != "concluida")
        .order_by(ContratoColetaDia.dia.desc())
    ).all()
    for registro in dias:
        try:
            _coletar_dia(sessao, cliente, criterios, registro, agora, resumo)
        except OrcamentoEsgotado:
            sessao.rollback()
            resumo.orcamento_esgotado = True
            break
        except ErroContratos as erro:
            sessao.rollback()
            registro.status = "falha"
            registro.erro = str(erro)[:500]
            registro.atualizada_em = agora()
            sessao.commit()
            logger.warning("contratos_dia_falhou", extra={"dia": registro.dia.isoformat()})
            resumo.falhas += 1
            break
    resumo.dias_pendentes = (
        sessao.scalar(
            select(func.count())
            .select_from(ContratoColetaDia)
            .where(ContratoColetaDia.status != "concluida")
        )
        or 0
    )
    return resumo


def _coletar_dia(
    sessao: Session,
    cliente: ClienteContratosPNCP,
    criterios: CriteriosContrato,
    registro: ContratoColetaDia,
    agora: Callable[[], datetime],
    resumo: ResumoContratos,
) -> None:
    while True:
        numero = registro.proxima_pagina
        if numero > MAX_PAGINAS_DIA:
            raise ErroContratos(f"mais de {MAX_PAGINAS_DIA} páginas em {registro.dia}")
        pagina = cliente.pagina_contratos(registro.dia, numero)
        linhas = [
            linha
            for bruto in pagina.registros
            if isinstance(bruto, dict)
            and (linha := interpretar_contrato(bruto, criterios)) is not None
        ]
        momento = agora()
        gravados = gravar_contratos(sessao, linhas, momento)
        registro.total_paginas = pagina.total_paginas
        registro.registros_lidos += len(pagina.registros)
        registro.registros_gravados += gravados
        registro.proxima_pagina = numero + 1
        registro.erro = None
        registro.atualizada_em = momento
        terminou = not pagina.registros or numero >= pagina.total_paginas
        if terminou:
            registro.status = "concluida"
            registro.concluida_em = momento
        sessao.commit()
        resumo.paginas += 1
        resumo.lidos += len(pagina.registros)
        resumo.gravados += gravados
        if terminou:
            resumo.dias_concluidos += 1
            return


def vigencia_efetiva() -> Any:
    """A rescisão, senão a maior entre a vigência do contrato e a dos termos de prorrogação."""
    return func.coalesce(
        Contrato.rescindido_em,
        func.greatest(Contrato.vigencia_fim, Contrato.vigencia_fim_termos),
    )


def consultar_termos(
    sessao: Session,
    cliente: ClienteContratosPNCP,
    hoje: date,
    meses: int,
    limite: int,
    agora: Callable[[], datetime],
    resumo: ResumoContratos | None = None,
) -> ResumoContratos:
    """Lê os termos dos contratos que podem estar a vencer, até `limite` e enquanto houver
    orçamento.

    Alvos: nunca lidos com vigência de até 5 anos atrás a `meses` à frente (um contrato antigo
    pode ter sido prorrogado), e relidos a cada 14 dias os que venceram há até 1 ano ou vencem
    na janela. Rescindidos não são relidos. Ordem: primeiro os nunca lidos; dentro de cada
    grupo, os que vencem de hoje em diante, do mais cedo ao mais tarde, depois os já vencidos
    (do mais recente ao mais antigo).
    """
    resumo = resumo or ResumoContratos()
    if limite <= 0:
        return resumo
    efetiva = vigencia_efetiva()
    teto = somar_meses(hoje, meses)
    alvos = sessao.scalars(
        select(Contrato)
        .where(
            Contrato.fonte == "pncp",  # os do TCE-PE (Compesa) não estão no PNCP
            Contrato.rescindido_em.is_(None),
            efetiva <= teto,
            or_(
                and_(
                    Contrato.termos_consultados_em.is_(None),
                    efetiva >= hoje - RECUO_TERMOS_NUNCA_LIDOS,
                ),
                and_(
                    Contrato.termos_consultados_em < agora() - REVISAR_TERMOS,
                    efetiva >= hoje - RECUO_TERMOS_RELEITURA,
                ),
            ),
        )
        .order_by(
            Contrato.termos_consultados_em.asc().nulls_first(),
            case((efetiva >= hoje, 0), else_=1),
            case((efetiva >= hoje, efetiva), else_=None).asc(),
            efetiva.desc(),
        )
        .limit(limite)
    ).all()
    for contrato in alvos:
        try:
            termos = cliente.termos(contrato.orgao_cnpj, contrato.ano, contrato.sequencial)
        except OrcamentoEsgotado:
            resumo.orcamento_esgotado = True
            break
        except ErroContratos:
            logger.warning("contratos_termos_falhou", extra={"id_pncp": contrato.id_pncp})
            resumo.falhas += 1
            break
        if termos or not contrato.termos:
            # Lista vazia sobre termos já vistos (204/404 transitório) não apaga a prorrogação.
            lido = resumir_termos(termos)
            contrato.termos = lido.termos
            contrato.aditivos = lido.aditivos
            contrato.vigencia_fim_termos = lido.vigencia_fim
            contrato.rescindido_em = lido.rescindido_em
            contrato.valor_termos = lido.valor_atual
            contrato.fornecedor_termo_cnpj = lido.fornecedor_cnpj
            contrato.fornecedor_termo_nome = lido.fornecedor_nome
        contrato.termos_consultados_em = agora()
        sessao.commit()
        resumo.termos_consultados += 1
    return resumo


# --- leitura -----------------------------------------------------------------------------


def somar_meses(dia: date, meses: int) -> date:
    """`dia` + `meses` (o dia cai no último do mês quando não existe, ex.: 31/01 + 1 = 28/02).

    `meses` negativo volta no tempo.
    """
    total = dia.month - 1 + meses
    ano, mes = dia.year + total // 12, total % 12 + 1
    proximo = date(ano + mes // 12, mes % 12 + 1, 1)
    ultimo = (proximo - timedelta(days=1)).day
    return date(ano, mes, min(dia.day, ultimo))


@dataclass(frozen=True)
class ContratoAVencer:
    id_pncp: str
    orgao_cnpj: str
    orgao_nome: str
    unidade_nome: str | None
    uf: str | None
    municipio: str | None
    fornecedor_cnpj: str | None
    fornecedor_nome: str | None
    objeto: str
    valor_original: Decimal | None
    # Valor depois dos aditivos (termos, senão `valorAcumulado`); None se igual ao original.
    valor_atual: Decimal | None
    vigencia_inicio: date | None
    vigencia_fim: date | None
    vigencia_fim_efetiva: date
    rescindido_em: date | None
    aditivos: int
    termos_consultados: bool
    linhas: list[str]
    link_pncp: str  # no TCE-PE, a consulta do contrato nos dados abertos do tribunal
    fonte: str = "pncp"
    # TCE-PE: em execução com a vigência informada já vencida (provável prorrogação).
    vencido_na_fonte: bool = False
    suspenso: bool = False


@dataclass(frozen=True)
class ListaContratos:
    contratos: list[ContratoAVencer]
    total: int  # antes do limite: a página avisa quando a lista foi cortada


def link_contrato(cnpj: str, ano: int, sequencial: int) -> str:
    return f"{URL_APP}/{cnpj}/{ano}/{sequencial}"


def _link(c: Contrato) -> str:
    if c.fonte == "tcepe":
        return link_tcepe(c.bruto)
    return link_contrato(c.orgao_cnpj, c.ano, c.sequencial)


def _suspenso(bruto: dict[str, Any]) -> bool:
    estagio = bruto.get("estagioInstrumentoJuridicoNome")
    return isinstance(estagio, str) and _normalizar(estagio) == "suspenso"


def _valor_atual(c: Contrato) -> Decimal | None:
    atual = c.valor_termos if c.valor_termos is not None else c.valor_acumulado
    return None if atual is None or atual == c.valor_global else atual


def _fornecedor(c: Contrato) -> tuple[str | None, str | None]:
    """O do último termo que o troca; sem nome no termo, o original só se o CNPJ for o mesmo."""
    if not c.fornecedor_termo_cnpj:
        return c.fornecedor_cnpj, c.fornecedor_nome
    nome = c.fornecedor_termo_nome or (
        c.fornecedor_nome if c.fornecedor_termo_cnpj == c.fornecedor_cnpj else None
    )
    return c.fornecedor_termo_cnpj, nome


def contratos_a_vencer(
    sessao: Session,
    hoje: date,
    meses: int,
    ufs: list[str] | None = None,
    limite: int = 1000,
) -> ListaContratos:
    """Rescindidos nos últimos 12 meses (primeiro, do mais recente) e contratos com vigência
    efetiva de hoje a `meses` à frente (do que vence antes).

    Republicação do mesmo contrato (mesmo órgão, número e fornecedor com outro sequencial no
    PNCP) conta uma vez: fica a publicação mais recente.
    """
    efetiva = vigencia_efetiva()
    republicacao = (
        func.row_number()
        .over(
            # No TCE-PE não há republicação: cada instrumento é ele mesmo.
            partition_by=(
                Contrato.orgao_cnpj,
                case(
                    (Contrato.fonte == "tcepe", Contrato.id_pncp),
                    else_=func.coalesce(Contrato.numero, Contrato.id_pncp),
                ),
                func.coalesce(Contrato.fornecedor_cnpj, ""),
            ),
            order_by=(Contrato.data_publicacao.desc().nulls_last(), Contrato.id_pncp.desc()),
        )
        .label("ordem")
    )
    # Os dois ramos filtram pela vigência efetiva (com rescisão, ela é a própria rescisão):
    # a consulta usa o índice de expressão `ix_contrato_vigencia_efetiva`.
    filtro = [
        or_(
            and_(
                Contrato.rescindido_em.is_not(None),
                efetiva >= somar_meses(hoje, -MESES_RESCINDIDOS),
            ),
            and_(efetiva >= hoje, efetiva <= somar_meses(hoje, meses)),
            # TCE-PE em execução com a data informada vencida: provável prorrogação.
            and_(
                Contrato.fonte == "tcepe",
                Contrato.rescindido_em.is_(None),
                efetiva >= somar_meses(hoje, -MESES_VENCIDOS_TCEPE),
                efetiva < hoje,
            ),
        )
    ]
    if ufs:
        filtro.append(Contrato.uf.in_(ufs))
    unicos = select(Contrato.id_pncp, republicacao).where(*filtro).subquery()
    escolhidos = select(unicos.c.id_pncp).where(unicos.c.ordem == 1)
    total = sessao.scalar(select(func.count()).select_from(escolhidos.subquery())) or 0
    consulta = (
        select(Contrato, efetiva.label("efetiva"))
        .where(Contrato.id_pncp.in_(escolhidos))
        .order_by(
            Contrato.rescindido_em.desc().nulls_last(),
            efetiva.asc(),
            Contrato.id_pncp,
        )
        .limit(limite)
    )
    contratos = []
    for c, fim in sessao.execute(consulta).all():
        fornecedor_cnpj, fornecedor_nome = _fornecedor(c)
        contratos.append(
            ContratoAVencer(
                id_pncp=c.id_pncp,
                orgao_cnpj=c.orgao_cnpj,
                orgao_nome=c.orgao_nome,
                unidade_nome=c.unidade_nome,
                uf=c.uf,
                municipio=c.municipio,
                fornecedor_cnpj=fornecedor_cnpj,
                fornecedor_nome=fornecedor_nome,
                objeto=c.objeto,
                valor_original=c.valor_global,
                valor_atual=_valor_atual(c),
                vigencia_inicio=c.vigencia_inicio,
                vigencia_fim=c.vigencia_fim,
                vigencia_fim_efetiva=fim,
                rescindido_em=c.rescindido_em,
                aditivos=c.aditivos,
                termos_consultados=c.termos_consultados_em is not None,
                linhas=list(c.linhas),
                link_pncp=_link(c),
                fonte=c.fonte,
                vencido_na_fonte=c.fonte == "tcepe" and fim < hoje,
                suspenso=c.fonte == "tcepe" and _suspenso(c.bruto),
            )
        )
    return ListaContratos(contratos, total)
