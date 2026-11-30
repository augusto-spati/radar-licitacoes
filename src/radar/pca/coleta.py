"""O que entra do PCA: filtro dos itens, órgãos a consultar e gravação idempotente."""

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, cast

from sqlalchemy import CursorResult, and_, delete, false, func, or_, select, tuple_
from sqlalchemy.dialects.postgresql import aggregate_order_by, distinct_on, insert
from sqlalchemy.orm import Session

from radar.editais import Criterios
from radar.editais.filtro import _casamentos
from radar.editais.modelos import Edital, Fonte
from radar.pca.modelos import PcaBusca, PcaItem

logger = logging.getLogger(__name__)

# Classificação superior do catálogo de serviços (CPC) que entra sem termo: só a 941 (esgoto).
# A 943 ("Serviços de saneamento e serviços similares") é limpeza urbana, varrição e desinfecção;
# a 1190 ("Serviços de Água e Esgoto"), na amostra real, é a conta paga à concessionária. As
# classes de construção (541 a 546) misturam rede com pavimentação e reforma: só pelo termo ou
# num órgão de água. Conferido em 1.182 itens de 8 órgãos (29/11/2026): 941 não apareceu.
CODIGOS_CLASSIFICACAO = frozenset({"941"})
# Duas leituras seguidas sem plano (204) apagam os itens; uma só pode ser o PNCP oscilando.
VAZIAS_PARA_APAGAR = 2


def normalizar(texto: str | None) -> str:
    """Minúsculas, sem acento e com espaços simples: o casamento de termos é por substring."""
    if not texto:
        return ""
    decomposto = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return " ".join(sem_acento.casefold().split())


# Autarquia de água e esgoto: sigla própria ou "Serviço/Departamento/Superintendência ... de
# Água(s)/Saneamento". Nunca o nome de município ("Município de Águas de Lindóia"), nem siglas
# genéricas (SAS, SAMA, SAE).
_SIGLA_AGUA = re.compile(r"\b(saae|semae|dae|daae)\b")
_NOME_AGUA = re.compile(
    r"\b(servicos?|departamento|superintendencia|autarquia)\b"
    r"[\w ,]{0,40}?\bde (aguas?|saneamento)\b"
)
_NAO_AUTARQUIA = ("municipio ", "prefeitura", "camara ", "estado ", "secretaria ")


def orgao_de_agua(nome: str | None) -> bool:
    texto = normalizar(nome)
    if not texto or texto.startswith(_NAO_AUTARQUIA):
        return False
    return bool(_SIGLA_AGUA.search(texto) or _NOME_AGUA.search(texto))


def _tem_palavra(texto: str, termos: list[str]) -> bool:
    """Algum termo aparece no começo de palavra ("gas" casa "gás", não "gastos")."""
    return any(re.search(rf"\b{re.escape(normalizar(t))}\b", texto) for t in termos)


def termos_do_texto(texto: str, criterios: Criterios) -> dict[str, set[str]]:
    """Termos de cada linha que aparecem no texto (já normalizado); só as linhas que casam.

    Termos soltos bastam; os das `regras` do filtro só contam com o contexto da regra (ou o
    padrão; vazio = sem contexto) e sem termo de fora, como no filtro da lista. Nada casa com
    termo de `contexto_fora` (água mineral)."""
    if _tem_palavra(texto, criterios.contexto_fora):
        return {}
    achados: dict[str, set[str]] = {}
    for linha, termos in criterios.linhas.items():
        casados = {normalizar(t) for t in termos if normalizar(t) in texto}
        if casados:
            achados[linha] = casados
    for regra in criterios.regras:
        contexto = criterios.contexto if regra.contexto is None else regra.contexto
        if contexto and not _tem_palavra(texto, contexto):
            continue
        if _tem_palavra(texto, regra.fora):
            continue
        casados = {normalizar(t) for t in regra.termos if normalizar(t) in texto}
        if casados:
            achados.setdefault(regra.linha, set()).update(casados)
    return achados


def linhas_do_texto(texto: str, criterios: Criterios) -> list[str]:
    return list(termos_do_texto(texto, criterios))


