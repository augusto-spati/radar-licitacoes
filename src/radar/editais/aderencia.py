"""Pontuação de aderência 0-100, explicável e sem IA (estilo "Smart Fit").

Sete critérios, cada um com peso (config/aderencia.toml, sobrescrito pelo perfil privado) e
uma fração de 0 a 1 com o motivo em texto: linha de serviço, habilitação (veredito da análise),
valor, tipo de cliente, geografia (distância às bases do perfil), duração e concorrência
esperada (desconto mediano do órgão). As portas (`Porta`) mudam o rótulo do edital e nunca o
escondem: exclusivo ME/EPP, consórcio vedado sem atestado próprio e "só em consórcio".

A parte de cálculo (`pontuar`) é pura; `aderencias` busca no banco o que falta à lista (itens
da comparação da análise e desconto do órgão), numa consulta por pedaço, e calcula na leitura.
"""

import csv
import heapq
import logging
import math
import re
import tomllib
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import cache
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from radar.editais.filtro import _ANALISE, Criterios, EditalResumo
from radar.editais.historico import _casos
from radar.editais.modelos import Edital

logger = logging.getLogger(__name__)

ARQUIVO_MUNICIPIOS = Path(__file__).parent / "dados" / "municipios.csv"
CRITERIOS_ADERENCIA = (
    "linha_servico",
    "habilitacao",
    "valor",
    "cliente",
    "geografia",
    "duracao",
    "concorrencia",
)
ROTULOS_CRITERIO = {
    "linha_servico": "Linha de serviço",
    "habilitacao": "Habilitação",
    "valor": "Valor",
    "cliente": "Tipo de cliente",
    "geografia": "Geografia",
    "duracao": "Duração",
    "concorrencia": "Concorrência esperada",
}
_CAMPOS_COMPARACAO = ("me_epp", "consorcio", "atestados", "prazo_execucao_dias")


# --- texto -----------------------------------------------------------------------------------


def sem_acento(texto: str) -> str:
    """Minúsculo, sem acento e com espaços simples."""
    decomposto = unicodedata.normalize("NFKD", texto.lower())
    return " ".join("".join(c for c in decomposto if not unicodedata.combining(c)).split())


def _casa_prefixo(texto: str, termo: str) -> bool:
    """O termo (já sem acento) casa no começo de uma palavra do texto (já sem acento)."""
    return re.search(r"(?<![a-z0-9])" + re.escape(termo), texto) is not None


def _casa_palavra(texto: str, termo: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(termo) + r"(?![a-z0-9])", texto) is not None


def _reais(valor: Decimal) -> str:
    inteiro = f"{valor:,.0f}".replace(",", ".")
    return f"R$ {inteiro}"


def _decimal(valor: Any) -> Decimal | None:
    if valor is None:
        return None
    try:
        return Decimal(str(valor))
    except InvalidOperation as erro:
        raise ValueError(f"número inválido: {valor!r}") from erro


# --- municípios ------------------------------------------------------------------------------


@cache
def _municipios() -> dict[tuple[str, str], tuple[float, float]]:
    """(UF, nome sem acento) -> (lat, lon), da tabela do IBGE (kelvins/Municipios-Brasileiros)."""
    tabela: dict[tuple[str, str], tuple[float, float]] = {}
    with ARQUIVO_MUNICIPIOS.open(encoding="utf-8", newline="") as arquivo:
        for linha in csv.DictReader(arquivo):
            chave = (linha["uf"], _nome_municipio(linha["nome"]))
            tabela[chave] = (float(linha["lat"]), float(linha["lon"]))
    return tabela


def _nome_municipio(nome: str) -> str:
    """Sem acento, sem hífen nem apóstrofo ("Embu-Guaçu" = "embu guacu", "D'Oeste" = "d oeste")."""
    return sem_acento(re.sub(r"[-'`´’]", " ", nome))


def coordenadas(municipio: str | None, uf: str | None) -> tuple[float, float] | None:
    """Coordenadas do município na UF; None se não achou (ou faltou um dos dois)."""
    if not municipio or not uf:
        return None
    nome = _nome_municipio(municipio)
    # "São Paulo/SP", "Campinas - SP": a UF colada no nome.
    nome = re.sub(rf"\s*[/ ]\s*{uf.lower()}$", "", nome).strip()
    return _municipios().get((uf.upper(), nome))


def distancia_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distância em linha reta (haversine), em km."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371.0 * math.asin(math.sqrt(h))


