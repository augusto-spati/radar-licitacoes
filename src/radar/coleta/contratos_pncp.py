"""Contratos do PNCP: varredura por dia de publicação, filtro local e termos (aditivos).

A API de consulta (`/contratos`) só filtra por data de publicação: não há filtro por UF (o
parâmetro `uf` é ignorado) nem por texto. Por isso a coleta lê o dia inteiro em páginas de 500
e guarda só o que casa com as UFs e as linhas do filtro, fora empenhos e compras de material.
O progresso de cada dia fica em `contrato_coleta_dia` (página seguinte, commit por página).

Para os contratos que vencem perto, a rodada de termos lê `/termos` da pncp-api e guarda a
vigência efetiva (a do último termo com vigência), o número de aditivos e o fornecedor novo
quando um termo o troca.

Cortesia: User-Agent do projeto, uma requisição por vez com pelo menos 1,5 s entre elas (o
PNCP devolve 429 a ~1,1 s) e um orçamento de requisições por rodada, retentativas incluídas.
"""

import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from radar.coleta.historico import _normalizar
from radar.coleta.modelos import Contrato, ContratoColetaDia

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
MAX_PAGINAS_DIA = 200  # trava contra totalPaginas absurdo
# Tipo de contrato 7 = Empenho (vigência de um dia, nota de empenho, não contrato de serviço).
TIPOS_EXCLUIDOS = frozenset({7})
# Categorias que não são serviço: 1 Cessão, 2 Compras, 5 Locação Imóveis, 11 Alienação.
CATEGORIAS_EXCLUIDAS = frozenset({1, 2, 5, 11})
# Termos de um contrato que vence até 12 meses atrás ainda são lidos: um aditivo pode tê-lo
# prorrogado sem o PNCP mudar a vigência do contrato.
RECUO_TERMOS = timedelta(days=365)
REVISAR_TERMOS = timedelta(days=14)


class ErroContratos(Exception):
    pass


class OrcamentoEsgotado(Exception):
    """A rodada gastou o limite de requisições; o que falta fica para a próxima."""


@dataclass(frozen=True)
class CriteriosContrato:
    """Linhas do filtro (nome → termos), termos extras sem linha e as UFs aceitas."""

    linhas: dict[str, list[str]]
    ufs: list[str]
    extras: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PaginaContratos:
    registros: list[dict[str, Any]]
    total_paginas: int


def criar_http_contratos() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT_SEGUNDOS, headers={"User-Agent": USER_AGENT})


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


def linhas_do_objeto(objeto: str, criterios: CriteriosContrato) -> list[str] | None:
    """Linhas cujo termo aparece no objeto (normalizados); [] se só um extra casou; None: nada."""
    texto = _normalizar(objeto)
    linhas = [
        nome
        for nome, termos in criterios.linhas.items()
        if any((t := _normalizar(termo)) and t in texto for termo in termos)
    ]
    if linhas:
        return linhas
    if any((t := _normalizar(termo)) and t in texto for termo in criterios.extras):
        return []
    return None


def interpretar_contrato(
    bruto: dict[str, Any], criterios: CriteriosContrato
) -> dict[str, Any] | None:
    """Linha de `contrato` do registro do PNCP, ou None se ele fica de fora do filtro."""
    if _id(bruto.get("tipoContrato")) in TIPOS_EXCLUIDOS:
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
    vigencia_fim: date | None
    fornecedor_cnpj: str | None
    fornecedor_nome: str | None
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


def resumir_termos(termos: Iterable[dict[str, Any]]) -> ResumoTermos:
    """Aditivos, vigência do último termo que a define e o fornecedor do último que o troca."""
    ordenados = sorted(termos, key=_ordem_termo)
    aditivos = sum(
        1 for t in ordenados if "aditivo" in str(t.get("tipoTermoContratoNome") or "").lower()
    )
    vigencia: date | None = None
    cnpj: str | None = None
    nome: str | None = None
    for termo in ordenados:
        fim = _data(termo.get("dataVigenciaFim"))
        if fim is not None:
            vigencia = fim
        elif "rescis" in str(termo.get("tipoTermoContratoNome") or "").lower():
            vigencia = _data(termo.get("dataAssinatura")) or vigencia
        if termo.get("qualificacaoFornecedor") and isinstance(termo.get("niFornecedor"), str):
            cnpj = termo["niFornecedor"]
            nome = termo.get("nomeRazaoSocialFornecedor") or nome
    reduzidos = [{c: t.get(c) for c in _CAMPOS_TERMO} for t in ordenados]
    return ResumoTermos(aditivos, vigencia, cnpj, nome, reduzidos)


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
    comando = (
        pg_insert(ContratoColetaDia)
        .values(valores)
        .on_conflict_do_nothing(index_elements=[ContratoColetaDia.dia])
        .returning(ContratoColetaDia.dia)
    )
    criados = len(sessao.execute(comando).all())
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


