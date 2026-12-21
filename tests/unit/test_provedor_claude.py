"""Provedor da API da Anthropic (`claude-api:`): sem rede, com cliente falso."""

from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from radar.analise.provedor import (
    ConfigIA,
    ErroProvedor,
    Pedido,
    PrecoModelo,
    ProvedorClaudeAPI,
    ProvedorRoteado,
    validar_modelo,
)

HAIKU = "claude-api:claude-haiku-5-5"
OPUS = "claude-api:claude-opus-5-5"


def _config() -> ConfigIA:
    preco = PrecoModelo("ferramenta", Decimal("0.10"), Decimal("0.50"))
    return ConfigIA(
        regiao="us-east-2",
        modelo_padrao=HAIKU,
        teto_mensal_usd=Decimal(40),
        max_editais_por_rodada=10,
        caracteres_por_trecho=30000,
        max_trechos=34,
        max_tokens=4096,
        modelos={HAIKU: preco, OPUS: replace(preco, so_avaliacao=True)},
    )


def _uso(entrada: int = 100, saida: int = 20, escrita: int = 0, leitura: int = 0) -> Any:
    return SimpleNamespace(
        input_tokens=entrada,
        output_tokens=saida,
        cache_creation_input_tokens=escrita,
        cache_read_input_tokens=leitura,
    )


def _mensagem(conteudo: list[Any], parada: str = "tool_use", uso: Any = None) -> Any:
    return SimpleNamespace(content=conteudo, stop_reason=parada, usage=uso or _uso())


def _ferramenta(dados: dict[str, Any], nome: str = "registrar_achados") -> Any:
    return SimpleNamespace(type="tool_use", name=nome, input=dados)


class _Fluxo:
    def __init__(self, mensagem: Any) -> None:
        self._mensagem = mensagem

    def __enter__(self) -> "_Fluxo":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def get_final_message(self) -> Any:
        return self._mensagem


class ClienteFalso:
    def __init__(self, *mensagens: Any) -> None:
        self._mensagens = list(mensagens)
        self.chamadas: list[dict[str, Any]] = []
        self.messages = self

    def stream(self, **kwargs: Any) -> _Fluxo:
        self.chamadas.append(kwargs)
        return _Fluxo(self._mensagens.pop(0))


def _pedido(modelo: str = HAIKU, **extra: Any) -> Pedido:
    return Pedido(
        modelo=modelo,
        sistema="Extraia.",
        texto="7.2 Capital social mínimo de R$ 150.000,00.",
        esquema={"type": "object"},
        max_tokens=512,
        **extra,
    )


