"""Arbitragem de conflito: um segundo modelo escolhe entre os valores que a extração achou.

Quando a extração acha, no mesmo edital, valores diferentes para um campo que decide o veredito,
a junção (`normalizacao.juntar`) fica com o mais restritivo, marca `conflito` e guarda um
candidato por valor (`candidatos`, com trecho e página). Muitos desses conflitos são falsos: o
outro valor é de outro lote, de uma pergunta de licitante, de uma frase hipotética, do texto
original que uma retificação trocou ou de uma citação de lei. A comparação dava `verificar` em
todos.

Aqui, só para os campos em conflito, o segundo modelo recebe o campo, os candidatos numerados e,
de cada um, o trecho literal, a página e um pouco do texto em volta. Ele devolve pela ferramenta o
índice do candidato que vale, o motivo e a frase que decide, ou `ambiguo`. Em código:

- `ambiguo`, índice fora da lista, motivo vazio, frase que não está literalmente no texto enviado
  ou candidato sem número conferido: fica como estava (o mais restritivo e `verificar`).
- Escolha válida: o campo passa a ser o candidato escolhido, sem `conflito`, com o motivo em
  `arbitragem` (a comparação diz "conflito resolvido por 2º modelo: <motivo>"). O valor é sempre
  um dos candidatos: a arbitragem nunca inventa um valor.

A análise nunca para por causa da arbitragem: modelo fora do ar, chave ausente, teto e falta de
cache no replay ficam no log, e o campo fica como estava.

Custo: as chamadas passam pelo mesmo `ProvedorComCache` da extração (cache por hash do pedido,
cada resposta paga em `resposta_llm`, dentro do teto mensal geral da IA e somada no custo da
análise). A seção `[arbitragem_conflitos]` de `config/ia.toml` tem tetos próprios.
"""

import logging
import tomllib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from importlib import resources
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, ValidationError

from radar.analise.cache import RespostaAusente, versao_prompt
from radar.analise.custos import TetoAtingido, estimar
from radar.analise.exigencias import (
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    Subcontratacao,
    ValorEvidencia,
)
from radar.analise.extrator import delimitar
from radar.analise.provedor import ConfigIA, Pedido, PrecoModelo, Provedor, validar_modelo
from radar.analise.verificacao import trecho_valido

logger = logging.getLogger(__name__)

SISTEMA_ARBITRAGEM: str = (
    resources.files("radar.analise").joinpath("prompts/arbitragem.md").read_text(encoding="utf-8")
)
NOME_FERRAMENTA_ARBITRAGEM = "decidir_conflito"
# Muda à mão quando a lógica em código muda (o que vai no pedido, a regra de aceitar a escolha):
# entra na versão, e a versão entra na da análise quando a arbitragem está ligada.
VERSAO_CODIGO_ARBITRAGEM = "2"
# Texto em volta de cada trecho, na página dele (espaços colapsados). Depois do trecho vai mais:
# a exceção costuma vir na frase seguinte ("A vistoria deverá ser efetuada até..." e, 1.000
# caracteres depois, "O licitante que optar pela não realização da vistoria deverá apresentar
# declaração": pncp 001039, que com 300 o árbitro leu como obrigatória). 2 a 3 candidatos de
# ~2.300 caracteres: ~2 mil tokens de entrada por pedido.
CONTEXTO_ANTES = 800
CONTEXTO_DEPOIS = 1200
# O motivo vai para a tela: uma frase.
MAX_MOTIVO = 300
MINIMO_MOTIVO = 8

ESQUEMA_ARBITRAGEM: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ambiguo": {"type": "boolean"},
        "valor_escolhido_indice": {"type": ["integer", "null"]},
        "motivo": {"type": "string"},
        "trecho_decisivo": {"type": "string"},
    },
    "required": ["ambiguo", "valor_escolhido_indice", "motivo", "trecho_decisivo"],
    "additionalProperties": False,
}
# Muda com o prompt, o esquema ou a lógica em código (o cache por hash muda com o pedido).
VERSAO_ARBITRAGEM = versao_prompt(
    f"{SISTEMA_ARBITRAGEM}\ncodigo:{VERSAO_CODIGO_ARBITRAGEM}", ESQUEMA_ARBITRAGEM
)


class RespostaArbitragem(BaseModel):
    """O que o segundo modelo devolve. Só `ambiguo` é obrigatório, como booleano de verdade;
    o índice, como inteiro de verdade ("1" ou 1.0 não valem)."""

    model_config = ConfigDict(extra="ignore")

    ambiguo: StrictBool
    valor_escolhido_indice: StrictInt | None = None
    motivo: str = ""
    trecho_decisivo: str = ""