@cache
def uf_mais_proxima(ponto: tuple[float, float]) -> str:
    """UF do município da tabela mais perto do ponto (para base dada em lat/lon)."""
    (uf, _), _coords = min(_municipios().items(), key=lambda par: distancia_km(ponto, par[1]))
    return uf


# --- parâmetros ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Base:
    nome: str
    coordenadas: tuple[float, float] | None
    raio_km: float
    uf: str | None
    origem: str  # "município/UF" ou "lat, lon": vai para o motivo


@dataclass(frozen=True)
class Parametros:
    """A config padrão com o bloco `aderencia` do perfil por cima (`carregar_parametros`)."""

    pesos: dict[str, float]
    secoes: dict[str, Any]
    fracoes_linha: dict[str, float]
    bases: tuple[Base, ...] = ()
    bases_sem_coordenadas: tuple[str, ...] = ()
    valor_min: Decimal | None = None
    valor_max: Decimal | None = None
    valor_consorcio_max: Decimal | None = None
    tipos_cliente: tuple[str, ...] = ()
    depende_de_consorcio: bool = False

    def fracao(self, secao: str, chave: str, padrao: float = 0.5) -> float:
        return float(self.secoes.get(secao, {}).get(chave, padrao))


def ler_config_aderencia(caminho: Path) -> dict[str, Any]:
    with caminho.open("rb") as arquivo:
        return tomllib.load(arquivo)


def _juntar(base: dict[str, Any], por_cima: Mapping[str, Any]) -> dict[str, Any]:
    """Junta dicionários em profundidade; o de cima vence."""
    junto = dict(base)
    for chave, valor in por_cima.items():
        if isinstance(valor, Mapping) and isinstance(junto.get(chave), dict):
            junto[chave] = _juntar(junto[chave], valor)
        else:
            junto[chave] = valor
    return junto


def carregar_parametros(
    config: Mapping[str, Any], perfil: Mapping[str, Any] | None = None
) -> Parametros:
    """Parâmetros da config com o bloco `aderencia` do perfil (o resumo gravado) por cima.

    `ajustes` do perfil sobrescreve as seções da config (frações, limites); `linhas`, as frações
    das linhas do filtro. Peso de critério desconhecido, peso negativo ou fração de linha fora
    de [0, 1] é ValueError.
    """
    perfil = dict(perfil or {})
    pesos = {c: float(config["pesos"].get(c, 0)) for c in CRITERIOS_ADERENCIA}
    for nome, peso in dict(perfil.get("pesos") or {}).items():
        if nome not in CRITERIOS_ADERENCIA:
            raise ValueError(f"peso de critério desconhecido: {nome}")
        pesos[nome] = float(peso)
    if any(p < 0 for p in pesos.values()) or sum(pesos.values()) <= 0:
        raise ValueError("pesos precisam ser ≥ 0 e somar mais que zero")
    secoes = {nome: dict(valor) for nome, valor in config.items() if isinstance(valor, dict)}
    secoes = _juntar(secoes, dict(perfil.get("ajustes") or {}))
    geografia = secoes.setdefault("geografia", {})
    if perfil.get("raio_km") is not None:
        geografia["raio_km"] = float(perfil["raio_km"])
    fracoes_linha = {
        nome: float(f) for nome, f in secoes.get("linha_servico", {}).get("fracoes", {}).items()
    }
    fracoes_linha |= {nome: float(f) for nome, f in dict(perfil.get("linhas") or {}).items()}
    for nome, fracao in fracoes_linha.items():
        if not 0 <= fracao <= 1:
            raise ValueError(f"fração da linha {nome} fora de [0, 1]: {fracao}")
    raio_padrao = float(geografia.get("raio_km", 300))
    bases = tuple(_base(b, raio_padrao) for b in perfil.get("bases") or [])
    valor_max = _decimal(perfil.get("valor_max"))
    if valor_max is None:
        valor_max = _decimal(perfil.get("valor_maximo_obra"))
    return Parametros(
        pesos=pesos,
        secoes=secoes,
        fracoes_linha=fracoes_linha,
        bases=tuple(b for b in bases if b.coordenadas is not None),
        bases_sem_coordenadas=tuple(b.nome for b in bases if b.coordenadas is None),
        valor_min=_decimal(perfil.get("valor_min")),
        valor_max=valor_max,
        valor_consorcio_max=_decimal(perfil.get("valor_consorcio_max")),
        tipos_cliente=tuple(perfil.get("tipos_cliente") or ()),
        depende_de_consorcio=bool(perfil.get("depende_de_consorcio", False)),
    )