def _vigencia_efetiva() -> Any:
    return func.coalesce(Contrato.vigencia_fim_termos, Contrato.vigencia_fim)


def consultar_termos(
    sessao: Session,
    cliente: ClienteContratosPNCP,
    hoje: date,
    meses: int,
    limite: int,
    agora: Callable[[], datetime],
    resumo: ResumoContratos | None = None,
) -> ResumoContratos:
    """Termos dos contratos que vencem de 12 meses atrás a `meses` à frente (vigência efetiva).

    Primeiro os nunca consultados, depois os consultados há mais de 14 dias; até `limite`
    contratos e enquanto houver orçamento.
    """
    resumo = resumo or ResumoContratos()
    if limite <= 0:
        return resumo
    efetiva = _vigencia_efetiva()
    alvos = sessao.scalars(
        select(Contrato)
        .where(
            efetiva >= hoje - RECUO_TERMOS,
            efetiva <= somar_meses(hoje, meses),
            or_(
                Contrato.termos_consultados_em.is_(None),
                Contrato.termos_consultados_em < agora() - REVISAR_TERMOS,
            ),
        )
        .order_by(Contrato.termos_consultados_em.asc().nulls_first(), efetiva.asc())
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
        lido = resumir_termos(termos)
        contrato.termos = lido.termos
        contrato.aditivos = lido.aditivos
        contrato.vigencia_fim_termos = lido.vigencia_fim
        contrato.fornecedor_termo_cnpj = lido.fornecedor_cnpj
        contrato.fornecedor_termo_nome = lido.fornecedor_nome
        contrato.termos_consultados_em = agora()
        sessao.commit()
        resumo.termos_consultados += 1
    return resumo


# --- leitura -----------------------------------------------------------------------------


def somar_meses(dia: date, meses: int) -> date:
    """`dia` + `meses` (o dia cai no último do mês quando não existe, ex.: 31/01 + 1 = 28/02)."""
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
    valor_global: Decimal | None
    vigencia_inicio: date | None
    vigencia_fim: date | None
    vigencia_fim_efetiva: date
    aditivos: int
    termos_consultados: bool
    linhas: list[str]
    link_pncp: str


def link_contrato(cnpj: str, ano: int, sequencial: int) -> str:
    return f"{URL_APP}/{cnpj}/{ano}/{sequencial}"


def contratos_a_vencer(
    sessao: Session,
    hoje: date,
    meses: int,
    ufs: list[str] | None = None,
    limite: int = 1000,
) -> list[ContratoAVencer]:
    """Contratos com vigência efetiva de hoje a `meses` à frente, do que vence antes."""
    efetiva = _vigencia_efetiva().label("efetiva")
    consulta = (
        select(Contrato, efetiva)
        .where(efetiva >= hoje, efetiva <= somar_meses(hoje, meses))
        .order_by(efetiva.asc(), Contrato.id_pncp)
        .limit(limite)
    )
    if ufs:
        consulta = consulta.where(Contrato.uf.in_(ufs))
    return [
        ContratoAVencer(
            id_pncp=c.id_pncp,
            orgao_cnpj=c.orgao_cnpj,
            orgao_nome=c.orgao_nome,
            unidade_nome=c.unidade_nome,
            uf=c.uf,
            municipio=c.municipio,
            fornecedor_cnpj=c.fornecedor_termo_cnpj or c.fornecedor_cnpj,
            fornecedor_nome=(
                c.fornecedor_termo_nome if c.fornecedor_termo_cnpj else c.fornecedor_nome
            ),
            objeto=c.objeto,
            valor_global=c.valor_global,
            vigencia_inicio=c.vigencia_inicio,
            vigencia_fim=c.vigencia_fim,
            vigencia_fim_efetiva=fim,
            aditivos=c.aditivos,
            termos_consultados=c.termos_consultados_em is not None,
            linhas=list(c.linhas),
            link_pncp=link_contrato(c.orgao_cnpj, c.ano, c.sequencial),
        )
        for c, fim in sessao.execute(consulta).all()
    ]
