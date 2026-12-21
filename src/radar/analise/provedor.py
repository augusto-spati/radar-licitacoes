"""Provedor de modelo trocável. Produção: Bedrock Converse em us-east-2, só foundation models."""

import json
import logging
import time
import tomllib
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Protocol

from radar.analise.exigencias import CAMPOS

REGIAO = "us-east-2"
PREFIXOS_PROIBIDOS = ("us.", "global.", "eu.", "apac.")
# Perfil de inferência geográfico dos EUA: só para modelos marcados `so_avaliacao` (evals e
# gabarito de referência, rodados à mão na máquina do Augusto). Produção nunca: o modelo padrão
# e o da verificação não podem ser `so_avaliacao`, e a role do analisador só invoca
# `foundation-model/` de us-east-2.
PREFIXO_AVALIACAO = "us."
# Claude pela API direta da Anthropic (os Claude 5.x não existem no Bedrock deste projeto). Id no
# config: "claude-api:<id da Anthropic>". Produção desde 01/12/2026 (Haiku 5.5).
PREFIXO_CLAUDE_API = "claude-api:"
NOME_FERRAMENTA = "registrar_achados"
TIMEOUT_LEITURA_S = 300
TENTATIVAS = 5
# Nova Lite às vezes entra em laço (o mesmo achado repetido até `max_tokens`) e o Bedrock devolve
# ModelErrorException ("invalid sequence as part of ToolUse"). Em temperatura 0 o laço volta
# (topK=1, max_tokens 10000 e trecho de 30 mil caracteres também falharam: 22 de 47 chamadas
# gulosas falharam nos 8 trechos que falharam em produção); com temperatura 0,5 passaram 17 de 18
# (o trecho mais teimoso, 11 de 12). Replay de 2026-11-29. Até 2 tentativas a mais, só nesse erro.
TEMPERATURA_NOVA_TENTATIVA = 0.5
NOVAS_TENTATIVAS_ERRO_DO_MODELO = 2
ERRO_DO_MODELO = "ModelErrorException"

logger = logging.getLogger(__name__)

# "ferramenta_estrita": ferramenta com `strict: true` (só API da Anthropic). A resposta segue o
# esquema à risca: sem ela o Haiku 5.5 inventava `campo` fora do enum ("medicao",
# "alteracao_contratual") e o trecho inteiro virava inválido (22 de 75 editais incompletos em
# 03/12/2026). Modo novo também muda a chave do cache: respostas antigas não são reaproveitadas.
ModoSaida = Literal["json_schema", "ferramenta", "ferramenta_estrita"]


@dataclass(frozen=True)
class Pedido:
    modelo: str
    sistema: str
    texto: str
    esquema: dict[str, Any]
    max_tokens: int
    # Saída cortada em `max_tokens` vira `ErroProvedor` (paga, nunca cache). A planilha (7b.2)
    # pede: uma lista de linhas cortada no meio parece válida. Fora da chave do cache.
    recusar_truncada: bool = False
    # Nome e descrição da ferramenta (modo ferramenta) ou do esquema (json_schema). Fora da
    # chave do cache: o esquema e o prompt já distinguem os pedidos.
    ferramenta: str = NOME_FERRAMENTA
    descricao: str = "Registra os achados do trecho do edital"


@dataclass(frozen=True)
class Resposta:
    texto: str
    tokens_entrada: int
    tokens_saida: int
    latencia_ms: int


class Provedor(Protocol):
    def gerar(self, pedido: Pedido) -> Resposta: ...


@dataclass(frozen=True)
class PrecoModelo:
    modo_saida: ModoSaida
    entrada_usd_mtok: Decimal
    saida_usd_mtok: Decimal
    # Só evals e gabarito de referência (`radar avaliar`); aceita o perfil `us.`.
    so_avaliacao: bool = False


@dataclass(frozen=True)
class ConfigIA:
    regiao: str
    modelo_padrao: str
    teto_mensal_usd: Decimal
    max_editais_por_rodada: int
    caracteres_por_trecho: int
    max_trechos: int
    max_tokens: int
    modelos: dict[str, PrecoModelo]
    # Extração dividida (`[extracao_dividida]`): nome do grupo → campos do achado. Vazio: só a
    # chamada única. Os grupos cobrem cada campo uma vez (conferido ao carregar).
    grupos_divididos: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def preco(self, modelo: str) -> PrecoModelo:
        if modelo not in self.modelos:
            raise ValueError(f"modelo {modelo!r} não está em config/ia.toml")
        return self.modelos[modelo]