def _base(dados: Mapping[str, Any], raio_padrao: float) -> Base:
    nome = str(dados.get("nome") or "base")
    raio = float(dados.get("raio_km") or raio_padrao)
    if dados.get("lat") is not None and dados.get("lon") is not None:
        latlon = (float(dados["lat"]), float(dados["lon"]))
        uf = dados.get("uf") or uf_mais_proxima(latlon)
        return Base(nome, latlon, raio, uf, f"{latlon[0]:.2f}, {latlon[1]:.2f}")
    municipio, uf = dados.get("municipio"), dados.get("uf")
    ponto = coordenadas(municipio, uf)
    if ponto is None:
        logger.warning("aderencia_base_sem_coordenadas", extra={"base": nome})
    return Base(nome, ponto, raio, uf, f"{municipio}/{uf}")


# --- cálculo ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class DadosEdital:
    """O que a pontuação lê de um edital (o resumo da lista mais o que vem da análise)."""

    objeto: str
    orgao_nome: str
    uf: str | None
    municipio: str | None
    valor: Decimal | None
    veredito: str | None
    # As linhas do filtro que o edital casa (a mesma regra da lista: uma fonte só).
    linhas: Sequence[str] = ()
    # Itens da comparação da análise mais nova: dicts com campo, situacao e exigido.
    itens: Sequence[Mapping[str, Any]] = ()
    desconto_mediano: Decimal | None = None
    casos_desconto: int = 0
    # Município tirado do texto do edital pela análise (o local do serviço); sem ele, o
    # `municipio` é o da unidade do órgão.
    municipio_edital: str | None = None
    municipio_e_do_edital: bool = False
    # Valor ou município que a IA leu no edital (a fonte não publica) e que ainda não tem acerto
    # medido (`[campos_medidos]` de config/ia.toml): estimado, nunca fecha porta nem pontua
    # como fato.
    valor_a_conferir: bool = False
    municipio_a_conferir: bool = False


# Campos da extração lidos aqui (`editais` não importa `analise`: os nomes vêm em texto).
CAMPOS_IA_DA_NOTA = ("valor_estimado", "municipio_execucao", "prazo_execucao")
A_CONFERIR = "lido pela IA no edital, a conferir"


@dataclass(frozen=True)
class PontoCriterio:
    criterio: str
    rotulo: str
    pontos: int
    maximo: int
    motivo: str
    # Sem o dado, o critério vale um meio-termo da config: é estimado.
    estimado: bool = False
    fracao: float = field(repr=False, default=0.0)


@dataclass(frozen=True)
class Porta:
    chave: str  # me_epp | consorcio_vedado | so_consorcio
    rotulo: str
    motivo: str
    fora: bool


@dataclass(frozen=True)
class Aderencia:
    """Nota 0-100; a soma dos `pontos` dos critérios é a nota, e a dos `maximo` é 100."""

    pontos: int
    criterios: list[PontoCriterio]
    portas: list[Porta]
    estimados: int = 0
    baixa_confianca: bool = False

    @property
    def fora(self) -> bool:
        return any(p.fora for p in self.portas)


@dataclass(frozen=True)
class _Calculo:
    fracao: float
    motivo: str
    estimado: bool = False


def _itens(dados: DadosEdital, campo: str) -> list[Mapping[str, Any]]:
    return [i for i in dados.itens if i.get("campo") == campo]


def _acima_do_solo(dados: DadosEdital, p: Parametros) -> bool:
    """Valor acima do teto para ir sozinha; o valor lido pela IA sem acerto medido não conta."""
    return (
        dados.valor is not None
        and not dados.valor_a_conferir
        and p.valor_max is not None
        and dados.valor > p.valor_max
    )