@dataclass(frozen=True)
class Orgao:
    """Órgão-alvo. `uf`/`municipio` valem para o órgão inteiro (nulos se ele tem editais em
    mais de um lugar, ou é federal); `unidades` dá o lugar de cada unidade conhecida."""

    cnpj: str
    nome: str
    uf: str | None
    municipio: str | None
    unidades: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)
    # Quantos sequenciais pedir (indício: leitura anterior ou mais de uma unidade).
    sequenciais: int = 1

    def lugar(self, codigo_unidade: str | None) -> tuple[str | None, str | None]:
        if codigo_unidade is not None and codigo_unidade in self.unidades:
            return self.unidades[codigo_unidade]
        return self.uf, self.municipio


@dataclass(frozen=True)
class ItemPca:
    sequencial: int
    numero_item: int
    codigo_unidade: str | None
    unidade_nome: str | None
    descricao: str | None
    categoria: str | None
    classificacao: str | None
    valor_estimado: Decimal | None
    data_desejada: date | None
    data_inclusao: datetime | None
    data_atualizacao: datetime | None
    linhas: list[str]
    motivo: str


def _decimal(valor: Any) -> Decimal | None:
    if valor is None or isinstance(valor, bool):
        return None
    try:
        return Decimal(str(valor))
    except InvalidOperation:
        return None


def _data(valor: Any) -> date | None:
    try:
        return date.fromisoformat(str(valor)[:10]) if valor else None
    except ValueError:
        return None


def _momento(valor: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(valor)) if valor else None
    except ValueError:
        return None


def _texto(valor: Any) -> str | None:
    texto = " ".join(str(valor).split()) if valor is not None else ""
    return texto or None


def interpretar_item(
    bruto: dict[str, Any], sequencial: int, orgao_nome: str, criterios: Criterios
) -> ItemPca | None:
    """O item, se interessa às linhas de serviço; None para o resto (e para material).

    Entra por: termo de uma linha na descrição, classificação ou PDM (`termo`); classificação
    superior da lista fechada `CODIGOS_CLASSIFICACAO` (`classificacao`); ou, num órgão de água
    e esgoto, item de engenharia ou obra (`orgao_agua`), porque muitos PCAs vêm sem descrição.
    """
    numero = bruto.get("numeroItem")
    if not isinstance(numero, int) or isinstance(numero, bool):
        return None
    categoria = _texto(bruto.get("categoriaItemPcaNome"))
    categoria_n = normalizar(categoria)
    if categoria_n == "material":  # a FR vende serviço: compra de hidrômetro não é edital dela
        return None
    descricao = _texto(bruto.get("descricao") or bruto.get("descricaoItem"))
    classificacao = _texto(bruto.get("classificacaoSuperiorNome"))
    codigo = _texto(bruto.get("classificacaoSuperiorCodigo"))
    texto = normalizar(
        " ".join(filter(None, [descricao, classificacao, bruto.get("pdmDescricao")]))
    )
    linhas = linhas_do_texto(texto, criterios)
    if linhas:
        motivo = "termo"
    elif codigo in CODIGOS_CLASSIFICACAO:
        motivo = "classificacao"
    elif orgao_de_agua(orgao_nome) and ("engenharia" in categoria_n or "obra" in categoria_n):
        motivo = "orgao_agua"
    else:
        return None
    unidade = bruto.get("codigoUnidade")
    return ItemPca(
        sequencial=sequencial,
        numero_item=numero,
        codigo_unidade=None if unidade is None else str(unidade),
        unidade_nome=_texto(bruto.get("nomeUnidade")),
        descricao=descricao,
        categoria=categoria,
        classificacao=classificacao,
        valor_estimado=_decimal(bruto.get("valorTotal")),
        data_desejada=_data(bruto.get("dataDesejada")),
        data_inclusao=_momento(bruto.get("dataInclusao")),
        data_atualizacao=_momento(bruto.get("dataAtualizacao")),
        linhas=linhas,
        motivo=motivo,
    )


def _unico(valores: list[str | None] | None) -> str | None:
    distintos = {v for v in valores or [] if v}
    return distintos.pop() if len(distintos) == 1 else None


