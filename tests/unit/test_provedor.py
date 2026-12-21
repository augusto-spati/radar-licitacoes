import json
import re
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from radar.analise.exigencias import RespostaExtracao, esquema_resposta
from radar.analise.provedor import (
    NOVAS_TENTATIVAS_ERRO_DO_MODELO,
    TEMPERATURA_NOVA_TENTATIVA,
    ConfigIA,
    ErroProvedor,
    Pedido,
    PrecoModelo,
    ProvedorBedrock,
    carregar_config_ia,
    validar_modelo,
)

RAIZ = Path(__file__).resolve().parents[2]
DADOS = RAIZ / "tests" / "dados" / "ia"


class BedrockFalso:
    def __init__(self, resposta: dict[str, Any] | None = None) -> None:
        self.resposta = resposta
        self.chamadas: list[dict[str, Any]] = []

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        self.chamadas.append(kwargs)
        assert self.resposta is not None
        return self.resposta


def _fixture(nome: str) -> dict[str, Any]:
    dados: dict[str, Any] = json.loads((DADOS / nome).read_text(encoding="utf-8"))
    return dados


def _config(modo: str = "ferramenta", modelo: str = "amazon.nova-lite-v1:0") -> ConfigIA:
    return ConfigIA(
        regiao="us-east-2",
        modelo_padrao=modelo,
        teto_mensal_usd=Decimal("2"),
        max_editais_por_rodada=10,
        caracteres_por_trecho=60000,
        max_trechos=15,
        max_tokens=4096,
        modelos={
            modelo: PrecoModelo(
                modo_saida=modo,  # type: ignore[arg-type]
                entrada_usd_mtok=Decimal("0.06"),
                saida_usd_mtok=Decimal("0.24"),
            )
        },
    )


def _pedido(modelo: str = "amazon.nova-lite-v1:0") -> Pedido:
    return Pedido(
        modelo=modelo,
        sistema="extraia",
        texto="[[pagina 1]]\ncapital",
        esquema=esquema_resposta(),
        max_tokens=4096,
    )


@pytest.mark.parametrize("modelo", ["us.amazon.nova-lite-v1:0", "global.x", "eu.y", "apac.z"])
def test_prefixo_cross_region_recusado(modelo: str) -> None:
    falso = BedrockFalso()
    provedor = ProvedorBedrock(_config(modelo=modelo), cliente=falso)
    with pytest.raises(ValueError):
        provedor.gerar(_pedido(modelo))
    assert falso.chamadas == []


def test_validar_modelo_regiao_errada() -> None:
    with pytest.raises(ValueError):
        validar_modelo("amazon.nova-lite-v1:0", "us-east-1")
    with pytest.raises(ValueError):
        validar_modelo(
            "arn:aws:bedrock:us-west-2::foundation-model/amazon.nova-lite-v1:0", "us-east-2"
        )
    validar_modelo("amazon.nova-lite-v1:0", "us-east-2")


def test_converse_json_schema_le_fixture() -> None:
    falso = BedrockFalso(_fixture("converse_json_schema.json"))
    resposta = ProvedorBedrock(_config("json_schema"), cliente=falso).gerar(_pedido())
    achados = RespostaExtracao.model_validate_json(resposta.texto).achados
    assert achados[0].campo == "capital_social_minimo"
    assert (resposta.tokens_entrada, resposta.tokens_saida) == (130, 159)
    formato = falso.chamadas[0]["outputConfig"]["textFormat"]
    assert formato["type"] == "json_schema"
    assert json.loads(formato["structure"]["jsonSchema"]["schema"]) == esquema_resposta()
    assert "toolConfig" not in falso.chamadas[0]


def test_converse_ferramenta_le_fixture() -> None:
    falso = BedrockFalso(_fixture("converse_ferramenta.json"))
    resposta = ProvedorBedrock(_config("ferramenta"), cliente=falso).gerar(_pedido())
    achados = RespostaExtracao.model_validate_json(resposta.texto).achados
    assert [a.campo for a in achados] == ["capital_social_minimo", "visita_tecnica"]
    chamada = falso.chamadas[0]
    ferramenta = chamada["toolConfig"]["tools"][0]["toolSpec"]
    assert ferramenta["inputSchema"]["json"] == esquema_resposta()
    assert chamada["toolConfig"]["toolChoice"] == {"tool": {"name": ferramenta["name"]}}
    assert "outputConfig" not in chamada
    assert ferramenta["name"] == "registrar_achados"
    assert ferramenta["description"] == "Registra os achados do trecho do edital"