def portas(dados: DadosEdital, p: Parametros) -> list[Porta]:
    """As portas que acendem: rótulo e motivo, sem esconder o edital."""
    achadas: list[Porta] = []
    if any(i.get("situacao") == "nao_atende" for i in _itens(dados, "me_epp")):
        achadas.append(
            Porta("me_epp", "Fora: exclusivo ME/EPP", "edital exclusivo para ME/EPP", fora=True)
        )
    vedado = any(i.get("exigido") == "vedado" for i in _itens(dados, "consorcio"))
    atestados = _itens(dados, "atestados")
    sem_atestado = any(i.get("situacao") != "atende" for i in atestados)
    acima = _acima_do_solo(dados, p)
    teto = f"valor acima do teto para ir sozinha ({_reais(p.valor_max or Decimal(0))})"
    if vedado:
        razoes = []
        if p.depende_de_consorcio:
            razoes.append("o perfil depende de consórcio")
        if sem_atestado:
            razoes.append("atestado exigido sem atestado próprio confirmado")
        if acima:
            razoes.append(teto)
        if razoes:
            achadas.append(
                Porta(
                    "consorcio_vedado",
                    "Fora: consórcio vedado sem atestado próprio",
                    "consórcio vedado e " + "; ".join(razoes),
                    fora=True,
                )
            )
    elif p.depende_de_consorcio or acima:
        motivo = "o perfil depende de consórcio" if p.depende_de_consorcio else teto
        achadas.append(Porta("so_consorcio", "Só em consórcio", motivo, fora=False))
    return achadas


def _linha_servico(dados: DadosEdital, p: Parametros) -> _Calculo:
    """A linha do filtro (a mesma da lista) de maior fração; sem linha, `sem_linha`."""
    if not dados.linhas:
        return _Calculo(p.fracao("linha_servico", "sem_linha", 0.0), "nenhuma linha do filtro")
    melhor = max(dados.linhas, key=lambda linha: p.fracoes_linha.get(linha, 0.0))
    fracao = p.fracoes_linha.get(melhor, 0.0)
    outras = [linha for linha in dados.linhas if linha != melhor]
    texto = f"linha {melhor}" + (f" (também {', '.join(outras)})" if outras else "")
    return _Calculo(fracao, texto)


def _habilitacao(
    dados: DadosEdital, p: Parametros, achadas: list[Porta], considerar_veredito: bool
) -> _Calculo:
    h = "habilitacao"
    if any(a.fora for a in achadas):
        return _Calculo(0.0, "porta fechada: " + "; ".join(a.rotulo for a in achadas if a.fora))
    if not considerar_veredito:
        return _Calculo(
            p.fracao(h, "perfil_exemplo"), "perfil de exemplo: o veredito não conta", True
        )
    if dados.veredito == "apto":
        if any(a.chave == "so_consorcio" for a in achadas):
            return _Calculo(p.fracao(h, "apto_em_consorcio"), "apto, mas só em consórcio")
        return _Calculo(p.fracao(h, "apto", 1.0), "apto pela análise do edital")
    if dados.veredito == "inapto":
        return _Calculo(p.fracao(h, "inapto", 0.0), "inapto pela análise do edital")
    if dados.veredito == "verificar":
        return _Calculo(p.fracao(h, "verificar"), "a análise pede para verificar exigências")
    return _Calculo(p.fracao(h, "sem_analise"), "edital ainda sem análise", True)


def _valor(dados: DadosEdital, p: Parametros) -> _Calculo:
    v = "valor"
    if dados.valor is None:
        return _Calculo(p.fracao(v, "sem_valor"), "sem valor estimado (ou sigiloso)", True)
    valor = _reais(dados.valor)
    if dados.valor_a_conferir:
        return _Calculo(p.fracao(v, "sem_valor"), f"{valor}, {A_CONFERIR}", True)
    if p.valor_max is None and p.valor_min is None:
        return _Calculo(p.fracao(v, "sem_faixa"), f"{valor}; o perfil não tem faixa", True)
    if p.valor_min is not None and dados.valor < p.valor_min:
        return _Calculo(p.fracao(v, "abaixo"), f"{valor}, abaixo do mínimo ({_reais(p.valor_min)})")
    if p.valor_max is None or dados.valor <= p.valor_max:
        return _Calculo(p.fracao(v, "na_faixa", 1.0), f"{valor}, na faixa preferida")
    if p.valor_consorcio_max is not None and dados.valor <= p.valor_consorcio_max:
        return _Calculo(p.fracao(v, "em_consorcio"), f"{valor}, acima do teto sozinha: consórcio")
    return _Calculo(p.fracao(v, "acima"), f"{valor}, acima da faixa do perfil")


def tipo_de_cliente(orgao_nome: str, p: Parametros) -> str:
    texto = sem_acento(re.sub(r"[-./]", " ", orgao_nome))
    for tipo, termos in p.secoes.get("cliente", {}).get("termos", {}).items():
        if any(_casa_palavra(texto, sem_acento(t)) for t in termos):
            return str(tipo)
    return "outro"


