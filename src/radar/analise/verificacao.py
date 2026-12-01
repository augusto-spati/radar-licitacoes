"""Verificação cruzada: um segundo modelo, de outra família e in-region, relê às cegas os campos
que decidem o veredito.

Depois da normalização e antes da comparação final, cada evidência que decide o veredito
(capital, patrimônio, índices, atestado com quantidade, consórcio, visita técnica, ME/EPP,
garantia, subcontratação) vira uma pergunta ao segundo modelo ("qual é o capital social mínimo
exigido?"). Ele NÃO recebe o valor nem o trecho do primeiro: recebe a pergunta, a página citada
com as vizinhas (±1) e as páginas que o filtro de habilitação do campo indicar (as que mais
falam do assunto). Devolve valor e trecho, e a comparação é feita aqui, em código:

- Trecho que não existe literalmente no texto enviado (espaços e caixa à parte), número que não
  está escrito no trecho, `encontrado` falso ou resposta inválida: sem selo (vazio).
- Trecho válido e valor igual (categorias) ou a menos de 0,5% (números): `confirmada`, que o
  painel mostra como "Conferido por um 2º modelo".
- Trecho válido e valor diferente: `divergente`, e a comparação dá `verificar` no item. O número
  do primeiro nunca é trocado e nada é promovido a `atende`.

A análise nunca para por causa da verificação: modelo fora do ar, teto e falta de cache no
replay ficam no log e o campo fica como estava.

Economia: só roda quando ela pode mudar o veredito. Veredito que seria `apto`: todos os itens
`atende` dos campos críticos (o falso apto é o erro que mais custa). `inapto`: só os itens
`nao_atende` (o que elimina). `verificar`: nada (o item já vai para quem lê).

Custo: as chamadas passam pelo mesmo `ProvedorComCache` da extração, então cada resposta paga
vai para `resposta_llm` (entra no teto mensal geral) e o cache é por hash do pedido (modelo,
prompt, pergunta e páginas). O cache é consultado antes dos tetos: resposta guardada não custa e
não é barrada. O teto próprio (`[verificacao]` em `config/ia.toml`) soma em `resposta_llm` só o
modelo da verificação, que por isso precisa ser de outra família que o modelo que extraiu.
"""

import logging
import re
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from importlib import resources
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from radar.analise.cache import RespostaAusente, versao_prompt
from radar.analise.comparacao import Comparacao
from radar.analise.custos import TetoAtingido, estimar
from radar.analise.exigencias import (
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    Subcontratacao,
    ValorEvidencia,
    Verificacao,
)
from radar.analise.extrator import delimitar
from radar.analise.normalizacao import (
    MINIMO_TRECHO,
    normalizar_unidade,
    numeros_do_texto,
    sem_acento,
)
from radar.analise.provedor import (
    PREFIXO_CLAUDE_API,
    PREFIXOS_PROIBIDOS,
    ConfigIA,
    Pedido,
    Provedor,
    validar_modelo,
)

logger = logging.getLogger(__name__)

SISTEMA_VERIFICACAO: str = (
    resources.files("radar.analise").joinpath("prompts/verificacao.md").read_text(encoding="utf-8")
)
NOME_FERRAMENTA_VERIFICACAO = "registrar_leitura"
# Muda à mão quando a lógica em código muda (perguntas, páginas enviadas, regra de comparação):
# entra na versão, e a versão entra na da análise quando a verificação está ligada.
VERSAO_CODIGO_VERIFICACAO = "2"
# Página citada inteira até este tamanho; acima, uma janela em volta do trecho. Das vizinhas
# vai o fim da anterior e o começo da seguinte (onde a frase cortada na virada continua).
MAX_CARACTERES_PAGINA = 8000
MAX_CARACTERES_VIZINHA = 3000
# Páginas a mais, além da citada ±1, escolhidas pelo filtro de habilitação do campo.
MAX_PAGINAS_DO_FILTRO = 2
# Números: o segundo valor vale como o mesmo a menos de 0,5% do primeiro.
TOLERANCIA = Decimal("0.005")


class RespostaVerificacao(BaseModel):
    """O que o segundo modelo devolve. No modo ferramenta alguns modelos omitem campos vazios
    (sonda de 2026-11-26): só `encontrado` é obrigatório, e só como booleano de verdade
    ("true", "yes" ou 1 não valem)."""

    model_config = ConfigDict(extra="ignore")

    encontrado: StrictBool
    valor: str = ""
    numero: float | None = Field(default=None, allow_inf_nan=False)
    unidade: str = ""
    trecho: str = ""