@dataclass(frozen=True)
class ConfigArbitragem:
    ativa: bool
    modelo: str
    teto_mensal_usd: Decimal
    teto_edital_usd: Decimal
    max_tokens: int
    max_itens_por_edital: int


DESLIGADA = ConfigArbitragem(False, "", Decimal(0), Decimal(0), 0, 0)


def carregar_config_arbitragem(caminho: Path, config_ia: ConfigIA) -> ConfigArbitragem:
    """Seção `[arbitragem_conflitos]` de `config/ia.toml`. Sem a seção, desligada.

    `ativa` tem de ser booleano. Ligada, o modelo tem de passar em `validar_modelo`, ter preço
    em `[modelos]`, não ser só de avaliação, e os tetos têm de caber no teto mensal da IA."""
    with caminho.open("rb") as arquivo:
        dados = tomllib.load(arquivo)
    secao = dados.get("arbitragem_conflitos")
    if not isinstance(secao, dict):
        return DESLIGADA
    ativa = secao.get("ativa", False)
    if not isinstance(ativa, bool):
        raise ValueError(f"[arbitragem_conflitos] ativa precisa ser true ou false, veio {ativa!r}")
    config = ConfigArbitragem(
        ativa=ativa,
        modelo=str(secao["modelo"]),
        teto_mensal_usd=Decimal(str(secao["teto_mensal_usd"])),
        teto_edital_usd=Decimal(str(secao["teto_edital_usd"])),
        max_tokens=int(secao["max_tokens"]),
        max_itens_por_edital=int(secao["max_itens_por_edital"]),
    )
    if not config.ativa:
        return config
    validar_modelo(config.modelo, config_ia.regiao)
    if config_ia.preco(config.modelo).so_avaliacao:
        raise ValueError(f"modelo da arbitragem {config.modelo!r} é só de avaliação")
    if not Decimal(0) < config.teto_edital_usd <= config.teto_mensal_usd:
        raise ValueError("tetos da arbitragem: 0 < edital <= mês")
    if config.teto_mensal_usd > config_ia.teto_mensal_usd:
        raise ValueError("teto mensal da arbitragem acima do teto mensal da IA")
    return config


# --- O que arbitrar ---

Evidencia = ValorEvidencia | CategoriaEvidencia | IndiceContabil

_DESCRICAO = {
    "capital_social_minimo": "capital social mínimo exigido do licitante",
    "patrimonio_liquido_minimo": "patrimônio líquido mínimo exigido do licitante",
    "garantia_proposta_percentual": "garantia da proposta, em % do valor",
    "garantia_contratual_percentual": "garantia contratual (de execução), em % do valor do"
    " contrato",
    "visita_tecnica": "visita técnica: obrigatoria, facultativa ou nao_exigida",
    "consorcio": "participação de empresas em consórcio: vedado ou permitido",
    "me_epp": "participação de ME/EPP: exclusiva (licitação toda exclusiva), cota (cota"
    " reservada ou edital misto) ou ampla",
    "subcontratacao": "subcontratação: vedada, parcial (com o teto em %, quando o edital dá) ou"
    " permitida",
}
_INDICES = {
    "lg": "liquidez geral",
    "lc": "liquidez corrente",
    "sg": "solvência geral",
    "eg": "endividamento geral",
}


@dataclass(frozen=True)
class Conflito:
    """Um campo que decide o veredito, em conflito, com dois ou mais candidatos."""

    campo: str
    evidencia: Evidencia

    @property
    def candidatos(self) -> list[Evidencia]:
        return list(self.evidencia.candidatos)

    def descricao(self) -> str:
        if self.campo.startswith("indice_"):
            sigla = self.campo.removeprefix("indice_")
            return (
                f"índice contábil {sigla.upper()} ({_INDICES.get(sigla, sigla)}): o limite exigido"
            )
        return _DESCRICAO[self.campo]


_ESCALARES = (
    "capital_social_minimo",
    "patrimonio_liquido_minimo",
    "garantia_proposta_percentual",
    "garantia_contratual_percentual",
)
_CATEGORIAS = ("visita_tecnica", "consorcio", "me_epp", "subcontratacao")