_NOMES_TIPO = {
    "estatal_saneamento": "estatal de saneamento",
    "autarquia_saneamento": "autarquia ou serviço municipal de água",
    "consorcio_publico": "consórcio público",
    "prefeitura": "prefeitura",
    "outro": "outro órgão",
}


def _cliente(dados: DadosEdital, p: Parametros) -> _Calculo:
    tipo = tipo_de_cliente(dados.orgao_nome, p)
    secao = p.secoes.get("cliente", {})
    fracao = float(secao.get("fracoes", {}).get(tipo, 0))
    nome = _NOMES_TIPO.get(tipo, tipo)
    if p.tipos_cliente:
        if tipo in p.tipos_cliente:
            return _Calculo(float(secao.get("preferido", 1)), f"{nome}: tipo preferido do perfil")
        teto = float(secao.get("nao_preferido", fracao))
        return _Calculo(min(fracao, teto), f"{nome}: fora dos preferidos")
    return _Calculo(fracao, nome)


def _prazo_meses(dados: DadosEdital) -> float | None:
    for item in _itens(dados, "prazo_execucao_dias"):
        achado = re.search(r"\d+(?:[.,]\d+)?", str(item.get("exigido") or ""))
        if achado:
            return float(achado.group().replace(",", ".")) / 30
    achado = re.search(r"(\d{1,3})\s*(?:\([a-z ]+\)\s*)?meses", sem_acento(dados.objeto))
    return float(achado.group(1)) if achado else None


def _duracao(dados: DadosEdital, p: Parametros) -> _Calculo:
    d = "duracao"
    meses = _prazo_meses(dados)
    if meses is not None:
        texto = f"{meses:.0f} meses"
        if meses >= p.fracao(d, "meses_longo", 12):
            return _Calculo(p.fracao(d, "longo", 1.0), f"{texto}: contrato longo")
        return _Calculo(p.fracao(d, "curto"), f"{texto}: contrato curto")
    texto = sem_acento(dados.objeto)
    termos = p.secoes.get(d, {}).get("termos_continuado", [])
    termo = next((t for t in termos if _casa_prefixo(texto, t)), None)
    if termo is not None:
        motivo = f"serviço continuado ou registro de preços (“{termo}”)"
        return _Calculo(p.fracao(d, "longo", 1.0), motivo)
    return _Calculo(p.fracao(d, "sem_prazo"), "prazo não informado", True)


def _geografia(dados: DadosEdital, p: Parametros) -> _Calculo:
    g = "geografia"
    if not p.bases:
        motivo = "o perfil não tem bases com localização"
        if p.bases_sem_coordenadas:
            motivo = f"base sem município na tabela do IBGE: {', '.join(p.bases_sem_coordenadas)}"
        return _Calculo(p.fracao(g, "sem_bases"), motivo, True)
    # O local do serviço tirado do edital vale mais que a sede do órgão.
    municipio: str | None = dados.municipio_edital or dados.municipio
    do_edital = bool(dados.municipio_edital) or dados.municipio_e_do_edital
    # Só o município lido pela IA, sem acerto medido: vale como não localizado (estimado).
    a_conferir = dados.municipio_a_conferir and not dados.municipio_edital
    ponto = None if a_conferir else coordenadas(municipio, dados.uf)
    if ponto is None:
        lido = f" ({municipio}, {A_CONFERIR})" if a_conferir and municipio else ""
        if dados.uf and dados.uf in {b.uf for b in p.bases}:
            motivo = f"município não localizado{lido}; mesma UF de uma base"
            return _Calculo(p.fracao(g, "sem_municipio_mesma_uf"), motivo, True)
        motivo = f"município não localizado{lido}"
        return _Calculo(p.fracao(g, "sem_municipio", 0.25), motivo, True)
    fator = p.fracao(g, "fator_rodoviario", 1.0)
    medidas = [(distancia_km(ponto, b.coordenadas) * fator, b) for b in p.bases if b.coordenadas]
    km, base = min(medidas, key=lambda m: m[0] / m[1].raio_km)
    ate = "do local do edital" if do_edital else "distância até o órgão"
    texto = f"~{km:.0f} km da base {base.nome} (raio {base.raio_km:.0f} km; {ate}, {municipio})"
    if km <= base.raio_km:
        return _Calculo(p.fracao(g, "no_raio", 1.0), texto)
    if km <= 2 * base.raio_km:
        return _Calculo(p.fracao(g, "ate_o_dobro"), f"{texto}: até o dobro do raio")
    # Exceção opcional (só do perfil): longe, mas contrato grande e longo.
    grande = _decimal(p.secoes.get(g, {}).get("valor_grande"))
    meses_grande = p.secoes.get(g, {}).get("meses_grande")
    meses = _prazo_meses(dados)
    if (
        grande is not None
        and meses_grande is not None
        and dados.valor is not None
        and not dados.valor_a_conferir
        and dados.valor >= grande
        and meses is not None
        and meses >= float(meses_grande)
    ):
        return _Calculo(p.fracao(g, "longe_grande"), f"{texto}: longe, mas grande e longo")
    return _Calculo(p.fracao(g, "longe", 0.25), f"{texto}: longe")