def test_ferramenta_com_outro_nome_vai_no_tool_choice() -> None:
    """A verificação cruzada usa ferramenta própria; o nome vai igual no toolChoice."""
    falso = BedrockFalso(
        {
            "output": {"message": {"content": [{"toolUse": {"input": {"sustenta": True}}}]}},
            "usage": {"inputTokens": 10, "outputTokens": 2},
        }
    )
    pedido = replace(_pedido(), ferramenta="registrar_verificacao", descricao="Confere")
    resposta = ProvedorBedrock(_config("ferramenta"), cliente=falso).gerar(pedido)
    assert json.loads(resposta.texto) == {"sustenta": True}
    config = falso.chamadas[0]["toolConfig"]
    assert config["tools"][0]["toolSpec"]["name"] == "registrar_verificacao"
    assert config["tools"][0]["toolSpec"]["description"] == "Confere"
    assert config["toolChoice"] == {"tool": {"name": "registrar_verificacao"}}


def test_json_schema_da_extracao_mantem_nome_e_descricao() -> None:
    falso = BedrockFalso(_fixture("converse_json_schema.json"))
    ProvedorBedrock(_config("json_schema"), cliente=falso).gerar(_pedido())
    esquema = falso.chamadas[0]["outputConfig"]["textFormat"]["structure"]["jsonSchema"]
    assert (esquema["name"], esquema["description"]) == ("extracao", "Achados do trecho do edital")


def test_bloco_de_raciocinio_ignorado() -> None:
    falso = BedrockFalso(_fixture("converse_ferramenta_raciocinio.json"))
    resposta = ProvedorBedrock(_config("ferramenta"), cliente=falso).gerar(_pedido())
    assert "reasoning" not in resposta.texto
    assert RespostaExtracao.model_validate_json(resposta.texto).achados


def test_raciocinio_ignorado_no_modo_texto() -> None:
    falso = BedrockFalso(
        {
            "output": {
                "message": {
                    "content": [
                        {"reasoningContent": {"reasoningText": {"text": "pensando..."}}},
                        {"text": '{"achados": []}'},
                    ]
                }
            },
            "usage": {"inputTokens": 1, "outputTokens": 2},
        }
    )
    resposta = ProvedorBedrock(_config("json_schema"), cliente=falso).gerar(_pedido())
    assert resposta.texto == '{"achados": []}'


def test_resposta_sem_texto_nem_ferramenta() -> None:
    falso = BedrockFalso(
        {"output": {"message": {"content": []}}, "usage": {"inputTokens": 1, "outputTokens": 0}}
    )
    with pytest.raises(ErroProvedor) as erro:
        ProvedorBedrock(_config("json_schema"), cliente=falso).gerar(_pedido())
    # a chamada foi paga: os tokens vão junto para o gasto ser contado
    assert erro.value.resposta is not None
    assert erro.value.resposta.tokens_entrada == 1


def test_pedido_usa_temperatura_zero_e_max_tokens() -> None:
    falso = BedrockFalso(_fixture("converse_ferramenta.json"))
    ProvedorBedrock(_config(), cliente=falso).gerar(_pedido())
    chamada = falso.chamadas[0]
    assert chamada["modelId"] == "amazon.nova-lite-v1:0"
    assert chamada["inferenceConfig"] == {"temperature": 0, "maxTokens": 4096}
    assert chamada["system"] == [{"text": "extraia"}]
    assert chamada["messages"][0]["content"][0]["text"] == "[[pagina 1]]\ncapital"


def test_modelo_fora_da_config() -> None:
    falso = BedrockFalso()
    with pytest.raises(ValueError):
        ProvedorBedrock(_config(), cliente=falso).gerar(_pedido("qwen.qwen3-32b-v1:0"))
    assert falso.chamadas == []


def test_carregar_config_ia_do_repositorio() -> None:
    config = carregar_config_ia(RAIZ / "config" / "ia.toml")
    assert config.regiao == "us-east-2"
    assert config.modelo_padrao in config.modelos
    assert config.teto_mensal_usd == Decimal("40.0")
    # 30 mil caracteres por trecho (OE-306/26: no de 60 mil o Nova Lite pulava a habilitação);
    # 34 trechos cobrem ao menos as páginas de 15 de 60 mil (a sobreposição come ~10%).
    assert (config.caracteres_por_trecho, config.max_trechos) == (30000, 34)
    assert config.modelos["amazon.nova-lite-v1:0"].modo_saida == "ferramenta"
    assert config.modelos["amazon.nova-lite-v1:0"].entrada_usd_mtok == Decimal("0.06")
    # Produção em ferramenta estrita: o enum de `campo` vale à risca (22 de 75 editais caíam em
    # "incompleta" por `campo` inventado, 03/12/2026).
    assert config.modelos[config.modelo_padrao].modo_saida == "ferramenta_estrita"