def em_conflito(exigencias: Exigencias) -> list[Conflito]:
    """Os campos que decidem o veredito com `conflito`, dois ou mais candidatos e ainda não
    arbitrados, na ordem da comparação. Ficam de fora (o mais restritivo e `verificar`, como
    sem a arbitragem):

    - campo com algum candidato sem número conferido: o número zerado pode ser a exigência
      maior (PL de R$ 200 mil conferido contra um zerado que era R$ 1,2 milhão), e escolher o
      conferido daria `atende` sem lastro;
    - campo com `divergencia` de comunicado ou só de comunicado (`origem`): a comparação dá
      `verificar` de qualquer jeito, a chamada não mudaria o veredito."""
    e = exigencias
    pares: list[tuple[str, Evidencia | None]] = [(c, getattr(e, c)) for c in _ESCALARES]
    pares.extend((f"indice_{i.indice}", i) for i in e.indices_contabeis)
    pares.extend((c, getattr(e, c)) for c in _CATEGORIAS)
    return [
        Conflito(campo, evidencia)
        for campo, evidencia in pares
        if evidencia is not None
        and evidencia.conflito
        and not evidencia.arbitragem
        and len(evidencia.candidatos) >= 2
        and not evidencia.divergencia
        and evidencia.origem != "comunicado"
        and not any(sem_numero_conferido(campo, c) for c in evidencia.candidatos)
    ]


def _numero(valor: Decimal) -> str:
    return f"{valor.normalize():f}".replace(".", ",")


def sem_numero_conferido(campo: str, candidato: Evidencia) -> bool:
    """O candidato não tem valor que a análise possa usar: número que não conferiu com o trecho
    (ou ausente), índice sem operador. Escolhido, o conflito fica."""
    if isinstance(candidato, IndiceContabil):
        return candidato.numero is None or candidato.operador is None
    if isinstance(candidato, Subcontratacao):
        return candidato.numero_sem_lastro
    if isinstance(candidato, ValorEvidencia):
        return candidato.numero is None and candidato.percentual is None
    return False


def rotulo(campo: str, candidato: Evidencia) -> str:
    """O valor do candidato como a pessoa leria ("5%", "R$ 150.000", "LG >= 1,5", "vedado")."""
    if sem_numero_conferido(campo, candidato):
        return "valor não conferido (o número citado não está no trecho)"
    if isinstance(candidato, IndiceContabil):
        assert candidato.numero is not None
        return f"{candidato.indice.upper()} {candidato.operador} {_numero(candidato.numero)}"
    if isinstance(candidato, Subcontratacao):
        teto = candidato.percentual_maximo
        return candidato.valor if teto is None else f"{candidato.valor}, até {_numero(teto)}%"
    if isinstance(candidato, CategoriaEvidencia):
        return candidato.valor
    if campo.startswith("garantia"):
        assert candidato.numero is not None
        return f"{_numero(candidato.numero)}%"
    texto = "" if candidato.numero is None else f"R$ {_numero(candidato.numero)}"
    if candidato.observacao:
        texto = f"{texto} ({candidato.observacao})".strip()
    return texto


# --- O pedido ---


def _colapsado(texto: str) -> str:
    return " ".join(texto.split())


def contexto_do_trecho(paginas: list[str], pagina: int, trecho: str) -> str:
    """O texto em volta do trecho, na página dele (1-based, do texto juntado), com espaços
    colapsados. Trecho que não se acha na página (atravessa a quebra): o começo da página."""
    if not 1 <= pagina <= len(paginas):
        return ""
    texto = _colapsado(paginas[pagina - 1])
    plano = texto.casefold()
    inicio = plano.find(_colapsado(trecho)[:80].casefold())
    if inicio < 0:
        return texto[: CONTEXTO_ANTES + CONTEXTO_DEPOIS]
    fim = inicio + len(_colapsado(trecho))
    return texto[max(0, inicio - CONTEXTO_ANTES) : fim + CONTEXTO_DEPOIS]


@dataclass(frozen=True)
class PedidoArbitragem:
    pedido: Pedido
    # O texto enviado (trechos e contextos): a frase decisiva da resposta precisa estar nele.
    enviado: str


def _origem(pagina: int, retificacao: frozenset[int], informativas: frozenset[int]) -> str:
    if pagina in retificacao:
        return " (comunicado, errata ou resposta a esclarecimento)"
    if pagina in informativas:
        return " (minuta do contrato)"
    return ""