def _concorrencia(dados: DadosEdital, p: Parametros) -> _Calculo:
    c = "concorrencia"
    minimo = int(p.fracao(c, "minimo_casos", 3))
    if dados.desconto_mediano is None or dados.casos_desconto < minimo:
        return _Calculo(p.fracao(c, "sem_historico"), "sem histórico de desconto do órgão", True)
    desconto = float(dados.desconto_mediano)
    texto = f"desconto mediano do órgão {desconto:.0%} em {dados.casos_desconto} contratações"
    if desconto < p.fracao(c, "desconto_baixo", 0.10):
        return _Calculo(p.fracao(c, "baixo", 1.0), texto)
    if desconto <= p.fracao(c, "desconto_alto", 0.30):
        return _Calculo(p.fracao(c, "medio"), texto)
    return _Calculo(p.fracao(c, "alto", 0.25), f"{texto}: disputa acirrada")


def _repartir(valores: list[float], total: int, tetos: list[int] | None = None) -> list[int]:
    """Arredonda `valores` para inteiros que somam `total` (maior resto), sem passar dos tetos."""
    inteiros = [math.floor(v) for v in valores]
    if tetos is not None:
        inteiros = [min(i, t) for i, t in zip(inteiros, tetos, strict=True)]
    falta = total - sum(inteiros)
    ordem = sorted(
        range(len(valores)), key=lambda i: valores[i] - math.floor(valores[i]), reverse=True
    )
    while falta > 0:
        mudou = False
        for i in ordem:
            if falta == 0:
                break
            if tetos is None or inteiros[i] < tetos[i]:
                inteiros[i] += 1
                falta -= 1
                mudou = True
        if not mudou:
            break
    return inteiros


def pontuar(dados: DadosEdital, p: Parametros, considerar_veredito: bool = True) -> Aderencia:
    """Nota 0-100, a quebra por critério (pontos, máximo e motivo) e as portas.

    Os pesos viram a escala de 100 (os máximos somam 100 e os pontos somam a nota). Com porta
    "Fora", a nota fica no máximo `[portas] teto_fora` (os pontos encolhem na mesma proporção).
    """
    achadas = portas(dados, p)
    calculos = {
        "linha_servico": _linha_servico(dados, p),
        "habilitacao": _habilitacao(dados, p, achadas, considerar_veredito),
        "valor": _valor(dados, p),
        "cliente": _cliente(dados, p),
        "geografia": _geografia(dados, p),
        "duracao": _duracao(dados, p),
        "concorrencia": _concorrencia(dados, p),
    }
    soma_pesos = sum(p.pesos.values())
    ativos = [c for c in CRITERIOS_ADERENCIA if p.pesos[c] > 0]
    maximos_exatos = [100 * p.pesos[c] / soma_pesos for c in ativos]
    fracoes = [min(1.0, max(0.0, calculos[c].fracao)) for c in ativos]
    pontos_exatos = [m * f for m, f in zip(maximos_exatos, fracoes, strict=True)]
    total_exato = sum(pontos_exatos)
    motivo_teto = ""
    teto_fora = p.fracao("portas", "teto_fora", 30)
    if any(a.fora for a in achadas) and total_exato > teto_fora:
        escala = teto_fora / total_exato
        pontos_exatos = [x * escala for x in pontos_exatos]
        total_exato = teto_fora
        motivo_teto = f"; nota limitada a {teto_fora:.0f} pela porta"
    maximos = _repartir(maximos_exatos, 100)
    total = round(total_exato)
    pontos = _repartir(pontos_exatos, total, maximos)
    criterios = []
    for i, criterio in enumerate(ativos):
        calculo = calculos[criterio]
        motivo = calculo.motivo + (motivo_teto if criterio == "habilitacao" else "")
        criterios.append(
            PontoCriterio(
                criterio,
                ROTULOS_CRITERIO[criterio],
                pontos[i],
                maximos[i],
                motivo,
                calculo.estimado,
                fracoes[i],
            )
        )
    estimados = sum(1 for c in criterios if c.estimado)
    baixa = estimados >= int(p.fracao("confianca", "estimados_baixa", 3))
    return Aderencia(sum(pontos), criterios, achadas, estimados, baixa)


