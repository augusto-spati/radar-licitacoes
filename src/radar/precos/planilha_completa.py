"""A planilha orçamentária inteira do edital (`planilha_linha`) e a tabela de custos dela.

`preco_item` só recebe as linhas dos serviços-padrão (as que entram nas medianas); aqui ficam
todas as linhas lidas, na ordem do documento, com o código de referência como veio (SINAPI,
SICRO, SABESP, próprio) para o casamento futuro com a tabela da referência.

Tipo da linha (`tipo_das_linhas`): só `item` entra em somas, curva ABC e BDI. Fica fora (e
gravada, com `e_agrupadora`) a etapa cujo item tem filhos na planilha ("2" com "2.1"; quando
traz "VB 1,00" e o total da etapa, contaria em dobro), a linha sem conta que feche, a linha
do valor do BDI ("BDI 25% VB 1,00 3.750,00") e o total ou subtotal lido como linha.

Tabela de custos (`planilha_do_edital`):
- Curva ABC por valor: itens do maior total para o menor (empate pela ordem da planilha); a
  classe sai do acumulado ANTES da linha: abaixo de 80% é A, abaixo de 95% é B, o resto C. A
  linha que cruza os 80% é A (a classe A cobre pelo menos 80% do valor).
- Soma dos itens contra o total que o documento declara ("TOTAL GERAL"): `soma_confere` a ±1%
  (nulo sem total declarado). É o que pega linha contada em dobro ou faltando.
- BDI: o que as linhas declaram (o `%` da linha ou com ÷ sem − 1, plausível), com quantas
  linhas cada. Sem BDI nas linhas, o BDI que o documento cita só é "fora das linhas" com
  evidência: há total declarado, a soma sozinha não bate com ele e soma × (1 + BDI) bate
  (±1%); aí o total com BDI é soma × (1 + BDI). Sem a conferência, o BDI citado (cabeçalho
  "PREÇOS COM BDI DE 25%", cláusula do edital) é só dica (`bdi_citado`) e nada muda.
  `bdi_nos_precos` diz o que se sabe: `sim` (as linhas declaram), `nao` (fora das linhas) ou
  `desconhecido`; a tela não afirma "preço com BDI" sem evidência.
- Total com BDI contra o valor estimado do edital: razão e se confere (±2%). Acima de 1 sugere
  linha em dobro; abaixo, um lote só ou BDI fora das linhas.
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Literal

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from radar.precos.modelos import (
    MetodoPlanilha,
    PlanilhaEdital,
    PlanilhaLinha,
    PlanilhaLinhaNova,
    PlanilhaResumo,
    TipoLinha,
)
from radar.precos.planilha_leitura import LinhaPlanilha, coerente
from radar.precos.planilhas import bdi_da_linha, classificar_linha
from radar.precos.servicos import Servico, sem_acento

Classe = Literal["A", "B", "C"]
BdiNosPrecos = Literal["sim", "nao", "desconhecido"]
LIMITE_A = Decimal("0.80")
LIMITE_B = Decimal("0.95")
# Total da planilha "confere" com o estimado do edital a ±2%; a soma com o total declarado
# no documento, a ±1%.
FOLGA_ESTIMADO = Decimal("0.02")
FOLGA_DECLARADO = Decimal("0.01")
POR_PAGINA = 500
_FRACAO = Decimal("0.0001")
_CENTAVO = Decimal("0.01")
_DESCRICAO_BDI = re.compile(r"^(?:valor\s+do\s+)?(?:taxa\s+de\s+)?(?:b\.?\s?d\.?\s?i\b|bonifica)")
_DESCRICAO_TOTAL = re.compile(r"^(?:sub-?\s?total|total|valor\s+total)\b")


def conta_ao_centavo(quantidade: Decimal, unitario: Decimal, total: Decimal) -> bool:
    """round(quantidade × unitário, 2) = total, exato (arredondando para cima ou par)."""
    produto = quantidade * unitario
    return total in (
        produto.quantize(_CENTAVO, ROUND_HALF_UP),
        produto.quantize(_CENTAVO, ROUND_HALF_EVEN),
    )


def tipo_das_linhas(linhas: Sequence[LinhaPlanilha]) -> list[TipoLinha]:
    """O papel de cada linha (ver docstring do módulo), na mesma ordem."""
    # Pai só agrupa filhos da mesma seção (lote): o item "1" do lote 1 não é pai do "1.1" do
    # lote 2.
    itens = {(li.secao, li.item) for li in linhas if li.item}
    pais = {
        (secao, pai)
        for secao, pai in itens
        if any(
            s == secao and outro != pai and outro.startswith(f"{pai}.") for s, outro in itens
        )
    }
    tipos: list[TipoLinha] = []
    for linha in linhas:
        descricao = sem_acento(linha.descricao)
        if _DESCRICAO_BDI.match(descricao):
            tipos.append("bdi")
        elif _DESCRICAO_TOTAL.match(descricao):
            tipos.append("total")
        elif (linha.item is not None and (linha.secao, linha.item) in pais) or not coerente(
            linha.quantidade, linha.preco_com_bdi, linha.total
        ):
            tipos.append("agrupadora")
        else:
            tipos.append("item")
    return tipos


def linhas_completas(
    objeto: str, linhas: Sequence[LinhaPlanilha], servicos: tuple[Servico, ...] | None = None
) -> list[PlanilhaLinhaNova]:
    """Todas as linhas lidas, na ordem, com o tipo e o serviço-padrão quando o item tem um."""
    novas: list[PlanilhaLinhaNova] = []
    for ordem, (linha, tipo) in enumerate(zip(linhas, tipo_das_linhas(linhas), strict=True), 1):
        classificacao = classificar_linha(objeto, linha, servicos) if tipo == "item" else None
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
                conferida=conta_ao_centavo(linha.quantidade, linha.preco_com_bdi, linha.total),
                servico=None if classificacao is None else classificacao.servico,
                pagina=linha.pagina,
                tipo=tipo,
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
    total_declarado: Decimal | None = None,
    bdi_rodape: Decimal | None = None,
) -> int:
    """Troca a planilha inteira do edital pelas `linhas` e o rodapé dela (sem commit)."""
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
            tipo=linha.tipo,
            e_agrupadora=linha.e_agrupadora,
            servico=linha.servico,
            pagina=linha.pagina,
        )
        for linha in linhas
    )
    comando = insert(PlanilhaResumo).values(
        id_pncp=id_pncp, total_declarado=total_declarado, bdi_rodape=bdi_rodape
    )
    sessao.execute(
        comando.on_conflict_do_update(
            index_elements=[PlanilhaResumo.id_pncp],
            set_={
                "total_declarado": comando.excluded.total_declarado,
                "bdi_rodape": comando.excluded.bdi_rodape,
            },
        )
    )
    sessao.flush()
    return len(linhas)


def marcar_tentativa(sessao: Session, id_pncp: str, desfecho: str, agora: datetime) -> None:
    """Anota a tentativa do `regravar` (sem commit), com ou sem linhas gravadas."""
    comando = insert(PlanilhaResumo).values(
        id_pncp=id_pncp, regravar_em=agora, regravar_desfecho=desfecho
    )
    sessao.execute(
        comando.on_conflict_do_update(
            index_elements=[PlanilhaResumo.id_pncp],
            set_={"regravar_em": agora, "regravar_desfecho": desfecho},
        )
    )
    sessao.flush()


def linhas_gravadas(sessao: Session, id_pncp: str) -> int:
    return int(
        sessao.scalar(
            select(func.count()).select_from(PlanilhaLinha).where(PlanilhaLinha.id_pncp == id_pncp)
        )
        or 0
    )


@dataclass(frozen=True)
class LinhaABC:
    linha: PlanilhaLinha
    # Fração da soma dos itens (0,2481) e acumulado na ordem da curva, até esta linha; nulos
    # (e `classe` nula) na linha fora das somas.
    percentual: Decimal | None
    acumulado: Decimal | None
    classe: Classe | None


@dataclass(frozen=True)
class ResumoClasse:
    classe: Classe
    linhas: int
    valor: Decimal
    percentual: Decimal


def curva_abc(linhas: Sequence[PlanilhaLinha]) -> list[LinhaABC]:
    """Itens na ordem da curva (maior total primeiro), com %, acumulado e classe.

    Linhas fora das somas (`e_agrupadora`) não entram: quem quiser mostrá-las as põe depois.
    """
    ordenadas = sorted(
        (li for li in linhas if not li.e_agrupadora), key=lambda li: (-li.preco_total, li.ordem)
    )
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
    """(BDI, linhas) dos BDIs que os itens declaram, do mais comum para o menos."""
    contagem = Counter(
        li.bdi.quantize(_FRACAO) for li in linhas if li.bdi is not None and not li.e_agrupadora
    )
    return sorted(contagem.items(), key=lambda par: (-par[1], par[0]))


def _perto(a: Decimal, b: Decimal, folga: Decimal) -> bool:
    return b > 0 and abs(a / b - 1) <= folga


@dataclass(frozen=True)
class TabelaCustos:
    id_pncp: str | None
    # Estado da 7b.2 (`planilha_edital.status`); None quando o edital nunca foi processado.
    status: str | None
    documento: str | None
    metodo: str | None
    total_linhas: int
    # Linhas fora das somas (agrupadora, BDI, total).
    linhas_fora_das_somas: int
    # Itens com a conta fechando ao centavo.
    linhas_conta_exata: int
    linhas_com_servico: int
    # Soma dos itens.
    total_planilha: Decimal
    total_declarado: Decimal | None
    soma_confere: bool | None
    bdi_nos_precos: BdiNosPrecos
    # BDI do rodapé quando ele está fora das linhas; `total_com_bdi` = soma × (1 + ele).
    bdi_fora_das_linhas: Decimal | None
    # BDI que o documento cita, conferido ou não (dica para a tela quando não se confirma).
    bdi_citado: Decimal | None
    total_com_bdi: Decimal
    valor_estimado: Decimal | None
    # total com BDI ÷ estimado; None sem estimado (ou estimado zero).
    razao_estimado: Decimal | None
    confere_estimado: bool | None
    abc: list[ResumoClasse]
    bdis: list[tuple[Decimal, int]]
    pagina: int
    paginas: int
    por_pagina: int
    # A página pedida: itens na ordem da curva ABC, depois as linhas fora das somas.
    linhas: list[LinhaABC]


def planilha_do_edital(
    sessao: Session,
    id_pncp: str | None,
    valor_estimado: Decimal | None,
    pagina: int = 1,
    por_pagina: int = POR_PAGINA,
) -> TabelaCustos:
    """A tabela de custos do edital; sem linhas gravadas, vem vazia (com o estado, se houver).

    `id_pncp` nulo (edital de outra fonte, sem planilha da 7b.2): vazia, sem consulta.
    ABC, totais e BDI são da planilha inteira; só `linhas` é paginado.
    """
    estado = None if id_pncp is None else sessao.get(PlanilhaEdital, id_pncp)
    resumo = None if id_pncp is None else sessao.get(PlanilhaResumo, id_pncp)
    linhas = (
        []
        if id_pncp is None
        else list(
            sessao.scalars(
                select(PlanilhaLinha)
                .where(PlanilhaLinha.id_pncp == id_pncp)
                .order_by(PlanilhaLinha.ordem)
            )
        )
    )
    itens = [li for li in linhas if not li.e_agrupadora]
    curva = curva_abc(linhas)
    fora = [LinhaABC(li, None, None, None) for li in linhas if li.e_agrupadora]
    soma = sum((li.preco_total for li in itens), Decimal(0))
    bdis = bdis_declarados(linhas)
    declarado = None if resumo is None else resumo.total_declarado
    rodape = None if resumo is None else resumo.bdi_rodape
    bdi_nas_linhas = bool(bdis) or any(li.preco_sem_bdi is not None for li in itens)
    # BDI fora das linhas só com evidência: existe total declarado, a soma sozinha não bate
    # com ele e soma × (1 + BDI do documento) bate (±1%). Sem isso, o BDI citado ("PREÇOS COM
    # BDI DE 25%" no cabeçalho, "BDI máximo de 25%" no edital) é só uma dica.
    bdi_fora = (
        rodape
        if rodape is not None
        and not bdi_nas_linhas
        and declarado is not None
        and not _perto(soma, declarado, FOLGA_DECLARADO)
        and _perto(soma * (1 + rodape), declarado, FOLGA_DECLARADO)
        else None
    )
    total_com_bdi = soma if bdi_fora is None else (soma * (1 + bdi_fora)).quantize(_CENTAVO)
    soma_confere = (
        None
        if declarado is None or not itens
        else _perto(soma, declarado, FOLGA_DECLARADO)
        or _perto(total_com_bdi, declarado, FOLGA_DECLARADO)
    )
    razao = (
        (total_com_bdi / valor_estimado).quantize(_FRACAO)
        if valor_estimado is not None and valor_estimado > 0 and itens
        else None
    )
    ordem_tela = curva + fora
    paginas = max(1, -(-len(ordem_tela) // por_pagina))
    inicio = (pagina - 1) * por_pagina
    return TabelaCustos(
        id_pncp=id_pncp,
        status=None if estado is None else estado.status,
        documento=linhas[0].documento if linhas else None if estado is None else estado.documento,
        metodo=linhas[0].metodo if linhas else None,
        total_linhas=len(linhas),
        linhas_fora_das_somas=len(fora),
        linhas_conta_exata=sum(1 for li in itens if li.conferida),
        linhas_com_servico=sum(1 for li in itens if li.servico is not None),
        total_planilha=soma,
        total_declarado=declarado,
        soma_confere=soma_confere,
        bdi_nos_precos="sim" if bdi_nas_linhas else "nao" if bdi_fora else "desconhecido",
        bdi_fora_das_linhas=bdi_fora,
        bdi_citado=rodape,
        total_com_bdi=total_com_bdi,
        valor_estimado=valor_estimado,
        razao_estimado=razao,
        confere_estimado=None if razao is None else abs(razao - 1) <= FOLGA_ESTIMADO,
        abc=resumo_abc(curva),
        bdis=bdis,
        pagina=pagina,
        paginas=paginas,
        por_pagina=por_pagina,
        linhas=ordem_tela[inicio : inicio + por_pagina],
    )


# Estados da 7b.2 com planilha lida (na republicada, as linhas de `preco_item` foram para o
# edital mais novo, mas a planilha continua sendo a deste edital).
STATUS_COM_PLANILHA = ("extraida", "republicada")


def planilhas_para_regravar(
    sessao: Session, id_pncp: str | None, todas: bool, limite: int
) -> list[str]:
    """Editais com planilha lida pela 7b.2, do processado há mais tempo ao mais recente.

    Padrão: só os que não têm linhas em `planilha_linha` e que o `regravar` nunca tentou
    (assim a fila anda: um edital sem cache da IA não volta toda rodada). `todas` ignora as
    duas coisas; `id_pncp` pega só aquele.
    """
    consulta = select(PlanilhaEdital.id_pncp).where(PlanilhaEdital.status.in_(STATUS_COM_PLANILHA))
    if id_pncp is not None:
        consulta = consulta.where(PlanilhaEdital.id_pncp == id_pncp)
    elif not todas:
        tentados = select(PlanilhaResumo.id_pncp).where(PlanilhaResumo.regravar_em.is_not(None))
        consulta = consulta.where(
            PlanilhaEdital.id_pncp.not_in(select(PlanilhaLinha.id_pncp).distinct()),
            PlanilhaEdital.id_pncp.not_in(tentados),
        )
    consulta = consulta.order_by(PlanilhaEdital.processada_em, PlanilhaEdital.id_pncp)
    return list(sessao.scalars(consulta.limit(limite)).all())