ESQUEMA_VERIFICACAO: dict[str, Any] = {
    "type": "object",
    "properties": {
        "encontrado": {"type": "boolean"},
        "valor": {"type": "string"},
        "numero": {"type": ["number", "null"]},
        "unidade": {"type": "string"},
        "trecho": {"type": "string"},
    },
    "required": ["encontrado", "valor", "numero", "unidade", "trecho"],
    "additionalProperties": False,
}
# Muda com o prompt, o esquema ou a lógica em código (o cache por hash muda com o pedido).
VERSAO_VERIFICACAO = versao_prompt(
    f"{SISTEMA_VERIFICACAO}\ncodigo:{VERSAO_CODIGO_VERIFICACAO}", ESQUEMA_VERIFICACAO
)


@dataclass(frozen=True)
class ConfigVerificacao:
    ativa: bool
    modelo: str
    teto_mensal_usd: Decimal
    teto_edital_usd: Decimal
    max_tokens: int
    max_itens_por_edital: int


def familia(modelo: str) -> str:
    """Fornecedor do modelo: `anthropic` para Claude pela API da Anthropic (`claude-api:`) ou
    no Bedrock; sem o perfil geográfico (`us.amazon.nova-pro` é `amazon`)."""
    if modelo.startswith(PREFIXO_CLAUDE_API):
        return "anthropic"
    for prefixo in PREFIXOS_PROIBIDOS:
        if modelo.startswith(prefixo):
            modelo = modelo.removeprefix(prefixo)
            break
    return modelo.split(".", 1)[0]


def carregar_config_verificacao(
    caminho: Path, config_ia: ConfigIA, modelo_extracao: str | None = None
) -> ConfigVerificacao:
    """Seção `[verificacao]` de `config/ia.toml`. Sem a seção, desligada.

    `ativa` tem de ser booleano (`"false"` em string falha). Ligada, o modelo tem de ser
    in-region (`validar_modelo`), ter preço em `[modelos]`, ser de outra família que o modelo
    que de fato extrai (`modelo_extracao`, ou o `modelo_padrao`) e os tetos têm de caber no
    teto mensal da IA."""
    with caminho.open("rb") as arquivo:
        dados = tomllib.load(arquivo)
    secao = dados.get("verificacao")
    if not isinstance(secao, dict):
        return ConfigVerificacao(False, "", Decimal(0), Decimal(0), 0, 0)
    ativa = secao.get("ativa", False)
    if not isinstance(ativa, bool):
        raise ValueError(f"[verificacao] ativa precisa ser true ou false, veio {ativa!r}")
    config = ConfigVerificacao(
        ativa=ativa,
        modelo=str(secao["modelo"]),
        teto_mensal_usd=Decimal(str(secao["teto_mensal_usd"])),
        teto_edital_usd=Decimal(str(secao["teto_edital_usd"])),
        max_tokens=int(secao["max_tokens"]),
        max_itens_por_edital=int(secao["max_itens_por_edital"]),
    )
    if not config.ativa:
        # Desligada não chama nada: um teto da IA baixado para teste não a derruba.
        return config
    validar_modelo(config.modelo, config_ia.regiao)
    if config_ia.preco(config.modelo).so_avaliacao:
        raise ValueError(f"modelo da verificação {config.modelo!r} é só de avaliação")
    extrai = modelo_extracao or config_ia.modelo_padrao
    if familia(config.modelo) == familia(extrai):
        raise ValueError(
            f"verificação com {config.modelo!r}: precisa ser de outra família que o modelo"
            f" que extrai ({extrai!r})"
        )
    if not Decimal(0) < config.teto_edital_usd <= config.teto_mensal_usd:
        raise ValueError("tetos da verificação: 0 < edital <= mês")
    if config.teto_mensal_usd > config_ia.teto_mensal_usd:
        raise ValueError("teto mensal da verificação acima do teto mensal da IA")
    return config


# --- O que conferir ---

Evidencia = ValorEvidencia | CategoriaEvidencia | IndiceContabil | Atestado

