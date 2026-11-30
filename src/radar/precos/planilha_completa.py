"""A planilha orçamentária inteira do edital (`planilha_linha`) e a tabela de custos dela.

`preco_item` só recebe as linhas dos serviços-padrão (as que entram nas medianas); aqui ficam
todas as linhas lidas, na ordem do documento, com o código de referência como veio (SINAPI,
SICRO, SABESP, próprio) para o casamento futuro com a tabela da referência.

Tabela de custos (`planilha_do_edital`):
- Curva ABC por valor: linhas do maior total para o menor (empate pela ordem da planilha); a
  classe sai do acumulado ANTES da linha: abaixo de 80% é A, abaixo de 95% é B, o resto C. A
  linha que cruza os 80% é A (a classe A cobre pelo menos 80% do valor).
- Total da planilha (soma das linhas) contra o valor estimado do edital: razão e se confere
  (±2%, a mesma folga da IA da 7b.2). Planilha de um lote só de um edital maior não confere,
  e isso é informação, não erro.
- BDI: só o que a planilha declara por linha (o `%` da linha ou com ÷ sem − 1, plausível);
  os valores distintos com quantas linhas cada, do mais comum para o menos.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from radar.precos.modelos import MetodoPlanilha, PlanilhaEdital, PlanilhaLinha, PlanilhaLinhaNova
from radar.precos.planilha_leitura import LinhaPlanilha, coerente
from radar.precos.planilhas import bdi_da_linha, classificar_linha
from radar.precos.servicos import Servico

Classe = Literal["A", "B", "C"]
LIMITE_A = Decimal("0.80")
LIMITE_B = Decimal("0.95")
# Total da planilha "confere" com o estimado do edital a ±2%.
FOLGA_ESTIMADO = Decimal("0.02")
POR_PAGINA = 500
_FRACAO = Decimal("0.0001")


def linhas_completas(
    objeto: str, linhas: Sequence[LinhaPlanilha], servicos: tuple[Servico, ...] | None = None
) -> list[PlanilhaLinhaNova]:
    """Todas as linhas lidas, na ordem, com o serviço-padrão quando a linha tem um."""
    novas: list[PlanilhaLinhaNova] = []
    for ordem, linha in enumerate(linhas, start=1):
        classificacao = classificar_linha(objeto, linha, servicos)
        novas.append(
            PlanilhaLinhaNova(
                ordem=ordem,
                item=linha.item,
                codigo_referencia=linha.codigo,
                fonte_referencia=linha.fonte.upper() if linha.fonte else None,
                data_base=linha.data_base,
                secao=linha.secao,
                descricao=linha.descricao,
                unidade=linha.unidade,
                quantidade=linha.quantidade,
                preco_sem_bdi=linha.preco_sem_bdi,
                preco_unitario=linha.preco_com_bdi,
                preco_total=linha.total,
                bdi=bdi_da_linha(linha),
                conferida=coerente(linha.quantidade, linha.preco_com_bdi, linha.total),
                servico=None if classificacao is None else classificacao.servico,
                pagina=linha.pagina,
            )
        )
    return novas


def gravar_linhas(
    sessao: Session,
    id_pncp: str,
    *,
    documento: str,
    sha256: str,
    metodo: MetodoPlanilha,
    linhas: Sequence[PlanilhaLinhaNova],
) -> int:
    """Troca a planilha inteira do edital pelas `linhas` (sem commit). Idempotente."""
    sessao.execute(delete(PlanilhaLinha).where(PlanilhaLinha.id_pncp == id_pncp))
    sessao.add_all(
        PlanilhaLinha(
            id_pncp=id_pncp,
            documento=documento,
            sha256=sha256,
            metodo=metodo,
            ordem=linha.ordem,
            item=linha.item,
            codigo_referencia=linha.codigo_referencia,
            fonte_referencia=linha.fonte_referencia,
            data_base=linha.data_base,
            secao=linha.secao,
            descricao=linha.descricao,
            unidade=linha.unidade,
            quantidade=linha.quantidade,
            preco_sem_bdi=linha.preco_sem_bdi,
            preco_unitario=linha.preco_unitario,
            preco_total=linha.preco_total,
            bdi=linha.bdi,
            conferida=linha.conferida,
            servico=linha.servico,
            pagina=linha.pagina,
        )
        for linha in linhas
    )
    sessao.flush()
    return len(linhas)


@dataclass(frozen=True)
class LinhaABC:
    linha: PlanilhaLinha
    # Fração do total da planilha (0,2481) e acumulado na ordem da curva, até esta linha.
    percentual: Decimal
    acumulado: Decimal
    classe: Classe


@dataclass(frozen=True)
class ResumoClasse:
    classe: Classe
    linhas: int
    valor: Decimal
    percentual: Decimal


def curva_abc(linhas: Sequence[PlanilhaLinha]) -> list[LinhaABC]:
    """Linhas na ordem da curva (maior total primeiro), com %, acumulado e classe."""
    ordenadas = sorted(linhas, key=lambda li: (-li.preco_total, li.ordem))
    total = sum((li.preco_total for li in ordenadas), Decimal(0))
    curva: list[LinhaABC] = []
    acumulado = Decimal(0)
    for linha in ordenadas:
        antes = acumulado
        percentual = linha.preco_total / total if total > 0 else Decimal(0)
        acumulado = antes + percentual
        classe: Classe = "A" if antes < LIMITE_A else "B" if antes < LIMITE_B else "C"
        if total <= 0:
            classe = "C"
        curva.append(
            LinhaABC(
                linha=linha,
                percentual=percentual.quantize(_FRACAO),
                acumulado=min(acumulado, Decimal(1)).quantize(_FRACAO),
                classe=classe,
            )
        )
    return curva


def resumo_abc(curva: Sequence[LinhaABC]) -> list[ResumoClasse]:
    total = sum((c.linha.preco_total for c in curva), Decimal(0))
    resumo: list[ResumoClasse] = []
    for classe in ("A", "B", "C"):
        da_classe = [c for c in curva if c.classe == classe]
        valor = sum((c.linha.preco_total for c in da_classe), Decimal(0))
        percentual = (valor / total).quantize(_FRACAO) if total > 0 else Decimal(0)
        resumo.append(ResumoClasse(classe, len(da_classe), valor, percentual))
    return resumo


def bdis_declarados(linhas: Sequence[PlanilhaLinha]) -> list[tuple[Decimal, int]]:
    """(BDI, linhas) dos BDIs que a planilha declara, do mais comum para o menos."""
    contagem = Counter(li.bdi.quantize(_FRACAO) for li in linhas if li.bdi is not None)
    return sorted(contagem.items(), key=lambda par: (-par[1], par[0]))


@dataclass(frozen=True)
class TabelaCustos:
    id_pncp: str
    # Estado da 7b.2 (`planilha_edital.status`); None quando o edital nunca foi processado.
    status: str | None
    documento: str | None
    metodo: str | None
    total_linhas: int
    linhas_conferidas: int
    linhas_com_servico: int
    total_planilha: Decimal
    valor_estimado: Decimal | None
    # total ÷ estimado; None sem estimado (ou estimado zero).
    razao_estimado: Decimal | None
    confere_estimado: bool | None
    abc: list[ResumoClasse]
    bdis: list[tuple[Decimal, int]]
    pagina: int
    paginas: int
    por_pagina: int
    # A página pedida, na ordem da curva ABC.
    linhas: list[LinhaABC]


def planilha_do_edital(
    sessao: Session,
    id_pncp: str,
    valor_estimado: Decimal | None,
    pagina: int = 1,
    por_pagina: int = POR_PAGINA,
) -> TabelaCustos:
    """A tabela de custos do edital; sem linhas gravadas, vem vazia (com o estado, se houver).

    ABC, totais e BDI são da planilha inteira; só `linhas` é paginado.
    """
    estado = sessao.get(PlanilhaEdital, id_pncp)
    linhas = list(sessao.scalars(select(PlanilhaLinha).where(PlanilhaLinha.id_pncp == id_pncp)))
    curva = curva_abc(linhas)
    total = sum((li.preco_total for li in linhas), Decimal(0))
    razao = (
        (total / valor_estimado).quantize(_FRACAO)
        if valor_estimado is not None and valor_estimado > 0 and linhas
        else None
    )
    paginas = max(1, -(-len(curva) // por_pagina))
    inicio = (pagina - 1) * por_pagina
    return TabelaCustos(
        id_pncp=id_pncp,
        status=None if estado is None else estado.status,
        documento=linhas[0].documento if linhas else None if estado is None else estado.documento,
        metodo=linhas[0].metodo if linhas else None,
        total_linhas=len(linhas),
        linhas_conferidas=sum(1 for li in linhas if li.conferida),
        linhas_com_servico=sum(1 for li in linhas if li.servico is not None),
        total_planilha=total,
        valor_estimado=valor_estimado,
        razao_estimado=razao,
        confere_estimado=None if razao is None else abs(razao - 1) <= FOLGA_ESTIMADO,
        abc=resumo_abc(curva),
        bdis=bdis_declarados(linhas),
        pagina=pagina,
        paginas=paginas,
        por_pagina=por_pagina,
        linhas=curva[inicio : inicio + por_pagina],
    )


# Estados da 7b.2 com planilha lida (na republicada, as linhas de `preco_item` foram para o
# edital mais novo, mas a planilha continua sendo a deste edital).
STATUS_COM_PLANILHA = ("extraida", "republicada")


def planilhas_para_regravar(
    sessao: Session, id_pncp: str | None, todas: bool, limite: int
) -> list[str]:
    """Editais com planilha lida pela 7b.2, do processado há mais tempo ao mais recente.

    Sem `todas` (e sem `id_pncp`), só os que ainda não têm linhas em `planilha_linha`.
    """
    consulta = select(PlanilhaEdital.id_pncp).where(PlanilhaEdital.status.in_(STATUS_COM_PLANILHA))
    if id_pncp is not None:
        consulta = consulta.where(PlanilhaEdital.id_pncp == id_pncp)
    elif not todas:
        consulta = consulta.where(
            PlanilhaEdital.id_pncp.not_in(select(PlanilhaLinha.id_pncp).distinct())
        )
    consulta = consulta.order_by(PlanilhaEdital.processada_em, PlanilhaEdital.id_pncp)
    return list(sessao.scalars(consulta.limit(limite)).all())
