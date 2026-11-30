"""Verificação cruzada: um segundo modelo, de outra família e in-region, confere os campos que
decidem o veredito.

Depois da normalização e antes da comparação final, cada evidência que decide o veredito
(capital, patrimônio, índices, atestado com quantidade, consórcio, visita técnica, ME/EPP,
garantia, subcontratação) vai ao segundo modelo com a página citada e as vizinhas (±1). Ele
responde, por ferramenta, se o texto sustenta o valor extraído.

- Concorda: a evidência fica com `verificacao = "confirmada"` (o painel mostra "conferido por
  2 modelos").
- Discorda: `verificacao = "divergente"`, e a comparação dá `verificar` no item. O número nunca
  é trocado e nada é promovido a `atende`.
- Falhou (modelo fora do ar, resposta que não valida, teto): a evidência fica como estava, sem
  marca, e o motivo vai para o log. A análise nunca para por causa da verificação.

Economia: só roda quando ela pode mudar o veredito. Veredito que seria `apto`: todos os itens
`atende` dos campos críticos (o falso apto é o erro que mais custa). `inapto`: só os itens
`nao_atende` (o que elimina). `verificar`: nada (o item já vai para quem lê).

Custo: as chamadas passam pelo mesmo `ProvedorComCache` da extração, então cada resposta paga
vai para `resposta_llm` (entra no teto mensal geral) e o cache é por hash do pedido, que leva o
modelo, o prompt, o campo, o valor, o trecho e as páginas. O teto próprio (`[verificacao]` em
`config/ia.toml`) soma em `resposta_llm` só o modelo da verificação, que por isso precisa ser
outro que o da extração (`carregar_config_verificacao` recusa o mesmo modelo e a mesma família).
"""

import logging
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from importlib import resources
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from radar.analise.cache import versao_prompt
from radar.analise.comparacao import Comparacao
from radar.analise.custos import TetoAtingido, estimar
from radar.analise.exigencias import (
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    Subcontratacao,
    ValorEvidencia,
)
from radar.analise.extrator import delimitar
from radar.analise.provedor import ConfigIA, Pedido, Provedor, validar_modelo

logger = logging.getLogger(__name__)

SISTEMA_VERIFICACAO: str = (
    resources.files("radar.analise").joinpath("prompts/verificacao.md").read_text(encoding="utf-8")
)
NOME_FERRAMENTA_VERIFICACAO = "registrar_verificacao"
# Página citada inteira até este tamanho; acima, uma janela em volta do trecho. Das vizinhas
# vai o fim da anterior e o começo da seguinte (onde a frase cortada na virada continua).
MAX_CARACTERES_PAGINA = 8000
MAX_CARACTERES_VIZINHA = 3000


class RespostaVerificacao(BaseModel):
    """O que o segundo modelo devolve. No modo ferramenta alguns modelos omitem campos vazios
    (sonda de 2026-11-26): só `sustenta` é obrigatório."""

    model_config = ConfigDict(extra="ignore")

    sustenta: bool
    valor_no_trecho: str = ""
    trecho: str = ""


ESQUEMA_VERIFICACAO: dict[str, Any] = {
    "type": "object",
    "properties": {
        "sustenta": {"type": "boolean"},
        "valor_no_trecho": {"type": "string"},
        "trecho": {"type": "string"},
    },
    "required": ["sustenta", "valor_no_trecho", "trecho"],
    "additionalProperties": False,
}
# Muda com o texto do prompt ou o esquema (o cache por hash também muda com eles).
VERSAO_VERIFICACAO = versao_prompt(SISTEMA_VERIFICACAO, ESQUEMA_VERIFICACAO)


@dataclass(frozen=True)
class ConfigVerificacao:
    ativa: bool
    modelo: str
    teto_mensal_usd: Decimal
    teto_edital_usd: Decimal
    max_tokens: int
    max_itens_por_edital: int


def _familia(modelo: str) -> str:
    return modelo.split(".", 1)[0]