def alvos_pca(sessao: Session, criterios: Criterios, ano: int, limite: int) -> list[Orgao]:
    """Órgãos do PNCP com edital nas UFs do filtro que publicam as linhas ou são de água.

    Nome: o do edital mais recente. UF e município do órgão: só quando todos os editais dele
    são de um lugar e ele não é federal; o de cada unidade vem de `unidades`. Primeiro os nunca
    lidos naquele ano, depois os lidos há mais tempo; dentro disso, os de água e os com mais
    editais das linhas.
    """
    na_regiao = Edital.uf.in_(criterios.ufs)
    casa = or_(*_casamentos(criterios)) if criterios.linhas else false()
    esfera = Edital.bruto["orgaoEntidade"]["esferaId"].astext
    por_orgao = (
        select(
            Edital.orgao_cnpj,
            func.array_agg(
                aggregate_order_by(Edital.orgao_nome, Edital.data_publicacao.desc().nulls_last())
            )[1],
            func.count().filter(and_(casa, na_regiao)),
            func.bool_or(na_regiao),
            func.array_agg(Edital.uf.distinct()),
            func.array_agg(Edital.municipio.distinct()),
            func.bool_or(esfera == "F"),
        )
        .where(Edital.fonte == Fonte.pncp.value)
        .where(Edital.orgao_cnpj.isnot(None))
        .group_by(Edital.orgao_cnpj)
    )
    buscas = {
        cnpj: (buscado, sequenciais)
        for cnpj, buscado, sequenciais in sessao.execute(
            select(PcaBusca.orgao_cnpj, PcaBusca.buscado_em, PcaBusca.sequenciais).where(
                PcaBusca.ano == ano
            )
        ).all()
    }
    candidatos: list[tuple[tuple[Any, ...], Orgao]] = []
    for cnpj, nome, n_casa, regiao, ufs, municipios, federal in sessao.execute(por_orgao):
        if cnpj is None or not regiao:
            continue
        agua = orgao_de_agua(nome)
        if not (n_casa or agua):
            continue
        uf = None if federal else _unico(ufs)
        municipio = _unico(municipios) if uf is not None else None
        buscado, sequenciais = buscas.get(cnpj, (None, 1))
        chave = (
            buscado is not None,
            buscado.timestamp() if buscado is not None else 0.0,
            not agua,
            -n_casa,
            cnpj,
        )
        candidatos.append((chave, Orgao(cnpj, nome or "", uf, municipio, {}, sequenciais)))
    candidatos.sort(key=lambda par: par[0])
    escolhidos = [orgao for _chave, orgao in candidatos[:limite]]
    unidades = _unidades(sessao, [o.cnpj for o in escolhidos])
    return [
        Orgao(
            o.cnpj,
            o.nome,
            o.uf,
            o.municipio,
            unidades.get(o.cnpj, {}),
            max(o.sequenciais, 2 if len(unidades.get(o.cnpj, {})) > 1 else 1),
        )
        for o in escolhidos
    ]


def _unidades(
    sessao: Session, cnpjs: list[str]
) -> dict[str, dict[str, tuple[str | None, str | None]]]:
    """UF e município de cada unidade dos órgãos, pelo edital mais recente dela."""
    if not cnpjs:
        return {}
    codigo = Edital.bruto["unidadeOrgao"]["codigoUnidade"].astext
    consulta = (
        select(Edital.orgao_cnpj, codigo, Edital.uf, Edital.municipio)
        .where(Edital.fonte == Fonte.pncp.value)
        .where(Edital.orgao_cnpj.in_(cnpjs))
        .where(codigo.isnot(None))
        .ext(distinct_on(Edital.orgao_cnpj, codigo))
        .order_by(Edital.orgao_cnpj, codigo, Edital.data_publicacao.desc().nulls_last())
    )
    unidades: dict[str, dict[str, tuple[str | None, str | None]]] = {}
    for cnpj, unidade, uf, municipio in sessao.execute(consulta):
        if cnpj is not None and unidade is not None:
            unidades.setdefault(cnpj, {})[unidade] = (uf, municipio)
    return unidades


@dataclass(frozen=True)
class ResumoGravacao:
    gravados: int
    removidos: int