# --- banco -----------------------------------------------------------------------------------

_PEDACO = 500


@dataclass(frozen=True)
class _Extra:
    orgao_cnpj: str | None
    itens: list[dict[str, Any]]
    municipio_edital: str | None = None


def _extras(
    sessao: Session, chaves: Sequence[tuple[str, str]], modelo: str | None
) -> dict[tuple[str, str], _Extra]:
    """CNPJ do órgão, itens (me_epp, consórcio, atestados, prazo) e município do edital da
    análise mais nova."""
    extras: dict[tuple[str, str], _Extra] = {}
    for inicio in range(0, len(chaves), _PEDACO):
        pedaco = list(chaves[inicio : inicio + _PEDACO])
        cnpjs = sessao.execute(
            select(Edital.fonte, Edital.id_na_fonte, Edital.orgao_cnpj).where(
                tuple_(Edital.fonte, Edital.id_na_fonte).in_(pedaco)
            )
        )
        for fonte, id_na_fonte, cnpj in cnpjs:
            extras[(fonte, id_na_fonte)] = _Extra(cnpj, [])
        if modelo is None:
            continue
        ultimas = (
            select(
                _ANALISE.c.fonte,
                _ANALISE.c.id_na_fonte,
                _ANALISE.c.comparacao,
                _ANALISE.c.municipio_edital,
            )
            .where(
                tuple_(_ANALISE.c.fonte, _ANALISE.c.id_na_fonte).in_(pedaco),
                _ANALISE.c.modelo == modelo,
            )
            .distinct(_ANALISE.c.fonte, _ANALISE.c.id_na_fonte)
            .order_by(
                _ANALISE.c.fonte,
                _ANALISE.c.id_na_fonte,
                _ANALISE.c.criada_em.desc(),
                _ANALISE.c.id.desc(),
            )
        )
        for fonte, id_na_fonte, comparacao, municipio in sessao.execute(ultimas):
            itens = (comparacao or {}).get("itens") or []
            uteis = [
                {k: i.get(k) for k in ("campo", "situacao", "exigido")}
                for i in itens
                if isinstance(i, dict) and i.get("campo") in _CAMPOS_COMPARACAO
            ]
            atual = extras.get((fonte, id_na_fonte))
            extras[(fonte, id_na_fonte)] = _Extra(
                atual.orgao_cnpj if atual else None, uteis, municipio or None
            )
    return extras


def descontos_por_orgao(
    sessao: Session, criterios: Criterios, agora: datetime, cnpjs: Iterable[str]
) -> dict[str, tuple[Decimal, int]]:
    """Desconto mediano e número de contratações homologadas com desconto, por CNPJ do órgão
    (o recorte do histórico do órgão: 24 meses, linhas do filtro, PNCP e TCE-PE)."""
    lista = sorted({c for c in cnpjs if c})
    if not lista:
        return {}
    casos = _casos(criterios, agora)
    consulta = (
        select(
            casos.c.orgao_cnpj,
            func.percentile_cont(0.5).within_group(casos.c.desconto),
            func.count(),
        )
        .where(
            casos.c.situacao == "homologada",
            casos.c.desconto.is_not(None),
            casos.c.orgao_cnpj.in_(lista),
        )
        .group_by(casos.c.orgao_cnpj)
    )
    return {
        cnpj: (Decimal(str(mediana)), int(n))
        for cnpj, mediana, n in sessao.execute(consulta)
        if mediana is not None
    }