class ErroProvedor(Exception):
    """Resposta inutilizável. `resposta` traz os tokens quando a chamada já foi cobrada."""

    def __init__(self, mensagem: str, resposta: "Resposta | None" = None) -> None:
        super().__init__(mensagem)
        self.resposta = resposta


def validar_modelo(modelo: str, regiao: str, so_avaliacao: bool = False) -> None:
    """Recusa perfis de inferência cross-region e qualquer região que não seja us-east-2.

    `so_avaliacao`: o modelo só roda nos evals; aí o perfil geográfico `us.` é aceito (os
    Claude e o Nova Pro/Nova 2 Lite só existem assim em us-east-2).

    `claude-api:`: a API da Anthropic, fora do Bedrock (a região não se aplica). Em produção
    só quando o modelo não é `so_avaliacao` em config/ia.toml."""
    if regiao != REGIAO:
        raise ValueError(f"região {regiao!r} recusada: só {REGIAO}")
    if modelo.startswith(PREFIXO_CLAUDE_API):
        return
    if so_avaliacao and modelo.startswith(PREFIXO_AVALIACAO):
        return
    if modelo.startswith(PREFIXOS_PROIBIDOS):
        raise ValueError(f"modelo {modelo!r} recusado: perfil de inferência cross-region")
    if modelo.startswith("arn:") and f":{REGIAO}::foundation-model/" not in modelo:
        raise ValueError(f"modelo {modelo!r} recusado: só foundation-model de {REGIAO}")


def _decimal(valor: object) -> Decimal:
    return Decimal(str(valor))


def carregar_config_ia(caminho: Path) -> ConfigIA:
    with caminho.open("rb") as arquivo:
        dados = tomllib.load(arquivo)
    regiao = str(dados["regiao"])
    modelos: dict[str, PrecoModelo] = {}
    for modelo, valores in dados.get("modelos", {}).items():
        so_avaliacao = valores.get("so_avaliacao", False)
        if not isinstance(so_avaliacao, bool):
            raise ValueError(f"so_avaliacao de {modelo} precisa ser true ou false")
        validar_modelo(modelo, regiao, so_avaliacao)
        modo = valores["modo_saida"]
        if modo not in ("json_schema", "ferramenta", "ferramenta_estrita"):
            raise ValueError(f"modo_saida inválido para {modelo}: {modo!r}")
        if modo == "ferramenta_estrita" and not modelo.startswith(PREFIXO_CLAUDE_API):
            raise ValueError(f"ferramenta_estrita só vale na API da Anthropic: {modelo}")
        modelos[modelo] = PrecoModelo(
            modo_saida=modo,
            entrada_usd_mtok=_decimal(valores["entrada_usd_mtok"]),
            saida_usd_mtok=_decimal(valores["saida_usd_mtok"]),
            so_avaliacao=so_avaliacao,
        )
    config = ConfigIA(
        regiao=regiao,
        modelo_padrao=str(dados["modelo_padrao"]),
        teto_mensal_usd=_decimal(dados["teto_mensal_usd"]),
        max_editais_por_rodada=int(dados["max_editais_por_rodada"]),
        caracteres_por_trecho=int(dados["caracteres_por_trecho"]),
        max_trechos=int(dados["max_trechos"]),
        max_tokens=int(dados["max_tokens"]),
        modelos=modelos,
        grupos_divididos=_grupos_divididos(dados.get("extracao_dividida", {})),
    )
    if config.preco(config.modelo_padrao).so_avaliacao:
        raise ValueError(f"modelo_padrao {config.modelo_padrao!r} é só de avaliação")
    validar_modelo(config.modelo_padrao, regiao)
    return config