def test_haiku_forca_a_ferramenta_sem_raciocinio_e_cacheia_o_sistema() -> None:
    cliente = ClienteFalso(_mensagem([_ferramenta({"achados": []})]))
    resposta = ProvedorClaudeAPI(_config(), cliente).gerar(_pedido())
    assert resposta.texto == '{"achados": []}'
    chamada = cliente.chamadas[0]
    assert chamada["model"] == "claude-haiku-5-5"
    assert chamada["tool_choice"] == {"type": "tool", "name": "registrar_achados"}
    assert chamada["thinking"] == {"type": "disabled"}
    assert chamada["max_tokens"] == 512
    assert chamada["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_opus_usa_auto_com_folga_para_o_raciocinio() -> None:
    cliente = ClienteFalso(_mensagem([_ferramenta({"achados": []})]))
    ProvedorClaudeAPI(_config(), cliente).gerar(_pedido(OPUS))
    chamada = cliente.chamadas[0]
    assert chamada["tool_choice"] == {"type": "auto"}
    assert "thinking" not in chamada
    assert chamada["max_tokens"] > 512


def test_sem_chamada_da_ferramenta_tenta_de_novo_e_soma_os_tokens() -> None:
    texto = SimpleNamespace(type="text", text="Aqui estão os achados")
    cliente = ClienteFalso(
        _mensagem([texto], "end_turn"), _mensagem([_ferramenta({"achados": []})])
    )
    resposta = ProvedorClaudeAPI(_config(), cliente).gerar(_pedido(OPUS))
    assert len(cliente.chamadas) == 2
    assert (resposta.tokens_entrada, resposta.tokens_saida) == (200, 40)


def test_duas_vezes_sem_ferramenta_e_erro_cobrado() -> None:
    texto = SimpleNamespace(type="text", text="nada")
    cliente = ClienteFalso(_mensagem([texto], "end_turn"), _mensagem([texto], "end_turn"))
    with pytest.raises(ErroProvedor) as erro:
        ProvedorClaudeAPI(_config(), cliente).gerar(_pedido(OPUS))
    assert erro.value.resposta is not None and erro.value.resposta.tokens_entrada == 200


def test_cortada_em_max_tokens_e_recusada_quando_pedido() -> None:
    cliente = ClienteFalso(_mensagem([_ferramenta({"achados": []})], "max_tokens"))
    with pytest.raises(ErroProvedor, match="max_tokens"):
        ProvedorClaudeAPI(_config(), cliente).gerar(_pedido(recusar_truncada=True))


def test_recusa_do_modelo_vira_erro() -> None:
    cliente = ClienteFalso(_mensagem([], "refusal"))
    with pytest.raises(ErroProvedor, match="recusa"):
        ProvedorClaudeAPI(_config(), cliente).gerar(_pedido())


def test_entrada_em_cache_entra_no_custo_pelo_preco_relativo() -> None:
    uso = _uso(entrada=100, escrita=4000, leitura=0)
    cliente = ClienteFalso(_mensagem([_ferramenta({"achados": []})], uso=uso))
    resposta = ProvedorClaudeAPI(_config(), cliente).gerar(_pedido())
    assert resposta.tokens_entrada == 100 + 5000
    uso = _uso(entrada=100, escrita=0, leitura=4000)
    cliente = ClienteFalso(_mensagem([_ferramenta({"achados": []})], uso=uso))
    assert ProvedorClaudeAPI(_config(), cliente).gerar(_pedido()).tokens_entrada == 100 + 400


def test_claude_api_vale_fora_da_avaliacao_e_nao_depende_de_perfil_us() -> None:
    validar_modelo(HAIKU, "us-east-2")
    validar_modelo(OPUS, "us-east-2", so_avaliacao=True)
    with pytest.raises(ValueError):
        validar_modelo(HAIKU, "us-east-1")
    with pytest.raises(ValueError):
        validar_modelo("us.anthropic.claude-sonnet-4-6", "us-east-2")


def test_roteado_manda_claude_api_para_a_anthropic_e_o_resto_para_o_bedrock() -> None:
    roteado = ProvedorRoteado(_config())
    chamados: list[str] = []
    roteado._claude = SimpleNamespace(gerar=lambda p: chamados.append("claude"))  # type: ignore[assignment]
    roteado._bedrock = SimpleNamespace(gerar=lambda p: chamados.append("bedrock"))  # type: ignore[assignment]
    roteado.gerar(_pedido())
    roteado.gerar(_pedido("amazon.nova-lite-v1:0"))
    assert chamados == ["claude", "bedrock"]


def test_chave_vem_do_ambiente_e_placeholder_do_ssm_nao_vale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from radar.analise.provedor import ChaveAnthropicAusente, chave_anthropic

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    assert chave_anthropic() == "sk-ant-x"
    for valor in ("", "preencher"):
        monkeypatch.setenv("ANTHROPIC_API_KEY", valor)
        with pytest.raises(ChaveAnthropicAusente):
            chave_anthropic()


def test_falha_transitoria_da_api_perde_o_trecho_e_spend_limit_sobe() -> None:
    import anthropic
    import httpx2

    from radar.analise.provedor import _chamar

    pedido_http = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")

    class Quebra:
        def __init__(self, erro: Exception) -> None:
            self.erro = erro
            self.messages = self

        def stream(self, **_: Any) -> Any:
            raise self.erro

    def status(classe: type[Exception], codigo: int) -> Exception:
        resposta = httpx2.Response(codigo, request=pedido_http)
        return classe("x", response=resposta, body=None)  # type: ignore[call-arg]

    for erro in (
        status(anthropic.OverloadedError, 529),
        status(anthropic.RateLimitError, 429),
        anthropic.APITimeoutError(request=pedido_http),
    ):
        with pytest.raises(ErroProvedor):
            _chamar(Quebra(erro), {})
    for erro in (
        status(anthropic.AuthenticationError, 401),
        status(anthropic.EnforcedSpendLimitReachedError, 429),
    ):
        with pytest.raises(type(erro)):
            _chamar(Quebra(erro), {})


def test_ferramenta_estrita_manda_strict_e_a_comum_nao() -> None:
    config = _config()
    estrita = replace(config.modelos[HAIKU], modo_saida="ferramenta_estrita")
    config = replace(config, modelos={**config.modelos, HAIKU: estrita})
    cliente = ClienteFalso(
        _mensagem([_ferramenta({"achados": []})]), _mensagem([_ferramenta({"achados": []})])
    )
    ProvedorClaudeAPI(config, cliente).gerar(_pedido())
    ProvedorClaudeAPI(_config(), cliente).gerar(_pedido())
    assert cliente.chamadas[0]["tools"][0]["strict"] is True
    assert "strict" not in cliente.chamadas[1]["tools"][0]
