"""Gabarito de referência: um modelo forte, com o prompt "professor", lê o texto dos evals e
grava um rascunho de gabarito (`conferido: false`, `origem: "referencia:<modelo>"`) em
`evals/referencia/`. Passa pela mesma ancoragem literal e pela mesma junção da produção:
o trecho existe no texto, a página sai da posição do trecho e o número precisa estar escrito.

Nunca escreve em `evals/gabarito/` (os feitos à mão) nem sobrescreve uma referência que um
humano já começou a conferir (`itens_conferidos`, `campos_conferidos` ou `conferido`).
"""

import copy
import hashlib
import json
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from importlib import resources
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from radar.analise.cache import versao_prompt
from radar.analise.evals import (
    CAMPOS_EVAL,
    CAMPOS_ORIGINAIS,
    PASTA_GABARITO,
    PASTA_REFERENCIA,
    PREFIXO_ORIGEM_REFERENCIA,
    DocumentoGabarito,
    Gabarito,
    TextoEval,
    slug,
)
from radar.analise.exigencias import Achado, esquema_resposta
from radar.analise.extrator import SISTEMA, Chamada, Extracao, extrair_exigencias
from radar.analise.provedor import ConfigIA, Provedor

ADENDO: str = (
    resources.files("radar.analise").joinpath("prompts/referencia.md").read_text(encoding="utf-8")
)
SISTEMA_REFERENCIA = f"{SISTEMA}\n\n{ADENDO}"


class RespostaReferencia(BaseModel):
    """A resposta do professor: o raciocínio antes dos achados (o raciocínio não é usado)."""

    model_config = ConfigDict(extra="forbid")

    analise: str = ""
    achados: list[Achado]


def esquema_referencia() -> dict[str, Any]:
    """O esquema da extração com `analise` (texto) antes de `achados`: o modelo escreve o
    raciocínio primeiro, na mesma chamada de ferramenta."""
    base = esquema_resposta()
    return {
        "type": "object",
        "properties": {
            "analise": {"type": "string"},
            "achados": copy.deepcopy(base["properties"]["achados"]),
        },
        "required": ["analise", "achados"],
        "additionalProperties": False,
    }


def ler_achados_referencia(texto: str) -> list[Achado]:
    return RespostaReferencia.model_validate_json(texto).achados


def versao_referencia() -> str:
    return versao_prompt(SISTEMA_REFERENCIA, esquema_referencia())


@dataclass(frozen=True)
class ConfigReferencia:
    modelo: str
    caracteres_por_trecho: int
    max_trechos: int
    max_tokens: int


def carregar_config_referencia(caminho: Path, config_ia: ConfigIA) -> ConfigReferencia:
    """Seção `[referencia]` de config/ia.toml; o modelo precisa ter preço em `[modelos]`."""
    with caminho.open("rb") as arquivo:
        secao = tomllib.load(arquivo).get("referencia", {})
    config = ConfigReferencia(
        modelo=str(secao.get("modelo", config_ia.modelo_padrao)),
        caracteres_por_trecho=int(secao.get("caracteres_por_trecho", 150000)),
        max_trechos=int(secao.get("max_trechos", 12)),
        max_tokens=int(secao.get("max_tokens", 12000)),
    )
    config_ia.preco(config.modelo)
    if min(config.caracteres_por_trecho, config.max_trechos, config.max_tokens) <= 0:
        raise ValueError("[referencia]: tamanhos precisam ser positivos")
    return config


def config_ia_da_referencia(config_ia: ConfigIA, ref: ConfigReferencia) -> ConfigIA:
    """A config da extração com os trechos grandes e a saída longa do professor."""
    return replace(
        config_ia,
        caracteres_por_trecho=ref.caracteres_por_trecho,
        max_trechos=ref.max_trechos,
        max_tokens=ref.max_tokens,
    )


def conjunto_para(edital: str) -> Literal["ajuste", "teste"]:
    """Estável por edital: ~1/3 no `teste`, o resto no `ajuste`."""
    return "teste" if hashlib.sha256(edital.encode()).digest()[0] % 3 == 0 else "ajuste"


def extrair_referencia(
    texto: TextoEval, provedor: Provedor, config_ia: ConfigIA, ref: ConfigReferencia
) -> Extracao:
    return extrair_exigencias(
        texto.paginas,
        provedor,
        ref.modelo,
        config_ia_da_referencia(config_ia, ref),
        texto.valor_estimado,
        paginas_de_retificacao=frozenset(texto.paginas_de_retificacao),
        paginas_informativas=frozenset(texto.paginas_informativas),
        chamadas=[Chamada(sistema=SISTEMA_REFERENCIA, esquema=esquema_referencia())],
        leitor=ler_achados_referencia,
    )


def _documentos(texto: TextoEval) -> list[DocumentoGabarito]:
    documentos = []
    for d in texto.documentos:
        if not d.get("url"):
            continue
        documentos.append(
            DocumentoGabarito(
                sequencial=int(str(d.get("sequencial", 0))),
                url=str(d["url"]),
                sha256=str(d.get("sha256") or ""),
            )
        )
    return documentos