class CacheDescontos:
    """Descontos por órgão guardados por `ttl` (no container da API): o histórico muda por dia.

    CNPJ sem histórico também fica guardado (como ausente), para não repetir a consulta.
    """

    def __init__(self, ttl: timedelta = timedelta(minutes=10)) -> None:
        self._ttl = ttl
        self._guardados: dict[str, tuple[datetime, tuple[Decimal, int] | None]] = {}

    def obter(
        self, sessao: Session, criterios: Criterios, agora: datetime, cnpjs: Iterable[str]
    ) -> dict[str, tuple[Decimal, int]]:
        pedidos = {c for c in cnpjs if c}
        validos = {c: v for c, (quando, v) in self._guardados.items() if agora - quando < self._ttl}
        faltam = pedidos - set(validos)
        if faltam:
            novos = descontos_por_orgao(sessao, criterios, agora, faltam)
            for cnpj in faltam:
                self._guardados[cnpj] = (agora, novos.get(cnpj))
                validos[cnpj] = novos.get(cnpj)
        return {c: v for c in pedidos if (v := validos.get(c)) is not None}


def aderencias(
    sessao: Session,
    editais: Sequence[EditalResumo],
    criterios: Criterios,
    agora: datetime,
    parametros: Parametros,
    modelo_analise: str | None = None,
    considerar_veredito: bool = True,
    cache: CacheDescontos | None = None,
    campos_ia_medidos: frozenset[str] = frozenset(),
) -> dict[tuple[str, str], Aderencia]:
    """A aderência de cada edital, calculada na leitura (duas consultas por pedaço de 500 e,
    sem `cache` ou com ele vencido, a dos descontos).

    Valor, município e prazo de execução lidos pela IA entram como fato só se o campo está em
    `campos_ia_medidos` (o registro de config/ia.toml; vazio = nenhum)."""
    valor_medido = "valor_estimado" in campos_ia_medidos
    municipio_medido = "municipio_execucao" in campos_ia_medidos
    prazo_medido = "prazo_execucao" in campos_ia_medidos
    chaves = [(e.fonte, e.id_na_fonte) for e in editais]
    extras = _extras(sessao, chaves, modelo_analise)
    cnpjs = [x.orgao_cnpj for x in extras.values() if x.orgao_cnpj]
    descontos = (
        cache.obter(sessao, criterios, agora, cnpjs)
        if cache is not None
        else descontos_por_orgao(sessao, criterios, agora, cnpjs)
    )
    resultado: dict[tuple[str, str], Aderencia] = {}
    for edital in editais:
        extra = extras.get((edital.fonte, edital.id_na_fonte), _Extra(None, []))
        desconto = descontos.get(extra.orgao_cnpj or "")
        dados = DadosEdital(
            objeto=edital.objeto,
            orgao_nome=edital.orgao_nome,
            uf=edital.uf,
            municipio=edital.municipio,
            valor=edital.valor_estimado,
            veredito=edital.veredito,
            linhas=edital.linhas,
            itens=[
                i for i in extra.itens if prazo_medido or i.get("campo") != "prazo_execucao_dias"
            ],
            desconto_mediano=None if desconto is None else desconto[0],
            casos_desconto=0 if desconto is None else desconto[1],
            municipio_edital=extra.municipio_edital if municipio_medido else None,
            municipio_e_do_edital=edital.municipio_do_edital,
            valor_a_conferir=edital.valor_do_edital and not valor_medido,
            municipio_a_conferir=edital.municipio_do_edital and not municipio_medido,
        )
        resultado[(edital.fonte, edital.id_na_fonte)] = pontuar(
            dados, parametros, considerar_veredito
        )
    return resultado


def ordenar_por_aderencia[T: EditalResumo](
    editais: Sequence[T], notas: Mapping[tuple[str, str], Aderencia], limite: int | None = None
) -> list[T]:
    """Elegíveis da maior nota para a menor e, depois deles, os de porta "Fora"; o empate
    mantém a ordem que veio (a da prioridade). Com `limite`, só os primeiros (heap)."""
    posicao = {(e.fonte, e.id_na_fonte): i for i, e in enumerate(editais)}

    def chave(edital: T) -> tuple[int, int, int]:
        aderencia = notas.get((edital.fonte, edital.id_na_fonte))
        fora = 1 if aderencia is not None and aderencia.fora else 0
        pontos = -1 if aderencia is None else aderencia.pontos
        return (fora, -pontos, posicao[(edital.fonte, edital.id_na_fonte)])

    if limite is None:
        return sorted(editais, key=chave)
    return heapq.nsmallest(limite, editais, key=chave)