def test_ferramenta_estrita_so_na_api_da_anthropic(tmp_path: Path) -> None:
    texto = (RAIZ / "config" / "ia.toml").read_text(encoding="utf-8")
    alvo = '[modelos."amazon.nova-lite-v1:0"]\nmodo_saida = "ferramenta"'
    assert alvo in texto
    arquivo = tmp_path / "ia.toml"
    arquivo.write_text(
        texto.replace(alvo, alvo.replace('"ferramenta"', '"ferramenta_estrita"')), "utf-8"
    )
    with pytest.raises(ValueError, match="ferramenta_estrita"):
        carregar_config_ia(arquivo)


def test_carregar_config_ia_recusa_perfil(tmp_path: Path) -> None:
    texto = (RAIZ / "config" / "ia.toml").read_text(encoding="utf-8")
    arquivo = tmp_path / "ia.toml"
    arquivo.write_text(
        texto.replace('[modelos."amazon.nova-lite-v1:0"]', '[modelos."us.amazon.nova-micro-v1:0"]'),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        carregar_config_ia(arquivo)
    arquivo.write_text(texto.replace('regiao = "us-east-2"', 'regiao = "us-east-1"'), "utf-8")
    with pytest.raises(ValueError):
        carregar_config_ia(arquivo)


def test_saida_cortada_em_max_tokens_recusada_quando_pedido() -> None:
    """7b.2: lista de linhas cortada no meio parece válida; não pode virar cache."""
    cortada = {**_fixture("converse_ferramenta.json"), "stopReason": "max_tokens"}
    provedor = ProvedorBedrock(_config("ferramenta"), cliente=BedrockFalso(cortada))
    with pytest.raises(ErroProvedor, match="max_tokens") as erro:
        provedor.gerar(replace(_pedido(), recusar_truncada=True))
    assert erro.value.resposta is not None  # paga: entra no gasto
    # Sem o pedido (etapa 6), o comportamento não muda.
    assert provedor.gerar(_pedido()).texto


class ModelErrorFalso(Exception):
    """Como o `ModelErrorException` do botocore: um ClientError com `response["Error"]`."""

    def __init__(self, codigo: str = "ModelErrorException") -> None:
        super().__init__(f"An error occurred ({codigo}): Model produced invalid sequence")
        self.response = {"Error": {"Code": codigo, "Message": "invalid sequence"}}


class BedrockComFalhas(BedrockFalso):
    """Levanta os erros da fila, na ordem, e depois devolve a resposta."""

    def __init__(self, erros: list[Exception], resposta: dict[str, Any]) -> None:
        super().__init__(resposta)
        self.erros = list(erros)

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        self.chamadas.append(kwargs)
        if self.erros:
            raise self.erros.pop(0)
        assert self.resposta is not None
        return self.resposta


def test_model_error_tenta_de_novo_com_temperatura() -> None:
    """Nova Lite em laço (o mesmo achado repetido até `max_tokens`) devolve ModelErrorException;
    em decodificação gulosa o laço se repete, com temperatura ele sai (replay de 2026-11-29)."""
    falso = BedrockComFalhas([ModelErrorFalso()], _fixture("converse_ferramenta.json"))
    resposta = ProvedorBedrock(_config(), cliente=falso).gerar(_pedido())
    assert RespostaExtracao.model_validate_json(resposta.texto).achados
    assert len(falso.chamadas) == 2
    assert falso.chamadas[0]["inferenceConfig"] == {"temperature": 0, "maxTokens": 4096}
    assert falso.chamadas[1]["inferenceConfig"] == {
        "temperature": TEMPERATURA_NOVA_TENTATIVA,
        "maxTokens": 4096,
    }
    assert 0 < TEMPERATURA_NOVA_TENTATIVA <= 1
    # O resto do pedido não muda na segunda tentativa.
    sem_config = [{k: v for k, v in c.items() if k != "inferenceConfig"} for c in falso.chamadas]
    assert sem_config[0] == sem_config[1]


def test_model_error_segunda_nova_tentativa_passa() -> None:
    erros: list[Exception] = [ModelErrorFalso(), ModelErrorFalso()]
    falso = BedrockComFalhas(erros, _fixture("converse_ferramenta.json"))
    assert ProvedorBedrock(_config(), cliente=falso).gerar(_pedido()).texto
    temperaturas = [c["inferenceConfig"]["temperature"] for c in falso.chamadas]
    assert temperaturas == [0, TEMPERATURA_NOVA_TENTATIVA, TEMPERATURA_NOVA_TENTATIVA]


def test_model_error_esgota_as_tentativas_e_propaga() -> None:
    """Tentativas contadas: o edital falha como antes e volta na próxima rodada."""
    erros: list[Exception] = [ModelErrorFalso() for _ in range(NOVAS_TENTATIVAS_ERRO_DO_MODELO + 1)]
    falso = BedrockComFalhas(erros, _fixture("converse_ferramenta.json"))
    with pytest.raises(ModelErrorFalso):
        ProvedorBedrock(_config(), cliente=falso).gerar(_pedido())
    assert len(falso.chamadas) == NOVAS_TENTATIVAS_ERRO_DO_MODELO + 1


def test_outro_erro_do_bedrock_nao_tenta_de_novo() -> None:
    falso = BedrockComFalhas(
        [ModelErrorFalso("ValidationException")], _fixture("converse_ferramenta.json")
    )
    with pytest.raises(ModelErrorFalso):
        ProvedorBedrock(_config(), cliente=falso).gerar(_pedido())
    assert len(falso.chamadas) == 1


def _config_avaliacao(modelo: str, so_avaliacao: bool) -> ConfigIA:
    base = _config(modelo=modelo)
    preco = replace(base.modelos[modelo], so_avaliacao=so_avaliacao)
    return replace(base, modelos={modelo: preco})


def test_perfil_us_aceito_so_em_modelo_de_avaliacao() -> None:
    modelo = "us.anthropic.claude-sonnet-4-6"
    falso = BedrockFalso(_fixture("converse_ferramenta.json"))
    ProvedorBedrock(_config_avaliacao(modelo, True), cliente=falso).gerar(_pedido(modelo))
    assert falso.chamadas[0]["modelId"] == modelo
    falso = BedrockFalso()
    with pytest.raises(ValueError):
        ProvedorBedrock(_config_avaliacao(modelo, False), cliente=falso).gerar(_pedido(modelo))
    assert falso.chamadas == []
    with pytest.raises(ValueError):  # global. continua fora, mesmo na avaliação
        validar_modelo("global.anthropic.claude-sonnet-4-6", "us-east-2", so_avaliacao=True)


def test_config_do_repositorio_tem_os_modelos_da_comparacao() -> None:
    config = carregar_config_ia(RAIZ / "config" / "ia.toml")
    for modelo in (
        "us.anthropic.claude-sonnet-4-6",
        "us.anthropic.claude-haiku-4-5-20251001-v1:0",
        "us.amazon.nova-pro-v1:0",
        "us.amazon.nova-2-lite-v1:0",
        "us.amazon.nova-lite-v1:0",
    ):
        assert config.modelos[modelo].so_avaliacao
    assert not config.modelos["qwen.qwen3-235b-a22b-2507-v1:0"].so_avaliacao
    assert not config.preco(config.modelo_padrao).so_avaliacao
    assert set(config.grupos_divididos) == {"habilitacao", "economico", "execucao"}


@pytest.mark.parametrize("modelo", ["us.anthropic.claude-sonnet-4-6", "claude-api:claude-opus-5-5"])
def test_modelo_padrao_so_de_avaliacao_recusado(tmp_path: Path, modelo: str) -> None:
    texto = (RAIZ / "config" / "ia.toml").read_text(encoding="utf-8")
    trocado, trocas = re.subn(
        r'^modelo_padrao = ".*"$', f'modelo_padrao = "{modelo}"', texto, flags=re.MULTILINE
    )
    assert trocas == 1
    arquivo = tmp_path / "ia.toml"
    arquivo.write_text(trocado, encoding="utf-8")
    with pytest.raises(ValueError, match="só de avaliação"):
        carregar_config_ia(arquivo)


def test_grupos_divididos_precisam_cobrir_cada_campo_uma_vez(tmp_path: Path) -> None:
    texto = (RAIZ / "config" / "ia.toml").read_text(encoding="utf-8")
    arquivo = tmp_path / "ia.toml"
    sem_bdi = texto.replace('    "bdi_referencia",' + chr(10), "", 1)
    arquivo.write_text(sem_bdi, encoding="utf-8")
    with pytest.raises(ValueError, match="faltando"):
        carregar_config_ia(arquivo)