def montar_pedido(
    conflito: Conflito,
    paginas: list[str],
    config: ConfigArbitragem,
    paginas_de_retificacao: frozenset[int] = frozenset(),
    paginas_informativas: frozenset[int] = frozenset(),
) -> PedidoArbitragem:
    partes = [f"Campo: {conflito.descricao()}", ""]
    enviados: list[str] = []
    for indice, candidato in enumerate(conflito.candidatos):
        em_volta = contexto_do_trecho(paginas, candidato.pagina, candidato.trecho)
        origem = _origem(candidato.pagina, paginas_de_retificacao, paginas_informativas)
        bloco = (
            f"Trecho literal: {candidato.trecho}\n\nTexto em volta: {em_volta}"
            if em_volta
            else f"Trecho literal: {candidato.trecho}"
        )
        partes.append(
            f"Candidato {indice}: {rotulo(conflito.campo, candidato)}, página"
            f" {candidato.pagina}{origem}\n{delimitar(bloco, 'candidato')}\n"
        )
        enviados.extend((candidato.trecho, em_volta))
    pedido = Pedido(
        modelo=config.modelo,
        sistema=SISTEMA_ARBITRAGEM,
        texto="\n".join(partes),
        esquema=ESQUEMA_ARBITRAGEM,
        max_tokens=config.max_tokens,
        recusar_truncada=True,
        ferramenta=NOME_FERRAMENTA_ARBITRAGEM,
        descricao="Registra qual candidato vale para o campo em conflito, ou que é ambíguo",
    )
    return PedidoArbitragem(pedido, "\n".join(enviados))


# --- A decisão, em código ---


def _uma_frase(texto: str) -> str:
    plano = _colapsado(texto)
    return plano if len(plano) <= MAX_MOTIVO else plano[: MAX_MOTIVO - 1].rstrip() + "…"


def escolha_valida(
    conflito: Conflito, resposta: RespostaArbitragem, enviado: str
) -> tuple[int, str] | None:
    """(índice, motivo) se a escolha vale; None mantém o conflito."""
    if resposta.ambiguo or resposta.valor_escolhido_indice is None:
        return None
    indice = resposta.valor_escolhido_indice
    if not 0 <= indice < len(conflito.candidatos):
        return None
    motivo = _uma_frase(resposta.motivo)
    if len(motivo) < MINIMO_MOTIVO:
        return None
    if not trecho_valido(resposta.trecho_decisivo, enviado):
        return None
    if sem_numero_conferido(conflito.campo, conflito.candidatos[indice]):
        return None
    return indice, motivo


def aplicar(exigencias: Exigencias, conflito: Conflito, indice: int, motivo: str) -> Evidencia:
    """Troca o campo pelo candidato escolhido, sem `conflito`, com o motivo e os candidatos (o
    rastro). Muda `exigencias` no lugar e devolve a evidência nova."""
    antiga = conflito.evidencia
    escolhido = conflito.candidatos[indice]
    novo = escolhido.model_copy(
        update={
            "conflito": False,
            "arbitragem": motivo,
            "candidatos": antiga.candidatos,
            # Marcas do campo inteiro, não do valor: continuam.
            "origem": antiga.origem,
            "divergencia": antiga.divergencia,
        }
    )
    if isinstance(novo, IndiceContabil):
        posicao = next(i for i, x in enumerate(exigencias.indices_contabeis) if x is antiga)
        exigencias.indices_contabeis[posicao] = novo
    else:
        setattr(exigencias, conflito.campo, novo)
    return novo


# --- A rodada de um edital ---

Desfecho = Literal["resolvido", "ambiguo", "recusada", "falhou", "teto", "sem_cache"]
# Desfechos em que a arbitragem não chegou a decidir: a análise é gravada sem a arbitragem na
# versão, e a próxima rodada tenta de novo (Sonnet fora do ar, teto do mês na reanálise em massa).
NAO_DECIDIDOS: frozenset[str] = frozenset({"falhou", "teto", "sem_cache"})


@dataclass
class ResultadoArbitragem:
    """O que a arbitragem fez num edital (para o log, a medição e os testes)."""

    desfechos: list[tuple[str, Desfecho]] = field(default_factory=list)
    estimado_usd: Decimal = Decimal(0)

    def contagem(self) -> dict[str, int]:
        return dict(Counter(desfecho for _, desfecho in self.desfechos))

    @property
    def incompleta(self) -> bool:
        """Algum conflito ficou sem decisão por falha, teto ou falta de cache (não por
        `ambiguo` nem por resposta recusada, que são decisão e se repetiriam)."""
        return any(desfecho in NAO_DECIDIDOS for _, desfecho in self.desfechos)


def _em_cache(provedor: Provedor, pedido: Pedido) -> bool:
    consultar = getattr(provedor, "tem_em_cache", None)
    return bool(consultar(pedido)) if callable(consultar) else False