def _gravar_busca(
    sessao: Session,
    orgao: Orgao,
    ano: int,
    planos: dict[int, list[dict[str, Any]]],
    relevantes: int,
    vazias: int,
    agora: datetime,
) -> None:
    busca = insert(PcaBusca).values(
        orgao_cnpj=orgao.cnpj,
        ano=ano,
        buscado_em=agora,
        sequenciais=max(len(planos), 1),
        itens_lidos=sum(len(b) for b in planos.values()),
        itens_relevantes=relevantes,
        vazias_seguidas=vazias,
    )
    colunas = (
        "buscado_em",
        "sequenciais",
        "itens_lidos",
        "itens_relevantes",
        "vazias_seguidas",
    )
    sessao.execute(
        busca.on_conflict_do_update(
            index_elements=["orgao_cnpj", "ano"], set_={c: busca.excluded[c] for c in colunas}
        )
    )


def gravar_pca(
    sessao: Session,
    orgao: Orgao,
    ano: int,
    planos: dict[int, list[dict[str, Any]]],
    criterios: Criterios,
    agora: datetime,
) -> ResumoGravacao:
    """Upsert dos itens relevantes do órgão no ano; some o que saiu do plano. Idempotente.

    Sem plano nenhum (204), só apaga na `VAZIAS_PARA_APAGAR`-ésima leitura seguida assim.
    O casamento com edital e o `primeiro_visto_em` não mudam no upsert.
    """
    base = delete(PcaItem).where(PcaItem.orgao_cnpj == orgao.cnpj, PcaItem.ano == ano)
    if not planos:
        anterior = sessao.get(PcaBusca, (orgao.cnpj, ano))
        vazias = (anterior.vazias_seguidas if anterior else 0) + 1
        removidos = 0
        if vazias >= VAZIAS_PARA_APAGAR:
            removidos = cast(CursorResult[Any], sessao.execute(base)).rowcount or 0
        else:
            logger.warning("pca_sumiu", extra={"orgao_cnpj": orgao.cnpj, "ano": ano})
        _gravar_busca(sessao, orgao, ano, planos, 0, vazias, agora)
        return ResumoGravacao(gravados=0, removidos=removidos)
    itens = [
        item
        for sequencial, brutos in planos.items()
        for bruto in brutos
        if (item := interpretar_item(bruto, sequencial, orgao.nome, criterios)) is not None
    ]
    chaves = [(i.sequencial, i.numero_item) for i in itens]
    sobra = base
    if chaves:
        sobra = sobra.where(tuple_(PcaItem.sequencial, PcaItem.numero_item).not_in(chaves))
    removidos = cast(CursorResult[Any], sessao.execute(sobra)).rowcount or 0
    if itens:
        valores = []
        for i in itens:
            uf, municipio = orgao.lugar(i.codigo_unidade)
            valores.append(
                {
                    "orgao_cnpj": orgao.cnpj,
                    "ano": ano,
                    "sequencial": i.sequencial,
                    "numero_item": i.numero_item,
                    "orgao_nome": orgao.nome,
                    "codigo_unidade": i.codigo_unidade,
                    "unidade_nome": i.unidade_nome,
                    "uf": uf,
                    "municipio": municipio,
                    "descricao": i.descricao,
                    "categoria": i.categoria,
                    "classificacao": i.classificacao,
                    "valor_estimado": i.valor_estimado,
                    "data_desejada": i.data_desejada,
                    "data_inclusao": i.data_inclusao,
                    "data_atualizacao": i.data_atualizacao,
                    "linhas": i.linhas,
                    "motivo": i.motivo,
                    "visto_em": agora,
                }
            )
        comando = insert(PcaItem).values(valores)
        fixos = {"orgao_cnpj", "ano", "sequencial", "numero_item"}
        comando = comando.on_conflict_do_update(
            index_elements=sorted(fixos),
            set_={c: comando.excluded[c] for c in valores[0] if c not in fixos},
        )
        sessao.execute(comando)
    _gravar_busca(sessao, orgao, ano, planos, len(itens), 0, agora)
    return ResumoGravacao(gravados=len(itens), removidos=removidos)