def carregar_config_verificacao(caminho: Path, config_ia: ConfigIA) -> ConfigVerificacao:
    """Seção `[verificacao]` de `config/ia.toml`. Sem a seção, desligada.

    Ligada, o modelo tem de ser in-region (`validar_modelo`), ter preço em `[modelos]`, ser de
    outra família que o `modelo_padrao` e os tetos têm de caber no teto mensal da IA."""
    with caminho.open("rb") as arquivo:
        dados = tomllib.load(arquivo)
    secao = dados.get("verificacao")
    if not isinstance(secao, dict):
        return ConfigVerificacao(False, "", Decimal(0), Decimal(0), 0, 0)
    config = ConfigVerificacao(
        ativa=bool(secao.get("ativa", False)),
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
    config_ia.preco(config.modelo)
    if _familia(config.modelo) == _familia(config_ia.modelo_padrao):
        raise ValueError(
            f"verificação com {config.modelo!r}: precisa ser de outra família que o modelo"
            f" da extração ({config_ia.modelo_padrao!r})"
        )
    if not Decimal(0) < config.teto_edital_usd <= config.teto_mensal_usd:
        raise ValueError("tetos da verificação: 0 < edital <= mês")
    if config.teto_mensal_usd > config_ia.teto_mensal_usd:
        raise ValueError("teto mensal da verificação acima do teto mensal da IA")
    return config


# --- O que conferir ---

Evidencia = ValorEvidencia | CategoriaEvidencia | IndiceContabil | Atestado

_DESCRICAO = {
    "capital_social_minimo": "capital social mínimo exigido do licitante",
    "patrimonio_liquido_minimo": "patrimônio líquido mínimo exigido do licitante",
    "garantia_proposta_percentual": "garantia da proposta exigida, em % do valor",
    "garantia_contratual_percentual": "garantia contratual exigida, em % do valor do contrato",
    "visita_tecnica": "visita técnica (obrigatória, facultativa ou não prevista)",
    "consorcio": "participação de empresas em consórcio (vedada ou permitida)",
    "me_epp": "participação exclusiva ou cota para ME/EPP",
    "subcontratacao": "subcontratação (vedada, parcial com teto ou permitida)",
    "atestados": "atestado de capacidade técnica exigido (serviço e quantidade mínima)",
}


@dataclass(frozen=True)
class ItemVerificavel:
    """Uma evidência que decide o veredito, com o campo do item da comparação."""

    campo: str
    evidencia: Evidencia

    @property
    def descricao(self) -> str:
        if self.campo.startswith("indice_"):
            return f"índice contábil {self.campo.removeprefix('indice_').upper()} exigido"
        return _DESCRICAO[self.campo]


def _decimal(valor: Decimal) -> str:
    return f"{valor.normalize():f}"


def valor_extraido(item: ItemVerificavel) -> str:
    """O valor extraído em texto curto, como vai ao segundo modelo."""
    e = item.evidencia
    if isinstance(e, ValorEvidencia):
        if e.percentual is not None:
            base = "da proposta" if e.base_percentual == "proposta" else "do valor estimado"
            if e.base_percentual == "lote":
                base = "do valor do lote"
            return f"{_decimal(e.percentual)}% {base}"
        if e.numero is None:
            return "sem número"
        if item.campo.startswith("garantia"):
            return f"{_decimal(e.numero)}%"
        return f"R$ {_decimal(e.numero)}"
    if isinstance(e, IndiceContabil):
        numero = "?" if e.numero is None else _decimal(e.numero)
        return f"{e.indice.upper()} {e.operador or '?'} {numero}"
    if isinstance(e, Atestado):
        quantidade = "" if e.quantidade is None else f": {_decimal(e.quantidade)}"
        return f"{e.descricao}{quantidade} {e.unidade or ''}".rstrip()
    if isinstance(e, Subcontratacao) and e.percentual_maximo is not None:
        return f"{e.valor}, até {_decimal(e.percentual_maximo)}% do contrato"
    return e.valor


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


def _janela(texto: str, trecho: str, tamanho: int) -> str:
    if len(texto) <= tamanho:
        return texto
    posicao = texto.find(trecho[:80]) if trecho else -1
    if posicao < 0:
        return texto[:tamanho]
    inicio = max(0, posicao - (tamanho - len(trecho)) // 2)
    return texto[inicio : inicio + tamanho]


def contexto(paginas: list[str], pagina: int, trecho: str) -> str:
    """A página citada (1-based, do texto juntado) e as vizinhas, com o marcador de página."""
    partes: list[str] = []
    if 2 <= pagina <= len(paginas) + 1:
        anterior = paginas[pagina - 2]
        partes.append(f"[[pagina {pagina - 1}]]\n{anterior[-MAX_CARACTERES_VIZINHA:]}")
    if 1 <= pagina <= len(paginas):
        citada = _janela(paginas[pagina - 1], trecho, MAX_CARACTERES_PAGINA)
        partes.append(f"[[pagina {pagina}]]\n{citada}")
    if 0 <= pagina < len(paginas):
        seguinte = paginas[pagina]
        partes.append(f"[[pagina {pagina + 1}]]\n{seguinte[:MAX_CARACTERES_VIZINHA]}")
    return "\n".join(partes)


def montar_pedido(item: ItemVerificavel, paginas: list[str], config: ConfigVerificacao) -> Pedido:
    e = item.evidencia
    texto = (
        f"Campo: {item.descricao}\n"
        f"Valor extraído: {valor_extraido(item)}\n"
        f'Trecho citado (página {e.pagina}): "{e.trecho}"\n\n'
        f"{delimitar(contexto(paginas, e.pagina, e.trecho))}"
    )
    return Pedido(
        modelo=config.modelo,
        sistema=SISTEMA_VERIFICACAO,
        texto=texto,
        esquema=ESQUEMA_VERIFICACAO,
        max_tokens=config.max_tokens,
        recusar_truncada=True,
        ferramenta=NOME_FERRAMENTA_VERIFICACAO,
        descricao="Registra se o texto do edital sustenta o valor extraído",
    )


# --- A rodada de um edital ---

Desfecho = Literal["confirmada", "divergente", "falhou", "teto"]


@dataclass
class ResultadoVerificacao:
    """O que a verificação fez num edital (para o log e para os testes)."""

    desfechos: list[tuple[str, Desfecho]] = field(default_factory=list)
    estimado_usd: Decimal = Decimal(0)

    def contagem(self) -> dict[str, int]:
        return dict(Counter(desfecho for _, desfecho in self.desfechos))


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

    Nunca levanta por causa do modelo: falha, resposta inválida e teto deixam a evidência como
    estava e ficam no log. `gasto_mes` devolve o que o modelo da verificação já gastou no mês
    (em `resposta_llm`); o teto mensal geral da IA continua no `antes_de_chamar` do provedor."""
    resultado = ResultadoVerificacao()
    if not config.ativa:
        return resultado
    itens = a_conferir(exigencias, comparacao)[: config.max_itens_por_edital]
    preco = config_ia.preco(config.modelo)
    for item in itens:
        pedido = montar_pedido(item, paginas, config)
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
        if gasto + resultado.estimado_usd + estimativa > config.teto_mensal_usd:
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
        if lida.sustenta:
            item.evidencia.verificacao = "confirmada"
            resultado.desfechos.append((item.campo, "confirmada"))
        else:
            item.evidencia.verificacao = "divergente"
            resultado.desfechos.append((item.campo, "divergente"))
    if resultado.desfechos:
        logger.info(
            "verificacao_concluida",
            extra={"modelo": config.modelo, "versao": VERSAO_VERIFICACAO, **resultado.contagem()},
        )
    return resultado


# --- Saúde: divergência por campo ---


def divergencia_por_campo(exigencias: Iterable[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    """De `analise_edital.exigencias` (JSON) → {campo: (verificados, divergentes)}.

    Base da linha "verificação cruzada" de `radar ia saude` (TODO: ligar quando a saúde da IA,
    hoje na branch `integracao-migracoes`, chegar à main)."""
    contagem: dict[str, list[int]] = {}
    for dados in exigencias:
        for item in verificaveis(Exigencias.model_validate(dados)):
            marca = item.evidencia.verificacao
            if not marca:
                continue
            campo = "indice_contabil" if item.campo.startswith("indice_") else item.campo
            par = contagem.setdefault(campo, [0, 0])
            par[0] += 1
            par[1] += marca == "divergente"
    return {campo: (v, d) for campo, (v, d) in sorted(contagem.items())}