_NUMERO_EM_REAIS = (
    " Em `numero`: o valor em reais; se o edital exige um percentual (do valor estimado, da"
    " proposta, do lote), o percentual."
)
_PERGUNTAS = {
    "capital_social_minimo": "Qual é o capital social mínimo exigido do licitante?"
    + _NUMERO_EM_REAIS,
    "patrimonio_liquido_minimo": "Qual é o patrimônio líquido mínimo exigido do licitante?"
    + _NUMERO_EM_REAIS,
    "garantia_proposta_percentual": "Qual é a garantia da proposta exigida? Em `numero`: o"
    " percentual do valor.",
    "garantia_contratual_percentual": "Qual é a garantia contratual exigida? Em `numero`: o"
    " percentual do valor do contrato.",
    "visita_tecnica": "A visita técnica é obrigatória, facultativa ou não exigida? Em `valor`:"
    " obrigatoria, facultativa ou nao_exigida.",
    "consorcio": "A participação de empresas reunidas em consórcio é vedada ou permitida? Em"
    " `valor`: vedado ou permitido.",
    "me_epp": "A participação é exclusiva para ME/EPP, tem cota reservada ou é ampla? Em"
    " `valor`: exclusiva, cota ou ampla.",
    "subcontratacao": "A subcontratação é vedada, parcial ou permitida? Em `valor`: vedada,"
    " parcial ou permitida; em `numero`, o teto em % quando o edital dá.",
}
_OPCOES = {
    "visita_tecnica": ("obrigatoria", "facultativa", "nao_exigida"),
    "consorcio": ("vedado", "permitido"),
    "me_epp": ("exclusiva", "cota", "ampla"),
    "subcontratacao": ("vedada", "parcial", "permitida"),
}
# Filtro de habilitação: as páginas que mais citam estes termos (sem acento) vão junto.
_TERMOS = {
    "capital_social_minimo": ("capital social", "capital minimo"),
    "patrimonio_liquido_minimo": ("patrimonio liquido",),
    "garantia_proposta_percentual": ("garantia da proposta", "garantia de proposta"),
    "garantia_contratual_percentual": ("garantia contratual", "garantia de execucao"),
    "visita_tecnica": ("visita tecnica", "vistoria"),
    "consorcio": ("consorcio",),
    "me_epp": ("microempresa", "me/epp", "pequeno porte", "exclusiv"),
    "subcontratacao": ("subcontrata",),
    "atestados": ("atestado", "capacidade tecnica", "quantitativo"),
    "indice": ("liquidez", "solvencia", "endividamento", "indice"),
}
_NUMERICOS = frozenset(
    {
        "capital_social_minimo",
        "patrimonio_liquido_minimo",
        "garantia_proposta_percentual",
        "garantia_contratual_percentual",
        "atestados",
    }
)
_INDICES = {"lg": "liquidez geral", "lc": "liquidez corrente", "sg": "solvência geral"}
_INDICES["eg"] = "endividamento geral"


@dataclass(frozen=True)
class ItemVerificavel:
    """Uma evidência que decide o veredito, com o campo do item da comparação."""

    campo: str
    evidencia: Evidencia

    @property
    def indice(self) -> bool:
        return self.campo.startswith("indice_")

    @property
    def numerico(self) -> bool:
        return self.indice or self.campo in _NUMERICOS

    def termos(self) -> tuple[str, ...]:
        return _TERMOS["indice" if self.indice else self.campo]

    def pergunta(self) -> str:
        """A pergunta ao segundo modelo, sem o valor nem o trecho do primeiro."""
        if self.indice:
            sigla = self.campo.removeprefix("indice_")
            nome = _INDICES.get(sigla, sigla)
            return (
                f"Qual é o limite exigido para o índice {sigla.upper()} ({nome})? Em `numero`:"
                " o limite; em `valor`: o operador (>=, >, <= ou <)."
            )
        if self.campo == "atestados":
            assert isinstance(self.evidencia, Atestado)
            servico = delimitar(self.evidencia.descricao, "servico")
            return (
                "Qual é a quantidade mínima exigida em atestado de capacidade técnica para o"
                f" serviço abaixo? Em `numero` e `unidade`: a quantidade e a unidade.\n{servico}"
            )
        return _PERGUNTAS[self.campo]