def gabarito_de_referencia(
    texto: TextoEval,
    extracao: Extracao,
    modelo: str,
    hoje: date,
    conjunto: Literal["ajuste", "teste"],
    custo_usd: Decimal | None = None,
) -> Gabarito:
    avisos = []
    if extracao.trechos_invalidos:
        avisos.append(
            f"ATENÇÃO: {extracao.trechos_invalidos} de {extracao.trechos} trechos sem resposta "
            "válida (cortada ou fora do esquema): pode faltar exigência."
        )
    if extracao.truncado:
        avisos.append("ATENÇÃO: o texto passou de max_trechos e o fim não foi lido.")
    custo = "" if custo_usd is None else f", US$ {custo_usd:.4f}"
    observacoes = " ".join(
        [
            f"Rascunho de referência gerado por {modelo} em {hoje.isoformat()} (prompt "
            f"professor {versao_referencia()}, {extracao.trechos} trechos, "
            f"{extracao.achados_descartados} achados descartados pela ancoragem{custo}).",
            "Não conferido: serve de régua relativa entre modelos até a conferência humana "
            "(radar avaliar conferencia).",
            *avisos,
        ]
    )
    return Gabarito(
        edital=texto.edital,
        documentos=_documentos(texto),
        conjunto=conjunto,
        conferido=False,
        conferido_por=None,
        conferido_em=None,
        observacoes=observacoes,
        exigencias=extracao.exigencias,
        origem=f"{PREFIXO_ORIGEM_REFERENCIA}{modelo}",
        campos=list(CAMPOS_EVAL),
    )


def ja_conferida(gabarito: Gabarito) -> bool:
    return bool(
        gabarito.conferido
        or gabarito.itens_conferidos
        or gabarito.campos_conferidos
        or gabarito.auditoria
        or gabarito.fora_da_metrica
    )


def caminho_referencia(raiz: Path, edital: str) -> Path:
    return raiz / PASTA_REFERENCIA / f"{slug(edital)}.json"


def conjunto_do_edital(raiz: Path, edital: str) -> Literal["ajuste", "teste"]:
    """O do gabarito feito à mão, se houver (o texto do `teste` não pode virar `ajuste`);
    senão, o da referência já gravada; senão, `conjunto_para`."""
    for pasta in (PASTA_GABARITO, PASTA_REFERENCIA):
        caminho = raiz / pasta / f"{slug(edital)}.json"
        if caminho.is_file():
            return Gabarito.model_validate_json(caminho.read_text(encoding="utf-8")).conjunto
    return conjunto_para(edital)


def escrever_gabarito(caminho: Path, gabarito: Gabarito) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    dados = gabarito.model_dump(mode="json", exclude_defaults=False)
    texto = json.dumps(dados, ensure_ascii=False, indent=2) + "\n"
    caminho.write_text(texto, encoding="utf-8", newline="\n")


def gravar_referencia(raiz: Path, gabarito: Gabarito) -> Literal["gravada", "mantida"]:
    """Grava em evals/referencia/. Referência que um humano já começou a conferir fica."""
    if not gabarito.origem.startswith(PREFIXO_ORIGEM_REFERENCIA):
        raise ValueError("só gabarito de referência vai para evals/referencia/")
    caminho = caminho_referencia(raiz, gabarito.edital)
    if caminho.is_file():
        atual = Gabarito.model_validate_json(caminho.read_text(encoding="utf-8"))
        if ja_conferida(atual):
            return "mantida"
    escrever_gabarito(caminho, gabarito)
    return "gravada"


# --- Seleção de editais variados para o lote de referência -------------------------------


@dataclass(frozen=True)
class Candidato:
    """Um edital aberto e as métricas que a análise gravada dele preencheu."""

    id_publico: str
    fonte: str
    orgao: str
    metricas: frozenset[str]


CAMPOS_NOVOS_EVAL = tuple(m for m in CAMPOS_EVAL if m not in CAMPOS_ORIGINAIS)


def _pontos(c: Candidato, cobertura: dict[str, int], orgaos: set[str]) -> float:
    """Campo novo pouco coberto vale mais; órgão repetido vale menos."""
    novos = sum(1 / (1 + cobertura.get(m, 0)) for m in c.metricas if m in CAMPOS_NOVOS_EVAL)
    outros = 0.1 * sum(1 for m in c.metricas if m not in CAMPOS_NOVOS_EVAL)
    return 2 * novos + outros + (0 if c.orgao in orgaos else 1.5)


def _da_fonte(fonte: str) -> Callable[[Candidato], bool]:
    return lambda c: c.fonte == fonte


def selecionar_variados(
    candidatos: list[Candidato],
    n: int,
    excluir: set[str],
    minimo_por_fonte: dict[str, int],
) -> list[Candidato]:
    """Escolha gulosa: primeiro o mínimo de cada fonte (ex.: Sanepar), depois o resto, sempre o
    que mais cobre campo novo ainda pouco coberto e de órgão ainda não escolhido."""
    livres = sorted(
        (c for c in candidatos if c.id_publico not in excluir), key=lambda c: c.id_publico
    )
    escolhidos: list[Candidato] = []
    cobertura: dict[str, int] = {}
    orgaos: set[str] = set()

    def pegar(filtro: Callable[[Candidato], bool]) -> bool:
        opcoes = [c for c in livres if filtro(c)]
        if not opcoes:
            return False
        melhor = max(opcoes, key=lambda c: _pontos(c, cobertura, orgaos))
        livres.remove(melhor)
        escolhidos.append(melhor)
        orgaos.add(melhor.orgao)
        for m in melhor.metricas:
            cobertura[m] = cobertura.get(m, 0) + 1
        return True

    for fonte, minimo in sorted(minimo_por_fonte.items()):
        for _ in range(minimo):
            if len(escolhidos) >= n or not pegar(_da_fonte(fonte)):
                break
    while len(escolhidos) < n and pegar(lambda c: True):
        pass
    return escolhidos
