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
import logging
import math
import re
import tomllib
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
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


# --- parâmetros ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Categoria:
    nome: str
    rotulo: str
    fracao: float
    termos: tuple[str, ...]


@dataclass(frozen=True)
class Base:
    nome: str
    coordenadas: tuple[float, float] | None
    raio_km: float
    origem: str  # "município/UF" ou "lat, lon": vai para o motivo


@dataclass(frozen=True)
class Parametros:
    """A config padrão com o bloco `aderencia` do perfil por cima (`carregar_parametros`)."""

    pesos: dict[str, float]
    secoes: dict[str, Any]
    categorias: tuple[Categoria, ...]
    bases: tuple[Base, ...] = ()
    valor_min: Decimal | None = None
    valor_max: Decimal | None = None
    valor_consorcio_max: Decimal | None = None
    tipos_cliente: tuple[str, ...] = ()
    depende_de_consorcio: bool = False

    def fracao(self, secao: str, chave: str) -> float:
        return float(self.secoes[secao][chave])


def ler_config_aderencia(caminho: Path) -> dict[str, Any]:
    with caminho.open("rb") as arquivo:
        return tomllib.load(arquivo)


def carregar_parametros(
    config: Mapping[str, Any], perfil: Mapping[str, Any] | None = None
) -> Parametros:
    """Parâmetros da config com o bloco `aderencia` do perfil (o resumo gravado) por cima.

    Peso de critério desconhecido, fração fora de [0, 1] ou peso negativo é ValueError.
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
    geografia = secoes.setdefault("geografia", {})
    if perfil.get("raio_km") is not None:
        geografia["raio_km"] = float(perfil["raio_km"])
    categorias = _categorias(
        dict(config.get("linha_servico", {}).get("categorias", {})),
        dict(perfil.get("linhas") or {}),
    )
    raio_padrao = float(geografia.get("raio_km", 300))
    valor_max = _decimal(perfil.get("valor_max"))
    if valor_max is None:
        valor_max = _decimal(perfil.get("valor_maximo_obra"))
    return Parametros(
        pesos=pesos,
        secoes=secoes,
        categorias=categorias,
        bases=tuple(_base(b, raio_padrao) for b in perfil.get("bases") or []),
        valor_min=_decimal(perfil.get("valor_min")),
        valor_max=valor_max,
        valor_consorcio_max=_decimal(perfil.get("valor_consorcio_max")),
        tipos_cliente=tuple(perfil.get("tipos_cliente") or ()),
        depende_de_consorcio=bool(perfil.get("depende_de_consorcio", False)),
    )


def _categorias(padrao: dict[str, Any], do_perfil: dict[str, Any]) -> tuple[Categoria, ...]:
    juntas = {nome: dict(valor) for nome, valor in padrao.items()}
    for nome, valor in do_perfil.items():
        juntas.setdefault(nome, {}).update(dict(valor))
    categorias = []
    for nome, dados in juntas.items():
        fracao = float(dados.get("fracao", 0))
        if not 0 <= fracao <= 1:
            raise ValueError(f"fração da linha {nome} fora de [0, 1]: {fracao}")
        termos = tuple(sem_acento(t) for t in dados.get("termos", []))
        categorias.append(Categoria(nome, str(dados.get("rotulo", nome)), fracao, termos))
    return tuple(categorias)


def _base(dados: Mapping[str, Any], raio_padrao: float) -> Base:
    nome = str(dados.get("nome") or "base")
    raio = float(dados.get("raio_km") or raio_padrao)
    if dados.get("lat") is not None and dados.get("lon") is not None:
        lat, lon = float(dados["lat"]), float(dados["lon"])
        return Base(nome, (lat, lon), raio, f"{lat:.2f}, {lon:.2f}")
    municipio, uf = dados.get("municipio"), dados.get("uf")
    ponto = coordenadas(municipio, uf)
    if ponto is None:
        logger.warning("aderencia_base_sem_coordenadas", extra={"base": nome})
    return Base(nome, ponto, raio, f"{municipio}/{uf}")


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
    # Itens da comparação da análise mais nova: dicts com campo, situacao e exigido.
    itens: Sequence[Mapping[str, Any]] = ()
    desconto_mediano: Decimal | None = None
    casos_desconto: int = 0


@dataclass(frozen=True)
class PontoCriterio:
    criterio: str
    rotulo: str
    pontos: int
    maximo: int
    motivo: str
    fracao: float = field(repr=False, default=0.0)


@dataclass(frozen=True)
class Porta:
    chave: str  # me_epp | consorcio_vedado | so_consorcio
    rotulo: str
    motivo: str
    fora: bool


@dataclass(frozen=True)
class Aderencia:
    pontos: int
    criterios: list[PontoCriterio]
    portas: list[Porta]


def _itens(dados: DadosEdital, campo: str) -> list[Mapping[str, Any]]:
    return [i for i in dados.itens if i.get("campo") == campo]


def _acima_do_solo(dados: DadosEdital, p: Parametros) -> bool:
    return dados.valor is not None and p.valor_max is not None and dados.valor > p.valor_max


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
    if vedado:
        razoes = []
        if p.depende_de_consorcio:
            razoes.append("o perfil depende de consórcio")
        if sem_atestado:
            razoes.append("atestado exigido sem atestado próprio confirmado")
        if acima:
            razoes.append(
                f"valor acima do teto para ir sozinha ({_reais(p.valor_max or Decimal(0))})"
            )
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
        motivo = (
            "o perfil depende de consórcio"
            if p.depende_de_consorcio
            else f"valor acima do teto para ir sozinha ({_reais(p.valor_max or Decimal(0))})"
        )
        achadas.append(Porta("so_consorcio", "Só em consórcio", motivo, fora=False))
    return achadas


def _linha_servico(dados: DadosEdital, p: Parametros) -> tuple[float, str]:
    texto = sem_acento(dados.objeto)
    melhor: tuple[Categoria, str] | None = None
    for categoria in p.categorias:
        termo = next((t for t in categoria.termos if _casa_prefixo(texto, t)), None)
        if termo is not None and (melhor is None or categoria.fracao > melhor[0].fracao):
            melhor = (categoria, termo)
    if melhor is None:
        return p.fracao("linha_servico", "fracao_sem_linha"), "nenhuma linha do perfil no objeto"
    categoria, termo = melhor
    return categoria.fracao, f"{categoria.rotulo} (termo “{termo}”)"


def _habilitacao(
    dados: DadosEdital, p: Parametros, achadas: list[Porta], considerar_veredito: bool
) -> tuple[float, str]:
    h = "habilitacao"
    if not considerar_veredito:
        return p.fracao(h, "perfil_exemplo"), "perfil de exemplo: o veredito não conta"
    if any(a.fora for a in achadas):
        return 0.0, "porta fechada: " + "; ".join(a.rotulo for a in achadas if a.fora)
    if dados.veredito == "apto":
        if any(a.chave == "so_consorcio" for a in achadas):
            return p.fracao(h, "apto_em_consorcio"), "apto, mas só em consórcio"
        return p.fracao(h, "apto"), "apto pela análise do edital"
    if dados.veredito == "inapto":
        return p.fracao(h, "inapto"), "inapto pela análise do edital"
    if dados.veredito == "verificar":
        return p.fracao(h, "verificar"), "a análise pede para verificar exigências"
    return p.fracao(h, "sem_analise"), "edital ainda sem análise"


def _valor(dados: DadosEdital, p: Parametros) -> tuple[float, str]:
    v = "valor"
    if dados.valor is None:
        return p.fracao(v, "sem_valor"), "sem valor estimado (ou sigiloso)"
    valor = _reais(dados.valor)
    if p.valor_max is None and p.valor_min is None:
        return p.fracao(v, "sem_faixa"), f"{valor}; o perfil não tem faixa de valor"
    if p.valor_min is not None and dados.valor < p.valor_min:
        return p.fracao(v, "abaixo"), f"{valor}, abaixo do mínimo ({_reais(p.valor_min)})"
    if p.valor_max is None or dados.valor <= p.valor_max:
        return p.fracao(v, "na_faixa"), f"{valor}, na faixa preferida"
    if p.valor_consorcio_max is not None and dados.valor <= p.valor_consorcio_max:
        return p.fracao(v, "em_consorcio"), f"{valor}, acima do teto sozinha: faixa de consórcio"
    return p.fracao(v, "acima"), f"{valor}, acima da faixa do perfil"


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


def _cliente(dados: DadosEdital, p: Parametros) -> tuple[float, str]:
    tipo = tipo_de_cliente(dados.orgao_nome, p)
    secao = p.secoes.get("cliente", {})
    fracao = float(secao.get("fracoes", {}).get(tipo, 0))
    nome = _NOMES_TIPO.get(tipo, tipo)
    if p.tipos_cliente:
        if tipo in p.tipos_cliente:
            return float(secao.get("preferido", 1)), f"{nome}: tipo preferido do perfil"
        teto = float(secao.get("nao_preferido", fracao))
        return min(fracao, teto), f"{nome}: fora dos preferidos"
    return fracao, nome


def _prazo_meses(dados: DadosEdital) -> float | None:
    for item in _itens(dados, "prazo_execucao_dias"):
        achado = re.search(r"\d+(?:[.,]\d+)?", str(item.get("exigido") or ""))
        if achado:
            return float(achado.group().replace(",", ".")) / 30
    achado = re.search(r"(\d{1,3})\s*(?:\([a-z ]+\)\s*)?meses", sem_acento(dados.objeto))
    return float(achado.group(1)) if achado else None


def _duracao(dados: DadosEdital, p: Parametros) -> tuple[float, str]:
    d = p.secoes.get("duracao", {})
    meses = _prazo_meses(dados)
    if meses is not None:
        texto = f"{meses:.0f} meses"
        if meses >= float(d.get("meses_longo", 12)):
            return float(d.get("longo", 1)), f"{texto}: contrato longo"
        return float(d.get("curto", 0.4)), f"{texto}: contrato curto"
    texto = sem_acento(dados.objeto)
    termo = next((t for t in d.get("termos_continuado", []) if _casa_prefixo(texto, t)), None)
    if termo is not None:
        return float(d.get("longo", 1)), f"serviço continuado ou registro de preços (“{termo}”)"
    return float(d.get("sem_prazo", 0.6)), "prazo não informado"


def _geografia(dados: DadosEdital, p: Parametros) -> tuple[float, str]:
    g = p.secoes.get("geografia", {})
    bases = [b for b in p.bases if b.coordenadas is not None]
    if not bases:
        return float(g.get("sem_bases", 0.5)), "o perfil não tem bases com localização"
    ponto = coordenadas(dados.municipio, dados.uf)
    if ponto is None:
        ufs_bases = {b.origem.rsplit("/", 1)[-1] for b in bases}
        if dados.uf and dados.uf in ufs_bases:
            fracao = float(g.get("sem_municipio_mesma_uf", 0.5))
            return fracao, "município não localizado; UF de uma base"
        return float(g.get("sem_municipio", 0.3)), "município não localizado"
    fator = float(g.get("fator_rodoviario", 1.0))
    medidas = [(distancia_km(ponto, b.coordenadas) * fator, b) for b in bases if b.coordenadas]
    km, base = min(medidas, key=lambda m: m[0] / m[1].raio_km)
    texto = f"~{km:.0f} km da base {base.nome} (raio {base.raio_km:.0f} km)"
    if km <= base.raio_km:
        return float(g.get("no_raio", 1)), texto
    if km <= 2 * base.raio_km:
        return float(g.get("ate_o_dobro", 0.5)), f"{texto}: até o dobro do raio"
    meses = _prazo_meses(dados)
    grande = _decimal(g.get("valor_grande"))
    if (
        grande is not None
        and dados.valor is not None
        and dados.valor >= grande
        and meses is not None
        and meses >= float(g.get("meses_grande", 24))
    ):
        return float(g.get("longe_grande", 0.6)), f"{texto}: longe, mas contrato grande e longo"
    return float(g.get("longe", 0.2)), f"{texto}: longe"


def _concorrencia(dados: DadosEdital, p: Parametros) -> tuple[float, str]:
    c = p.secoes.get("concorrencia", {})
    if dados.desconto_mediano is None or dados.casos_desconto < int(c.get("minimo_casos", 3)):
        return float(c.get("sem_historico", 0.6)), "sem histórico de desconto do órgão"
    desconto = float(dados.desconto_mediano)
    texto = f"desconto mediano do órgão {desconto:.0%} em {dados.casos_desconto} contratações"
    if desconto < float(c.get("desconto_baixo", 0.10)):
        return float(c.get("baixo", 1)), texto
    if desconto <= float(c.get("desconto_alto", 0.25)):
        return float(c.get("medio", 0.6)), texto
    return float(c.get("alto", 0.2)), f"{texto}: disputa acirrada"


def pontuar(dados: DadosEdital, p: Parametros, considerar_veredito: bool = True) -> Aderencia:
    """Nota 0-100, a quebra por critério (pontos, máximo e motivo) e as portas."""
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
    criterios = []
    soma = 0.0
    for criterio in CRITERIOS_ADERENCIA:
        peso = p.pesos[criterio]
        if peso <= 0:
            continue
        fracao, motivo = calculos[criterio]
        fracao = min(1.0, max(0.0, fracao))
        soma += peso * fracao
        criterios.append(
            PontoCriterio(
                criterio,
                ROTULOS_CRITERIO[criterio],
                round(peso * fracao),
                round(peso),
                motivo,
                fracao,
            )
        )
    total = round(100 * soma / sum(p.pesos.values()))
    return Aderencia(total, criterios, achadas)


# --- banco -----------------------------------------------------------------------------------

_PEDACO = 500


@dataclass(frozen=True)
class _Extra:
    orgao_cnpj: str | None
    itens: list[dict[str, Any]]


def _extras(
    sessao: Session, chaves: Sequence[tuple[str, str]], modelo: str | None
) -> dict[tuple[str, str], _Extra]:
    """CNPJ do órgão e itens (me_epp, consórcio, atestados, prazo) da análise mais nova."""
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
            select(_ANALISE.c.fonte, _ANALISE.c.id_na_fonte, _ANALISE.c.comparacao)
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
        for fonte, id_na_fonte, comparacao in sessao.execute(ultimas):
            itens = (comparacao or {}).get("itens") or []
            uteis = [
                {k: i.get(k) for k in ("campo", "situacao", "exigido")}
                for i in itens
                if isinstance(i, dict) and i.get("campo") in _CAMPOS_COMPARACAO
            ]
            atual = extras.get((fonte, id_na_fonte))
            extras[(fonte, id_na_fonte)] = _Extra(atual.orgao_cnpj if atual else None, uteis)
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


def aderencias(
    sessao: Session,
    editais: Sequence[EditalResumo],
    criterios: Criterios,
    agora: datetime,
    parametros: Parametros,
    modelo_analise: str | None = None,
    considerar_veredito: bool = True,
) -> dict[tuple[str, str], Aderencia]:
    """A aderência de cada edital, calculada na leitura (duas consultas por pedaço de 500)."""
    chaves = [(e.fonte, e.id_na_fonte) for e in editais]
    extras = _extras(sessao, chaves, modelo_analise)
    descontos = descontos_por_orgao(
        sessao, criterios, agora, (x.orgao_cnpj for x in extras.values() if x.orgao_cnpj)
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
            itens=extra.itens,
            desconto_mediano=None if desconto is None else desconto[0],
            casos_desconto=0 if desconto is None else desconto[1],
        )
        resultado[(edital.fonte, edital.id_na_fonte)] = pontuar(
            dados, parametros, considerar_veredito
        )
    return resultado


def ordenar_por_aderencia[T: EditalResumo](
    editais: Sequence[T], notas: Mapping[tuple[str, str], Aderencia]
) -> list[T]:
    """Da maior nota para a menor; o empate mantém a ordem que veio (a da prioridade)."""

    def nota(edital: T) -> int:
        aderencia = notas.get((edital.fonte, edital.id_na_fonte))
        return -1 if aderencia is None else aderencia.pontos

    return sorted(editais, key=nota, reverse=True)