def verificaveis(exigencias: Exigencias) -> list[ItemVerificavel]:
    """As evidências dos campos que decidem o veredito, na ordem da comparação. Atestado só
    com quantidade (sem ela, não há número a conferir)."""
    e = exigencias
    itens: list[ItemVerificavel] = []
    for campo, valor in (
        ("capital_social_minimo", e.capital_social_minimo),
        ("patrimonio_liquido_minimo", e.patrimonio_liquido_minimo),
    ):
        if valor is not None:
            itens.append(ItemVerificavel(campo, valor))
    itens.extend(ItemVerificavel(f"indice_{i.indice}", i) for i in e.indices_contabeis)
    for campo, evidencia in (
        ("garantia_proposta_percentual", e.garantia_proposta_percentual),
        ("garantia_contratual_percentual", e.garantia_contratual_percentual),
        ("visita_tecnica", e.visita_tecnica),
        ("consorcio", e.consorcio),
        ("subcontratacao", e.subcontratacao),
        ("me_epp", e.me_epp),
    ):
        if evidencia is not None:
            itens.append(ItemVerificavel(campo, evidencia))
    itens.extend(ItemVerificavel("atestados", a) for a in e.atestados if a.quantidade is not None)
    return itens


def a_conferir(exigencias: Exigencias, comparacao: Comparacao) -> list[ItemVerificavel]:
    """Os itens que valem a chamada, dado o veredito que a comparação daria sem verificação.

    `apto`: os críticos que deram `atende`. `inapto`: os que deram `nao_atende`. `verificar`:
    nenhum. O item da comparação casa com a evidência pelo campo, o trecho e a página."""
    if comparacao.veredito == "verificar":
        return []
    alvo = "atende" if comparacao.veredito == "apto" else "nao_atende"
    decidem = {(i.campo, i.trecho, i.pagina) for i in comparacao.itens if i.situacao == alvo}
    return [
        item
        for item in verificaveis(exigencias)
        if item.evidencia.verificacao == ""
        and (item.campo, item.evidencia.trecho, item.evidencia.pagina) in decidem
    ]


# --- O pedido ---