def arbitrar_conflitos(
    exigencias: Exigencias,
    paginas: list[str],
    provedor: Provedor,
    config_ia: ConfigIA,
    config: ConfigArbitragem,
    gasto_mes: Callable[[], Decimal],
    paginas_de_retificacao: frozenset[int] = frozenset(),
    paginas_informativas: frozenset[int] = frozenset(),
) -> ResultadoArbitragem:
    """Arbitra os campos de `em_conflito` e troca, no lugar, os que tiverem escolha válida.

    Nunca levanta por causa do modelo: falha, resposta inválida, teto e falta de cache deixam o
    campo como estava e ficam no log. `gasto_mes` devolve o que o modelo da arbitragem já gastou
    no mês; o teto mensal geral da IA continua no `antes_de_chamar` do provedor."""
    resultado = ResultadoArbitragem()
    if not config.ativa:
        return resultado
    conflitos = em_conflito(exigencias)[: config.max_itens_por_edital]
    preco = config_ia.preco(config.modelo)
    for conflito in conflitos:
        try:
            desfecho, parar = _arbitrar_um(
                exigencias,
                conflito,
                paginas,
                provedor,
                config,
                preco,
                gasto_mes,
                resultado,
                paginas_de_retificacao,
                paginas_informativas,
            )
        except Exception as erro:  # banco, cache, bug: o campo fica como estava
            desfecho, parar = "falhou", False
            logger.warning(
                "arbitragem_falhou",
                extra={"campo": conflito.campo, "erro": f"{type(erro).__name__}: {erro}"[:300]},
            )
        resultado.desfechos.append((conflito.campo, desfecho))
        if parar:
            break
    if resultado.desfechos:
        logger.info(
            "arbitragem_concluida",
            extra={"modelo": config.modelo, "versao": VERSAO_ARBITRAGEM, **resultado.contagem()},
        )
    return resultado


def _arbitrar_um(
    exigencias: Exigencias,
    conflito: Conflito,
    paginas: list[str],
    provedor: Provedor,
    config: ConfigArbitragem,
    preco: PrecoModelo,
    gasto_mes: Callable[[], Decimal],
    resultado: ResultadoArbitragem,
    paginas_de_retificacao: frozenset[int],
    paginas_informativas: frozenset[int],
) -> tuple[Desfecho, bool]:
    """Um conflito: (desfecho, parar a rodada). Erro do modelo vira desfecho; erro de outra
    natureza sobe para `arbitrar_conflitos`, que o trata como falha."""
    campo = conflito.campo
    montado = montar_pedido(conflito, paginas, config, paginas_de_retificacao, paginas_informativas)
    pedido = montado.pedido
    if not _em_cache(provedor, pedido):
        estimativa = estimar(pedido, preco)
        if resultado.estimado_usd + estimativa > config.teto_edital_usd:
            logger.warning("arbitragem_teto_edital", extra={"campo": campo})
            return "teto", False
        try:
            gasto = gasto_mes()
        except Exception:
            logger.exception("arbitragem_gasto_ilegivel")
            return "falhou", True
        if gasto + estimativa > config.teto_mensal_usd:
            logger.warning(
                "arbitragem_teto_mensal",
                extra={"gasto_mes_usd": str(gasto), "teto_usd": str(config.teto_mensal_usd)},
            )
            # O teto do mês vale para os outros conflitos também: não adianta seguir.
            return "teto", True
        resultado.estimado_usd += estimativa
    try:
        resposta = provedor.gerar(pedido)
        lida = RespostaArbitragem.model_validate_json(resposta.texto)
    except TetoAtingido:
        logger.warning("arbitragem_teto_geral", extra={"campo": campo})
        return "teto", True
    except RespostaAusente:
        logger.warning("arbitragem_sem_cache", extra={"campo": campo})
        return "sem_cache", False
    except ValidationError as erro:
        logger.warning("arbitragem_invalida", extra={"campo": campo, "erros": erro.error_count()})
        return "recusada", False
    except Exception as erro:  # fora do ar, chave ausente, throttling: não bloqueia
        logger.warning(
            "arbitragem_falhou",
            extra={"campo": campo, "erro": f"{type(erro).__name__}: {erro}"[:300]},
        )
        return "falhou", False
    escolha = escolha_valida(conflito, lida, montado.enviado)
    if escolha is None:
        return ("ambiguo" if lida.ambiguo else "recusada"), False
    aplicar(exigencias, conflito, *escolha)
    return "resolvido", False
