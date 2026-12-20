"""Acompanhamento do edital depois de "Vamos participar" e o checklist dele. Sem commit.

A triagem (`avaliando`, `participar`, `nao_vamos`) não ganha estado: a etapa seguinte
(`proposta_enviada` ou `resultado`) mora na tabela `acompanhamento`, uma linha por edital, da
empresa. O quadro tem quatro colunas: as duas primeiras vêm da triagem, as duas últimas da linha.

Triagem × acompanhamento: a linha só é gravada com a triagem `participar`
(`EtapaSemParticipar`), e enquanto ela existir a triagem não muda nem é limpa (`TriagemComEtapa`,
em `triagem.py`): quem quer voltar atrás desfaz a etapa (`limpar_etapa`) e depois mexe na
triagem. Nenhum toque na triagem apaga uma proposta enviada ou um resultado. No quadro a linha
manda: edital com linha fica na coluna da etapa dela, qualquer que seja a triagem (duas
gravações ao mesmo tempo podem furar a regra acima; nem assim ele aparece em duas colunas).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Literal

from sqlalchemy import and_, column, delete, func, select, table, tuple_
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.orm import Session

from radar.editais.agenda import (
    ESTADOS_ACOMPANHADOS,
    complementos_da_agenda,
    eventos_do_edital,
    situacao_anormal,
)
from radar.editais.filtro import (
    DIAS_RETA_FINAL,
    FUSO,
    Criterios,
    EditalDetalhe,
    EditalResumo,
    Recorte,
    filtrar,
    limite_encerra_em,
    obter_editais_nas_ufs,
)
from radar.editais.modelos import (
    ETAPAS_ACOMPANHAMENTO,
    ITEM_CHECKLIST_MAX,
    MOTIVOS_PERDA,
    OBSERVACAO_MAX,
    RESULTADOS_ACOMPANHAMENTO,
    Acompanhamento,
    ChecklistItem,
    Edital,
    Triagem,
)
from radar.editais.texto import recusar_caractere_invalido
from radar.editais.triagem import edital_existe

Etapa = Literal["proposta_enviada", "resultado"]
ChaveEtapa = Literal["avaliando", "participar", "proposta_enviada", "resultado"]
CHAVES_ETAPA: tuple[ChaveEtapa, ...] = (
    "avaliando",
    "participar",
    "proposta_enviada",
    "resultado",
)
# O resultado fica no quadro por este tempo, contado de quando foi registrado.
DIAS_RESULTADO_NO_QUADRO = 90
# "Vamos participar" sem etapa que saiu dos abertos continua no quadro por uma semana depois do
# encerramento: é quando a proposta já foi (ou não) e falta registrar. Depois sai, como sai do
# painel; a etapa ainda pode ser registrada pelo edital.
JANELA_PARTICIPAR_ENCERRADO = timedelta(days=7)
# A faixa "próximos 7 dias" usa a janela da reta final (dias de calendário de Brasília).
DIAS_SEMANA = DIAS_RETA_FINAL
# O selo "edital alterado" do cartão vale o mesmo que o do front (`mudou_em` da lista).
DIAS_ALTERADO = 7
SUGESTOES_MAX = 20
# Nome legível dos campos da comparação (`radar.analise.comparacao`), para a sugestão dizer de
# qual exigência é o valor. Os mesmos nomes da tela da análise (`CAMPOS` em
# frontend/src/dados/formatos.ts); `editais` não importa `analise`. Campo novo sem nome aqui sai
# pelo próprio nome, sem os sublinhados (`_rotulo_campo`).
ROTULOS_CAMPO_ANALISE = {
    "capital_social_minimo": "Capital social mínimo",
    "patrimonio_liquido_minimo": "Patrimônio líquido mínimo",
    "garantia_proposta_percentual": "Garantia da proposta",
    "garantia_contratual_percentual": "Garantia contratual",
    "visita_tecnica": "Visita técnica",
    "consorcio": "Consórcio",
    "me_epp": "Participação de ME/EPP",
    "prazo_execucao_dias": "Prazo de execução",
    "documentos": "Documentos de habilitação",
    "atestados": "Atestado técnico",
    "subcontratacao": "Subcontratação",
    "qualificacao_pessoal": "Qualificação do profissional",
    "indice_lg": "Liquidez geral (LG)",
    "indice_lc": "Liquidez corrente (LC)",
    "indice_sg": "Solvência geral (SG)",
    "indice_eg": "Endividamento geral (EG)",
}
# Teto de itens por edital: a lista é livre, mas não é depósito.
ITENS_CHECKLIST_MAX = 100

# `editais` não importa `analise`: lê só o JSONB `comparacao` da análise mais nova.
_ANALISE = table(
    "analise_edital",
    column("id"),
    column("fonte"),
    column("id_na_fonte"),
    column("modelo"),
    column("criada_em"),
    column("comparacao", JSONB),
)

type _Chave = tuple[str, str]


class EtapaSemParticipar(Exception):
    """A etapa só existe depois de "Vamos participar": a triagem do edital não é `participar`."""


class ChecklistCheio(Exception):
    """O checklist do edital já tem `ITENS_CHECKLIST_MAX` itens."""


@dataclass(frozen=True)
class AcompanhamentoResumo:
    etapa: str
    resultado: str | None
    motivo: str | None
    observacao: str | None
    alterado_por: str
    alterado_em: datetime


@dataclass(frozen=True)
class Cartao:
    edital: EditalResumo
    acompanhamento: AcompanhamentoResumo | None
    checklist_feitos: int
    checklist_total: int
    # O edital teve mudança relevante nos últimos `DIAS_ALTERADO` dias.
    alterado: bool


@dataclass(frozen=True)
class EtapaDoQuadro:
    chave: ChaveEtapa
    editais: list[Cartao]


@dataclass(frozen=True)
class PrazoDaSemana:
    edital: EditalResumo
    # Chave de `ROTULOS_PRAZO` da agenda.
    tipo: str
    # datetime: Brasília sem fuso; date: dia inteiro (com `fim`, um período).
    inicio: datetime | date
    fim: date | None
    # Data lida pela IA no edital, sem acerto medido.
    a_conferir: bool


@dataclass(frozen=True)
class Quadro:
    etapas: list[EtapaDoQuadro]
    semana: list[PrazoDaSemana]


@dataclass(frozen=True)
class ItemChecklist:
    item: str
    feito: bool
    alterado_por: str
    alterado_em: datetime


@dataclass(frozen=True)
class SugestaoChecklist:
    # Campo da comparação da análise ("" se o item da análise veio sem campo).
    campo: str
    # O `exigido` da análise, como ela escreveu (só os espaços arrumados).
    exigido: str
    # A frase pronta para virar item: nome do campo e o exigido, no limite do item.
    texto: str


@dataclass(frozen=True)
class Checklist:
    itens: list[ItemChecklist]
    sugestoes: list[SugestaoChecklist]


# ---------- etapa ----------


def _resumo(linha: Acompanhamento) -> AcompanhamentoResumo:
    return AcompanhamentoResumo(
        linha.etapa,
        linha.resultado,
        linha.motivo,
        linha.observacao,
        linha.alterado_por,
        linha.alterado_em,
    )


def _campos_validos(
    etapa: str, resultado: str | None, motivo: str | None, observacao: str | None
) -> str | None:
    """Confere a coerência (a mesma dos CHECKs da tabela) e devolve a observação aparada."""
    if etapa not in ETAPAS_ACOMPANHAMENTO:
        raise ValueError(f"etapa inválida: {etapa!r}")
    if resultado is not None and resultado not in RESULTADOS_ACOMPANHAMENTO:
        raise ValueError(f"resultado inválido: {resultado!r}")
    if (etapa == "resultado") != (resultado is not None):
        raise ValueError("resultado é obrigatório na etapa resultado e só vale nela")
    if motivo is not None and motivo not in MOTIVOS_PERDA:
        raise ValueError(f"motivo inválido: {motivo!r}")
    if motivo is not None and resultado != "perdemos":
        raise ValueError("motivo só vale para perdemos")
    limpa = (observacao or "").strip() or None
    if limpa is not None:
        recusar_caractere_invalido(limpa)
    if limpa is not None and len(limpa) > OBSERVACAO_MAX:
        raise ValueError(f"observação acima de {OBSERVACAO_MAX} caracteres")
    if limpa is not None and etapa != "resultado":
        raise ValueError("observação só vale na etapa resultado")
    return limpa


def gravar_etapa(
    sessao: Session,
    fonte: str,
    id_na_fonte: str,
    etapa: str,
    resultado: str | None,
    motivo: str | None,
    observacao: str | None,
    alterado_por: str,
    agora: datetime,
) -> AcompanhamentoResumo | None:
    """Grava (ou troca) a etapa do edital; o último a gravar vence. Sem commit.

    None se o edital não existe. ValueError para campos incoerentes. `EtapaSemParticipar` se a
    triagem do edital não é "Vamos participar" (a regra está no cabeçalho do módulo).
    """
    limpa = _campos_validos(etapa, resultado, motivo, observacao)
    if not edital_existe(sessao, fonte, id_na_fonte):
        return None
    estado = sessao.scalar(
        select(Triagem.estado).where(Triagem.fonte == fonte, Triagem.id_na_fonte == id_na_fonte)
    )
    if estado != "participar":
        raise EtapaSemParticipar
    valores = {
        "etapa": etapa,
        "resultado": resultado,
        "motivo": motivo,
        "observacao": limpa,
        "alterado_por": alterado_por,
        "alterado_em": agora,
    }
    sessao.execute(
        insert(Acompanhamento)
        .values(fonte=fonte, id_na_fonte=id_na_fonte, **valores)
        .on_conflict_do_update(index_elements=["fonte", "id_na_fonte"], set_=valores)
    )
    return AcompanhamentoResumo(etapa, resultado, motivo, limpa, alterado_por, agora)


def limpar_etapa(sessao: Session, fonte: str, id_na_fonte: str) -> bool:
    """Desfaz a etapa: o edital volta a "Vamos participar" (a triagem não muda). Idempotente.

    False se o edital não existe; sem commit."""
    if not edital_existe(sessao, fonte, id_na_fonte):
        return False
    sessao.execute(
        delete(Acompanhamento).where(
            Acompanhamento.fonte == fonte, Acompanhamento.id_na_fonte == id_na_fonte
        )
    )
    return True


def ler_etapa(sessao: Session, fonte: str, id_na_fonte: str) -> AcompanhamentoResumo | None:
    """A etapa gravada do edital; None se ele está na etapa da triagem."""
    linha = sessao.get(Acompanhamento, (fonte, id_na_fonte))
    return None if linha is None else _resumo(linha)


# ---------- quadro ----------


def _participar_recem_encerrados(sessao: Session, agora: datetime) -> list[_Chave]:
    """Chaves dos "Vamos participar" com prazo de `JANELA_PARTICIPAR_ENCERRADO` para cá."""
    corte = (agora - JANELA_PARTICIPAR_ENCERRADO).astimezone(FUSO).replace(tzinfo=None)
    consulta = (
        select(Triagem.fonte, Triagem.id_na_fonte)
        .join(
            Edital,
            and_(Edital.fonte == Triagem.fonte, Edital.id_na_fonte == Triagem.id_na_fonte),
        )
        .where(Triagem.estado == "participar", Edital.data_encerramento_proposta >= corte)
    )
    return [(fonte, id_na_fonte) for fonte, id_na_fonte in sessao.execute(consulta)]


def _contagem_checklist(sessao: Session, chaves: Sequence[_Chave]) -> dict[_Chave, tuple[int, int]]:
    """Por edital: (itens feitos, itens no total)."""
    if not chaves:
        return {}
    consulta = (
        select(
            ChecklistItem.fonte,
            ChecklistItem.id_na_fonte,
            func.count().filter(ChecklistItem.feito),
            func.count(),
        )
        .where(tuple_(ChecklistItem.fonte, ChecklistItem.id_na_fonte).in_(list(chaves)))
        .group_by(ChecklistItem.fonte, ChecklistItem.id_na_fonte)
    )
    return {
        (fonte, id_na_fonte): (feitos, total)
        for fonte, id_na_fonte, feitos, total in sessao.execute(consulta)
    }


def _por_prazo(edital: EditalResumo) -> tuple[bool, datetime, str, str]:
    prazo = edital.data_encerramento_proposta
    return (prazo is None, prazo or datetime.min, edital.fonte, edital.id_na_fonte)


def _prazos_da_semana(
    sessao: Session,
    editais: Sequence[EditalResumo],
    agora: datetime,
    modelo: str | None,
    prazos_medidos: bool,
) -> list[PrazoDaSemana]:
    """Os prazos de `editais` de agora até o fim do 7º dia (Brasília): o encerramento e os que a
    análise leu no edital (`eventos_do_edital`). Dia inteiro entra de hoje em diante, e o período
    (visita "de 01/12 a 05/12") enquanto não acabou."""
    _, lidos = complementos_da_agenda(sessao, [(e.fonte, e.id_na_fonte) for e in editais], modelo)
    agora_brasilia = agora.astimezone(FUSO).replace(tzinfo=None)
    hoje = agora_brasilia.date()
    limite = limite_encerra_em(agora, DIAS_SEMANA)
    prazos: list[PrazoDaSemana] = []
    for edital in editais:
        # Suspenso, revogado, anulado: as datas não valem mais (na agenda saem canceladas).
        if (
            isinstance(edital, EditalDetalhe)
            and edital.situacao_normalizada != "aberta"
            and situacao_anormal(edital.situacao_nome)
        ):
            continue
        eventos = eventos_do_edital(
            edital, lidos.get((edital.fonte, edital.id_na_fonte), []), prazos_medidos=prazos_medidos
        )
        for evento in eventos:
            inicio = evento.inicio
            if isinstance(inicio, datetime):
                ingenuo = inicio.astimezone(FUSO).replace(tzinfo=None) if inicio.tzinfo else inicio
                dentro = agora_brasilia <= ingenuo < limite
            else:
                dentro = (evento.fim or inicio) >= hoje and inicio < limite.date()
            if dentro:
                a_conferir = evento.tipo != "encerramento" and not prazos_medidos
                prazos.append(PrazoDaSemana(edital, evento.tipo, inicio, evento.fim, a_conferir))
    return sorted(prazos, key=_por_inicio)


def _por_inicio(prazo: PrazoDaSemana) -> tuple[datetime, str, str, str]:
    inicio = prazo.inicio
    quando = (
        inicio.replace(tzinfo=None)
        if isinstance(inicio, datetime)
        else datetime.combine(inicio, time())
    )
    return (quando, prazo.edital.fonte, prazo.edital.id_na_fonte, prazo.tipo)


def quadro(
    sessao: Session,
    criterios: Criterios,
    agora: datetime,
    modelo: str | None = None,
    prazos_medidos: bool = False,
) -> Quadro:
    """O quadro de acompanhamento: quatro etapas e os prazos dos próximos 7 dias.

    `avaliando` e `participar` vêm da triagem dos editais abertos (a base da Lista), mais os
    "Vamos participar" encerrados há até uma semana. `proposta_enviada` e `resultado` vêm da
    linha de `acompanhamento` e incluem os editais que já saíram dos abertos e os de UF fora dos
    critérios (todo edital com linha aparece); `resultado`, só os
    registrados nos últimos `DIAS_RESULTADO_NO_QUADRO` dias. Cada edital aparece numa coluna só:
    com linha, na etapa dela. Sem corte por coluna: são editais triados à mão, poucos.

    A semana cobre as três primeiras etapas (com resultado registrado o prazo não interessa).
    """
    # A tabela é pequena (uma linha por edital disputado): lê inteira. As linhas de resultado
    # antigo também interessam, para o edital não voltar a "Vamos participar".
    linhas = {(a.fonte, a.id_na_fonte): _resumo(a) for a in sessao.scalars(select(Acompanhamento))}
    abertos = filtrar(
        sessao,
        criterios,
        agora,
        limite=None,
        modelo_analise=modelo,
        recorte=Recorte(triagens=frozenset(ESTADOS_ACOMPANHADOS)),
    )
    editais: dict[_Chave, EditalResumo] = {(e.fonte, e.id_na_fonte): e for e in abertos}
    corte_resultado = agora - timedelta(days=DIAS_RESULTADO_NO_QUADRO)
    no_quadro = {
        chave
        for chave, linha in linhas.items()
        if linha.etapa != "resultado" or linha.alterado_em >= corte_resultado
    }
    # A Lista parte só dos abertos nas UFs do filtro: os que saíram deles vêm pela chave, na
    # mesma consulta do resumo (`obter_editais_nas_ufs`), em vez de uma consulta paralela. O que
    # tem etapa vem de qualquer UF: a triagem dele fica presa (`TriagemComEtapa`) e é pelo quadro
    # que se chega à etapa para desfazê-la.
    fora = (no_quadro | set(_participar_recem_encerrados(sessao, agora))) - editais.keys()
    for detalhe in obter_editais_nas_ufs(
        sessao, sorted(fora), criterios, modelo, com_etapa_de_qualquer_uf=True
    ):
        editais[(detalhe.fonte, detalhe.id_na_fonte)] = detalhe

    colunas: dict[str, list[EditalResumo]] = {chave: [] for chave in CHAVES_ETAPA}
    for chave, edital in editais.items():
        linha = linhas.get(chave)
        if linha is not None:
            if chave in no_quadro:
                colunas[linha.etapa].append(edital)
        elif edital.triagem is not None and edital.triagem.estado in ESTADOS_ACOMPANHADOS:
            colunas[edital.triagem.estado].append(edital)
    for chave_etapa in ("avaliando", "participar", "proposta_enviada"):
        colunas[chave_etapa].sort(key=_por_prazo)
    # Resultado: do registrado por último para o mais antigo.
    colunas["resultado"].sort(
        key=lambda e: linhas[(e.fonte, e.id_na_fonte)].alterado_em, reverse=True
    )

    todos = [edital for lista in colunas.values() for edital in lista]
    contagem = _contagem_checklist(sessao, [(e.fonte, e.id_na_fonte) for e in todos])
    corte_alterado = agora - timedelta(days=DIAS_ALTERADO)

    def cartao(edital: EditalResumo) -> Cartao:
        chave = (edital.fonte, edital.id_na_fonte)
        feitos, total = contagem.get(chave, (0, 0))
        return Cartao(
            edital=edital,
            acompanhamento=linhas.get(chave),
            checklist_feitos=feitos,
            checklist_total=total,
            alterado=edital.mudou_em is not None and edital.mudou_em >= corte_alterado,
        )

    com_prazo = [e for chave in CHAVES_ETAPA[:3] for e in colunas[chave]]
    return Quadro(
        etapas=[
            EtapaDoQuadro(chave, [cartao(e) for e in colunas[chave]]) for chave in CHAVES_ETAPA
        ],
        semana=_prazos_da_semana(sessao, com_prazo, agora, modelo, prazos_medidos),
    )


# ---------- checklist ----------


def _item_valido(item: str) -> str:
    limpo = recusar_caractere_invalido(item.strip())
    if not limpo:
        raise ValueError("item vazio")
    if len(limpo) > ITEM_CHECKLIST_MAX:
        raise ValueError(f"item acima de {ITEM_CHECKLIST_MAX} caracteres")
    return limpo


def _itens(sessao: Session, fonte: str, id_na_fonte: str) -> list[ItemChecklist]:
    consulta = (
        select(ChecklistItem)
        .where(ChecklistItem.fonte == fonte, ChecklistItem.id_na_fonte == id_na_fonte)
        .order_by(ChecklistItem.criado_em, ChecklistItem.item)
    )
    return [
        ItemChecklist(i.item, i.feito, i.alterado_por, i.alterado_em)
        for i in sessao.scalars(consulta)
    ]


def _exigidos(sessao: Session, fonte: str, id_na_fonte: str, modelo: str) -> list[Any]:
    """Os itens da comparação da análise mais nova do modelo (lista crua do JSONB)."""
    itens = sessao.scalar(
        select(_ANALISE.c.comparacao["itens"])
        .where(
            _ANALISE.c.fonte == fonte,
            _ANALISE.c.id_na_fonte == id_na_fonte,
            _ANALISE.c.modelo == modelo,
        )
        .order_by(_ANALISE.c.criada_em.desc(), _ANALISE.c.id.desc())
        .limit(1)
    )
    return itens if isinstance(itens, list) else []


def _rotulo_campo(campo: str) -> str:
    """Nome legível do campo da análise; o desconhecido sai pelo próprio nome ("indice_xy" vira
    "Índice XY", "novo_campo" vira "Novo campo")."""
    if campo in ROTULOS_CAMPO_ANALISE:
        return ROTULOS_CAMPO_ANALISE[campo]
    if campo.startswith("indice_") and len(campo) > len("indice_"):
        return f"Índice {campo.removeprefix('indice_').upper()}"
    solto = campo.replace("_", " ").strip()
    return solto[:1].upper() + solto[1:]


def _sugestoes(exigidos: Sequence[Any], ja_na_lista: set[str]) -> list[SugestaoChecklist]:
    """Uma sugestão por item da análise com `exigido`: o texto é "<nome do campo>: <exigido>"
    (o exigido sozinho, "R$ 250.000,00", não diz de qual exigência é), sem repetir e sem o que
    já está na lista; acima do limite do item sai cortado (com reticências) para caber."""
    vistas = set(ja_na_lista)
    sugestoes: list[SugestaoChecklist] = []
    for item in exigidos:
        exigido = item.get("exigido") if isinstance(item, dict) else None
        if not isinstance(exigido, str):
            continue
        exigido = " ".join(exigido.split())
        if not exigido:
            continue
        campo = item.get("campo")
        campo = campo.strip() if isinstance(campo, str) else ""
        rotulo = _rotulo_campo(campo)
        texto = f"{rotulo}: {exigido}" if rotulo else exigido
        if len(texto) > ITEM_CHECKLIST_MAX:
            texto = texto[: ITEM_CHECKLIST_MAX - 1].rstrip() + "…"
        if texto in vistas:
            continue
        vistas.add(texto)
        sugestoes.append(SugestaoChecklist(campo, exigido, texto))
        if len(sugestoes) == SUGESTOES_MAX:
            break
    return sugestoes


def checklist(
    sessao: Session, fonte: str, id_na_fonte: str, modelo: str | None = None
) -> Checklist | None:
    """Os itens do edital (na ordem em que entraram) e as sugestões tiradas da análise.

    None se o edital não existe. Sem `modelo` ou sem análise, nenhuma sugestão.
    """
    if not edital_existe(sessao, fonte, id_na_fonte):
        return None
    itens = _itens(sessao, fonte, id_na_fonte)
    exigidos = [] if modelo is None else _exigidos(sessao, fonte, id_na_fonte, modelo)
    return Checklist(itens, _sugestoes(exigidos, {i.item for i in itens}))


def marcar_item(
    sessao: Session,
    fonte: str,
    id_na_fonte: str,
    item: str,
    feito: bool,
    alterado_por: str,
    agora: datetime,
) -> ItemChecklist | None:
    """Põe o item na lista ou troca a marca dele; o último a gravar vence. Sem commit.

    None se o edital não existe. ValueError para item vazio ou longo. `ChecklistCheio` se o item
    é novo e a lista já está no teto.
    """
    limpo = _item_valido(item)
    if not edital_existe(sessao, fonte, id_na_fonte):
        return None
    do_edital = and_(ChecklistItem.fonte == fonte, ChecklistItem.id_na_fonte == id_na_fonte)
    ja_existe = sessao.scalar(
        select(ChecklistItem.item).where(do_edital, ChecklistItem.item == limpo)
    )
    if ja_existe is None:
        total = sessao.scalar(select(func.count()).select_from(ChecklistItem).where(do_edital))
        if (total or 0) >= ITENS_CHECKLIST_MAX:
            raise ChecklistCheio
    valores = {"feito": feito, "alterado_por": alterado_por, "alterado_em": agora}
    sessao.execute(
        insert(ChecklistItem)
        .values(fonte=fonte, id_na_fonte=id_na_fonte, item=limpo, criado_em=agora, **valores)
        .on_conflict_do_update(index_elements=["fonte", "id_na_fonte", "item"], set_=valores)
    )
    return ItemChecklist(limpo, feito, alterado_por, agora)


def tirar_item(sessao: Session, fonte: str, id_na_fonte: str, item: str) -> bool:
    """Tira o item da lista; item que não está lá não é erro. False se o edital não existe.
    ValueError para item com caractere inválido (a consulta nem chegaria ao banco).

    Sem commit."""
    limpo = recusar_caractere_invalido(item.strip())
    if not edital_existe(sessao, fonte, id_na_fonte):
        return False
    sessao.execute(
        delete(ChecklistItem).where(
            ChecklistItem.fonte == fonte,
            ChecklistItem.id_na_fonte == id_na_fonte,
            ChecklistItem.item == limpo,
        )
    )
    return True