def _janela(texto: str, ancora: str, tamanho: int) -> str:
    if len(texto) <= tamanho:
        return texto
    posicao = sem_acento(texto).find(sem_acento(ancora[:80])) if ancora else -1
    if posicao < 0:
        return texto[:tamanho]
    inicio = max(0, posicao - (tamanho - len(ancora)) // 2)
    return texto[inicio : inicio + tamanho]


def paginas_do_filtro(
    paginas: list[str], termos: tuple[str, ...], fora: set[int], limite: int
) -> list[int]:
    """As `limite` páginas (1-based) que mais citam os termos, fora as de `fora`."""
    contagem: list[tuple[int, int]] = []
    for numero, texto in enumerate(paginas, start=1):
        if numero in fora:
            continue
        plano = sem_acento(texto)
        vezes = sum(plano.count(termo) for termo in termos)
        if vezes:
            contagem.append((-vezes, numero))
    return sorted(numero for _, numero in sorted(contagem)[:limite])


def contexto(paginas: list[str], pagina: int, termos: tuple[str, ...] = ()) -> str:
    """A página citada (1-based, do texto juntado), as vizinhas e as do filtro, em ordem, com o
    marcador de página. Da citada e das do filtro, uma janela em volta do primeiro termo."""
    perto = {p for p in (pagina - 1, pagina, pagina + 1) if 1 <= p <= len(paginas)}
    extras = paginas_do_filtro(paginas, termos, perto, MAX_PAGINAS_DO_FILTRO) if termos else []

    def ancora(texto: str) -> str:
        plano = sem_acento(texto)
        for termo in termos:
            posicao = plano.find(termo)
            if posicao >= 0:
                return texto[posicao : posicao + len(termo)]
        return ""

    partes: list[str] = []
    for numero in sorted(perto | set(extras)):
        texto = paginas[numero - 1]
        if numero == pagina - 1:
            texto = texto[-MAX_CARACTERES_VIZINHA:]
        elif numero == pagina + 1:
            texto = texto[:MAX_CARACTERES_VIZINHA]
        else:
            texto = _janela(texto, ancora(texto), MAX_CARACTERES_PAGINA)
        partes.append(f"[[pagina {numero}]]\n{texto}")
    return "\n".join(partes)


@dataclass(frozen=True)
class PedidoVerificacao:
    pedido: Pedido
    # O texto das páginas enviado (sem as tags): o trecho da resposta precisa estar nele.
    enviado: str


def montar_pedido(
    item: ItemVerificavel, paginas: list[str], config: ConfigVerificacao
) -> PedidoVerificacao:
    enviado = contexto(paginas, item.evidencia.pagina, item.termos())
    texto = f"Pergunta: {item.pergunta()}\n\n{delimitar(enviado)}"
    pedido = Pedido(
        modelo=config.modelo,
        sistema=SISTEMA_VERIFICACAO,
        texto=texto,
        esquema=ESQUEMA_VERIFICACAO,
        max_tokens=config.max_tokens,
        recusar_truncada=True,
        ferramenta=NOME_FERRAMENTA_VERIFICACAO,
        descricao="Registra o valor que o edital dá para o campo e o trecho que o diz",
    )
    return PedidoVerificacao(pedido, enviado)


# --- A comparação, em código ---


def _plano(texto: str) -> str:
    return " ".join(texto.split()).casefold()


def trecho_valido(trecho: str, enviado: str) -> bool:
    """O trecho existe literalmente no texto enviado (espaços e caixa à parte) e não é curto
    demais para ancorar em qualquer lugar."""
    plano = _plano(trecho)
    return len(plano) >= MINIMO_TRECHO and plano in _plano(enviado)


def _perto(a: Decimal, b: Decimal) -> bool:
    if b == 0:
        return a == 0
    return abs(a - b) <= abs(b) * TOLERANCIA


def _categoria(valor: str) -> str:
    return re.sub(r"[\s-]+", "_", sem_acento(valor).strip())


def _numeros_extraidos(item: ItemVerificavel) -> list[Decimal]:
    e = item.evidencia
    if isinstance(e, ValorEvidencia):
        return [n for n in (e.numero, e.percentual) if n is not None]
    if isinstance(e, IndiceContabil):
        return [] if e.numero is None else [e.numero]
    if isinstance(e, Atestado):
        return [] if e.quantidade is None else [e.quantidade]
    if isinstance(e, Subcontratacao) and e.percentual_maximo is not None:
        return [e.percentual_maximo]
    return []


def avaliar_resposta(
    item: ItemVerificavel, resposta: RespostaVerificacao, enviado: str
) -> Verificacao:
    """A marca da evidência, dada a leitura do segundo modelo. Vazio = sem selo."""
    if not resposta.encontrado or not trecho_valido(resposta.trecho, enviado):
        return ""
    if item.numerico:
        if resposta.numero is None:
            return ""
        numero = Decimal(str(resposta.numero))
        lidos = {numero}
        if item.campo == "atestados" and resposta.unidade.strip():
            lidos.add(numero * normalizar_unidade(resposta.unidade)[1])
        # O número da resposta precisa estar escrito no trecho dela (o mesmo lastro da extração).
        if numero not in numeros_do_texto(resposta.trecho):
            return ""
        extraidos = _numeros_extraidos(item)
        return "confirmada" if any(_perto(a, b) for a in lidos for b in extraidos) else "divergente"
    valor = _categoria(resposta.valor)
    if valor not in _OPCOES[item.campo]:
        return ""
    e = item.evidencia
    assert isinstance(e, CategoriaEvidencia)
    if valor != e.valor:
        return "divergente"
    teto = _numeros_extraidos(item)
    if teto and resposta.numero is not None:
        numero = Decimal(str(resposta.numero))
        if numero in numeros_do_texto(resposta.trecho) and not _perto(numero, teto[0]):
            return "divergente"
    return "confirmada"


# --- A rodada de um edital ---

Desfecho = Literal["confirmada", "divergente", "sem_selo", "falhou", "teto", "sem_cache"]


@dataclass
class ResultadoVerificacao:
    """O que a verificação fez num edital (para o log e para os testes)."""

    desfechos: list[tuple[str, Desfecho]] = field(default_factory=list)
    estimado_usd: Decimal = Decimal(0)

    def contagem(self) -> dict[str, int]:
        return dict(Counter(desfecho for _, desfecho in self.desfechos))


def _em_cache(provedor: Provedor, pedido: Pedido) -> bool:
    """O provedor (um `ProvedorComCache`) já tem a resposta: ela não custa nada."""
    consultar = getattr(provedor, "tem_em_cache", None)
    return bool(consultar(pedido)) if callable(consultar) else False


def verificar_exigencias(
    exigencias: Exigencias,
    comparacao: Comparacao,
    paginas: list[str],
    provedor: Provedor,
    config_ia: ConfigIA,
    config: ConfigVerificacao,
    gasto_mes: Callable[[], Decimal],
) -> ResultadoVerificacao:
    """Confere os itens de `a_conferir` e marca `verificacao` nas evidências (no lugar).

    Nunca levanta por causa do modelo: falha, resposta inválida, teto e falta de cache no
    replay deixam a evidência como estava e ficam no log. `gasto_mes` devolve o que o modelo da
    verificação já gastou no mês (em `resposta_llm`, já com as chamadas anteriores deste
    edital); o teto mensal geral da IA continua no `antes_de_chamar` do provedor."""
    resultado = ResultadoVerificacao()
    if not config.ativa:
        return resultado
    itens = a_conferir(exigencias, comparacao)[: config.max_itens_por_edital]
    preco = config_ia.preco(config.modelo)
    for item in itens:
        montado = montar_pedido(item, paginas, config)
        pedido = montado.pedido
        if not _em_cache(provedor, pedido):
            estimativa = estimar(pedido, preco)
            if resultado.estimado_usd + estimativa > config.teto_edital_usd:
                resultado.desfechos.append((item.campo, "teto"))
                logger.warning("verificacao_teto_edital", extra={"campo": item.campo})
                continue
            try:
                gasto = gasto_mes()
            except Exception:
                logger.exception("verificacao_gasto_ilegivel")
                resultado.desfechos.append((item.campo, "falhou"))
                break
            if gasto + estimativa > config.teto_mensal_usd:
                resultado.desfechos.append((item.campo, "teto"))
                logger.warning(
                    "verificacao_teto_mensal",
                    extra={"gasto_mes_usd": str(gasto), "teto_usd": str(config.teto_mensal_usd)},
                )
                continue
            resultado.estimado_usd += estimativa
        try:
            resposta = provedor.gerar(pedido)
            lida = RespostaVerificacao.model_validate_json(resposta.texto)
        except TetoAtingido:
            # Teto mensal geral da IA: o resto da rodada também para (na extração seguinte).
            resultado.desfechos.append((item.campo, "teto"))
            logger.warning("verificacao_teto_geral", extra={"campo": item.campo})
            break
        except RespostaAusente:
            # Replay (evals) sem a resposta gravada: não é "sem divergência", é "não verificado".
            resultado.desfechos.append((item.campo, "sem_cache"))
            logger.warning("verificacao_sem_cache", extra={"campo": item.campo})
            continue
        except ValidationError as erro:
            resultado.desfechos.append((item.campo, "falhou"))
            logger.warning(
                "verificacao_invalida", extra={"campo": item.campo, "erros": erro.error_count()}
            )
            continue
        except Exception as erro:  # modelo fora do ar, throttling, timeout: não bloqueia
            resultado.desfechos.append((item.campo, "falhou"))
            logger.warning(
                "verificacao_falhou",
                extra={"campo": item.campo, "erro": f"{type(erro).__name__}: {erro}"[:300]},
            )
            continue
        marca = avaliar_resposta(item, lida, montado.enviado)
        if marca == "":
            resultado.desfechos.append((item.campo, "sem_selo"))
            continue
        item.evidencia.verificacao = marca
        resultado.desfechos.append(
            (item.campo, "confirmada" if marca == "confirmada" else "divergente")
        )
    if resultado.desfechos:
        logger.info(
            "verificacao_concluida",
            extra={"modelo": config.modelo, "versao": VERSAO_VERIFICACAO, **resultado.contagem()},
        )
    return resultado


# --- Saúde: divergência por campo ---


def divergencia_por_campo(exigencias: Iterable[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    """De `analise_edital.exigencias` (JSON) → {campo: (verificados, divergentes)}.

    Base das linhas "verificação cruzada diverge" de `radar ia saude` e do
    `verificacao_por_campo` de `GET /api/saude-ia` (`radar.analise.saude`)."""
    contagem: dict[str, list[int]] = {}
    for dados in exigencias:
        for item in verificaveis(Exigencias.model_validate(dados)):
            marca = item.evidencia.verificacao
            if not marca:
                continue
            campo = "indice_contabil" if item.indice else item.campo
            par = contagem.setdefault(campo, [0, 0])
            par[0] += 1
            par[1] += marca == "divergente"
    return {campo: (v, d) for campo, (v, d) in sorted(contagem.items())}