def _grupos_divididos(secao: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    """`[extracao_dividida] grupos`: cada campo do achado em exatamente um grupo."""
    brutos: dict[str, list[str]] = secao.get("grupos", {})
    grupos = {str(nome): tuple(str(c) for c in campos) for nome, campos in brutos.items()}
    if not grupos:
        return {}
    vistos = [c for campos in grupos.values() for c in campos]
    repetidos = sorted({c for c in vistos if vistos.count(c) > 1})
    fora = sorted(set(vistos) - set(CAMPOS))
    faltando = sorted(set(CAMPOS) - set(vistos))
    if repetidos or fora or faltando:
        raise ValueError(
            f"[extracao_dividida] grupos: repetidos {repetidos}, desconhecidos {fora}, "
            f"faltando {faltando}"
        )
    return grupos


def _criar_cliente(regiao: str) -> Any:
    import boto3  # type: ignore[import-untyped]
    from botocore.config import Config  # type: ignore[import-untyped]

    return boto3.client(
        "bedrock-runtime",
        region_name=regiao,
        config=Config(
            read_timeout=TIMEOUT_LEITURA_S,
            retries={"mode": "adaptive", "max_attempts": TENTATIVAS},
        ),
    )


class ProvedorBedrock:
    """Converse com saída estruturada: esquema JSON ou ferramenta única forçada (por modelo)."""

    def __init__(self, config: ConfigIA, cliente: Any | None = None) -> None:
        self._config = config
        self._cliente = cliente

    def gerar(self, pedido: Pedido) -> Resposta:
        preco = self._config.preco(pedido.modelo)
        validar_modelo(pedido.modelo, self._config.regiao, preco.so_avaliacao)
        modo = preco.modo_saida
        if self._cliente is None:
            self._cliente = _criar_cliente(self._config.regiao)
        argumentos: dict[str, Any] = {
            "modelId": pedido.modelo,
            "system": [{"text": pedido.sistema}],
            "messages": [{"role": "user", "content": [{"text": pedido.texto}]}],
            "inferenceConfig": {"temperature": 0, "maxTokens": pedido.max_tokens},
        }
        if modo == "json_schema":
            argumentos["outputConfig"] = {
                "textFormat": {
                    "type": "json_schema",
                    "structure": {
                        "jsonSchema": {
                            "schema": json.dumps(pedido.esquema),
                            **_nome_do_esquema(pedido),
                        }
                    },
                }
            }
        else:
            argumentos["toolConfig"] = {
                "tools": [
                    {
                        "toolSpec": {
                            "name": pedido.ferramenta,
                            "description": pedido.descricao,
                            "inputSchema": {"json": pedido.esquema},
                        }
                    }
                ],
                "toolChoice": {"tool": {"name": pedido.ferramenta}},
            }
        inicio = time.monotonic()
        bruto = self._converse(self._cliente, argumentos, pedido.modelo)
        latencia_ms = int((time.monotonic() - inicio) * 1000)
        usada = Resposta(
            texto="",
            tokens_entrada=int(bruto.get("usage", {}).get("inputTokens", 0)),
            tokens_saida=int(bruto.get("usage", {}).get("outputTokens", 0)),
            latencia_ms=latencia_ms,
        )
        if pedido.recusar_truncada and bruto.get("stopReason") == "max_tokens":
            raise ErroProvedor("resposta cortada em max_tokens", resposta=usada)
        try:
            texto = _texto_da_resposta(bruto, modo)
        except ErroProvedor as erro:
            raise ErroProvedor(str(erro), resposta=usada) from erro
        return replace(usada, texto=texto)

    @staticmethod
    def _converse(cliente: Any, argumentos: dict[str, Any], modelo: str) -> dict[str, Any]:
        """Converse; no ModelErrorException, de novo com temperatura (o resto do pedido igual)."""
        novas = 0
        while True:
            try:
                bruto: dict[str, Any] = cliente.converse(**argumentos)
                return bruto
            except Exception as erro:
                if (
                    _codigo_do_erro(erro) != ERRO_DO_MODELO
                    or novas >= NOVAS_TENTATIVAS_ERRO_DO_MODELO
                ):
                    raise
            novas += 1
            logger.warning(
                "nova_tentativa_erro_do_modelo", extra={"modelo": modelo, "tentativa": novas}
            )
            config = {**argumentos["inferenceConfig"], "temperature": TEMPERATURA_NOVA_TENTATIVA}
            argumentos = {**argumentos, "inferenceConfig": config}


def _nome_do_esquema(pedido: Pedido) -> dict[str, str]:
    """Nome e descrição do esquema no modo json_schema (os da extração ficam como sempre)."""
    if pedido.ferramenta == NOME_FERRAMENTA:
        return {"name": "extracao", "description": "Achados do trecho do edital"}
    return {"name": pedido.ferramenta, "description": pedido.descricao}


def _codigo_do_erro(erro: Exception) -> str | None:
    """Código de um ClientError do botocore (`erro.response["Error"]["Code"]`), sem importá-lo."""
    resposta = getattr(erro, "response", None)
    if not isinstance(resposta, dict):
        return None
    codigo = resposta.get("Error", {}).get("Code")
    return codigo if isinstance(codigo, str) else None


def _texto_da_resposta(bruto: dict[str, Any], modo: ModoSaida) -> str:
    """Lê só o texto ou o `toolUse.input`; blocos de raciocínio (gpt-oss, qwen) ficam de fora."""
    blocos = bruto.get("output", {}).get("message", {}).get("content", [])
    if modo == "ferramenta":
        for bloco in blocos:
            if "toolUse" in bloco:
                return json.dumps(bloco["toolUse"].get("input", {}), ensure_ascii=False)
    textos = [bloco["text"] for bloco in blocos if "text" in bloco]
    if textos:
        return "".join(textos)
    raise ErroProvedor(f"resposta sem texto nem ferramenta (stopReason={bruto.get('stopReason')})")


# Modelos que recusam `tool_choice` forçado (400): ferramenta em `auto` e instrução no prompt.
SEM_FERRAMENTA_FORCADA = (
    "claude-opus-5-5",
    "claude-sonnet-5-5",
    "claude-fable-5-1",
    "claude-fable-5-2",
)
INSTRUCAO_FERRAMENTA = (
    "\n\nResponda exclusivamente chamando a ferramenta {nome} uma única vez, com todos os achados."
)
# O raciocínio (sempre ligado nos 5.5 grandes) sai do mesmo `max_tokens`: folga para não cortar.
FOLGA_RACIOCINIO = 24000


TENTATIVAS_CLAUDE = 3
ARQUIVO_CHAVE_ANTHROPIC = Path.home() / ".config" / "radar" / "anthropic-api-key"
# Placeholder do parâmetro write-only do SSM antes de a chave real ser posta (infra/prod/ssm.tf).
CHAVE_NAO_PREENCHIDA = "preencher"


class ChaveAnthropicAusente(RuntimeError):
    """Sem chave da Anthropic: a rodada para antes de baixar documentos (não é falha de edital)."""


def chave_anthropic() -> str:
    """ANTHROPIC_API_KEY (produção: segredo do SSM na task) ou o arquivo da máquina do Augusto."""
    import os

    chave = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not chave and ARQUIVO_CHAVE_ANTHROPIC.is_file():
        chave = ARQUIVO_CHAVE_ANTHROPIC.read_text(encoding="utf-8").strip()
    if not chave or chave == CHAVE_NAO_PREENCHIDA:
        raise ChaveAnthropicAusente(
            "chave da Anthropic ausente: ANTHROPIC_API_KEY (SSM /radar/prod/anthropic_api_key) "
            f"ou {ARQUIVO_CHAVE_ANTHROPIC}"
        )
    return chave


def _chamar(cliente: Any, argumentos: dict[str, Any]) -> Any:
    """Uma chamada em stream. Falha transitória depois das novas tentativas do SDK (429, 529,
    5xx, rede, timeout) vira `ErroProvedor`: perde o trecho, não o edital. Chave inválida (401/403)
    e pedido inválido (400) sobem como estão: é erro de configuração, não do trecho."""
    import anthropic

    try:
        with cliente.messages.stream(**argumentos) as fluxo:
            return fluxo.get_final_message()
    except (
        anthropic.RateLimitError,
        anthropic.InternalServerError,
        anthropic.APIConnectionError,
    ) as erro:
        # Limite de gasto da conta também é 429, mas não passa sozinho: sobe e falha alto.
        if "SpendLimit" in type(erro).__name__:
            raise
        raise ErroProvedor(f"API da Anthropic indisponível: {type(erro).__name__}") from erro


class ProvedorClaudeAPI:
    """Messages API da Anthropic. Chave em ANTHROPIC_API_KEY (produção: segredo do SSM na
    task) ou no arquivo ~/.config/radar/anthropic-api-key (máquina do Augusto, fora do
    repositório). O prompt de sistema e a ferramenta vão em cache (`cache_control`): repetem
    em todo trecho de todo edital."""

    def __init__(self, config: ConfigIA, cliente: Any | None = None) -> None:
        self._config = config
        self._cliente = cliente

    @staticmethod
    def _criar_cliente() -> Any:
        import anthropic

        # Pior caso por chamada ~ TIMEOUT_LEITURA_S x (TENTATIVAS_CLAUDE + 1) = 20 min, dentro do
        # orçamento da rodada; o stream só estoura o timeout se a conexão ficar parada.
        return anthropic.Anthropic(
            api_key=chave_anthropic(), timeout=TIMEOUT_LEITURA_S, max_retries=TENTATIVAS_CLAUDE
        )

    def gerar(self, pedido: Pedido) -> Resposta:
        preco = self._config.preco(pedido.modelo)
        validar_modelo(pedido.modelo, self._config.regiao, preco.so_avaliacao)
        if self._cliente is None:
            self._cliente = self._criar_cliente()
        modelo = pedido.modelo.removeprefix(PREFIXO_CLAUDE_API)
        forcada = modelo not in SEM_FERRAMENTA_FORCADA
        argumentos: dict[str, Any] = {
            "model": modelo,
            "max_tokens": pedido.max_tokens if forcada else pedido.max_tokens + FOLGA_RACIOCINIO,
            "system": [
                {
                    "type": "text",
                    "text": pedido.sistema + INSTRUCAO_FERRAMENTA.format(nome=pedido.ferramenta),
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            "messages": [{"role": "user", "content": pedido.texto}],
            "tools": [
                {
                    "name": pedido.ferramenta,
                    "description": pedido.descricao,
                    "input_schema": pedido.esquema,
                    **({"strict": True} if preco.modo_saida == "ferramenta_estrita" else {}),
                }
            ],
            "tool_choice": (
                {"type": "tool", "name": pedido.ferramenta} if forcada else {"type": "auto"}
            ),
        }
        if forcada:
            # Ferramenta forçada não convive com raciocínio (Haiku 5.5: desligar vale até `high`).
            argumentos["thinking"] = {"type": "disabled"}
        inicio = time.monotonic()
        entrada = saida = 0
        parada = None
        usada = Resposta("", 0, 0, 0)
        for _ in range(2):  # em `auto` o modelo pode não chamar a ferramenta: mais uma vez
            mensagem = _chamar(self._cliente, argumentos)
            entrada += _entrada_equivalente(mensagem.usage)
            saida += int(mensagem.usage.output_tokens)
            parada = mensagem.stop_reason
            usada = Resposta("", entrada, saida, int((time.monotonic() - inicio) * 1000))
            if parada == "max_tokens" and pedido.recusar_truncada:
                raise ErroProvedor("resposta cortada em max_tokens", resposta=usada)
            for bloco in mensagem.content:
                if bloco.type == "tool_use" and bloco.name == pedido.ferramenta:
                    return replace(usada, texto=json.dumps(bloco.input, ensure_ascii=False))
            if parada == "refusal":
                raise ErroProvedor("recusa do modelo", resposta=usada)
        raise ErroProvedor(f"sem chamada da ferramenta (stop_reason={parada})", resposta=usada)


def _entrada_equivalente(uso: Any) -> int:
    """Tokens de entrada no preço cheio: escrita no cache custa 1,25x e leitura 0,1x (tabela
    da Anthropic). Assim o custo de `custo()` (preço x tokens) continua certo."""
    escrita = int(getattr(uso, "cache_creation_input_tokens", 0) or 0)
    leitura = int(getattr(uso, "cache_read_input_tokens", 0) or 0)
    return int(uso.input_tokens) + round(escrita * 1.25) + round(leitura * 0.1)


class ProvedorRoteado:
    """Bedrock por padrão; modelo `claude-api:` vai para a API da Anthropic."""

    def __init__(self, config: ConfigIA) -> None:
        self._bedrock = ProvedorBedrock(config)
        self._claude = ProvedorClaudeAPI(config)

    def gerar(self, pedido: Pedido) -> Resposta:
        if pedido.modelo.startswith(PREFIXO_CLAUDE_API):
            return self._claude.gerar(pedido)
        return self._bedrock.gerar(pedido)
