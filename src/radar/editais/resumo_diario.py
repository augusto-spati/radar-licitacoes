"""Resumo diário por e-mail: montagem pura (texto e HTML) e a trava `resumo_enviado`.

Blocos, nesta ordem: prazos críticos (D-1, D-3, D-7) dos editais acompanhados
(`selecionar_acompanhados`: triados Avaliando/Vamos participar; sem triagem, apto e verificar);
editais novos desde o último resumo, com veredito e motivo curto; editais alterados (só se a
tabela `edital_mudanca` existir); coleta com falha; link do painel. Dia sem nada diz isso numa
linha, para o silêncio não ser ambíguo.

`editais` não importa `coleta`: as falhas entram como pares (fonte, estado).
"""

import html
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from radar.editais.agenda import (
    ESTADOS_ACOMPANHADOS,
    JANELA_FORA_DOS_ABERTOS,
    fora_dos_abertos,
    link_do_edital,
    selecionar_acompanhados,
    situacao_anormal,
)
from radar.editais.filtro import (
    FUSO,
    Criterios,
    EditalDetalhe,
    EditalResumo,
    obter_editais_nas_ufs,
)
from radar.editais.modelos import ResumoEnviado
from radar.editais.painel import dias_ate_encerrar, eh_novo

DIAS_CRITICOS = 7
LIMITE_NOVOS = 30
LIMITE_ALTERADOS = 30
LIMITE_OBJETO = 140

# Faixas dos prazos críticos: (rótulo, até quantos dias).
FAIXAS = (("D-1", 1), ("D-3", 3), ("D-7", 7))

ROTULOS_TRIAGEM = {"avaliando": "Avaliando", "participar": "Vamos participar"}
ROTULOS_CAMPO = {
    "data_encerramento_proposta": "encerramento",
    "data_abertura_proposta": "abertura",
    "situacao": "situação",
    "valor_estimado": "valor estimado",
    "objeto": "objeto",
    "modalidade": "modalidade",
    "documento_novo": "documento novo",
}
MOTIVOS_FALHA = {"atrasado": "sem dado novo há mais de 36 h", "falha": "a última leitura falhou"}
# O que entra em "Alterados": datas, valor, objeto, modalidade e documento novo sempre; a
# situação só quando foge da marcha natural (`situacao_anormal`: suspensa, revogada...).
CAMPOS_RELEVANTES = frozenset(
    {
        "data_encerramento_proposta",
        "data_abertura_proposta",
        "valor_estimado",
        "objeto",
        "modalidade",
        "documento_novo",
    }
)
ORDEM_VEREDITO = {"apto": 0, "verificar": 1, None: 2, "inapto": 3}


@dataclass(frozen=True)
class Mudanca:
    fonte: str
    id_na_fonte: str
    momento: datetime
    campo: str
    valor_anterior: str | None
    valor_novo: str | None


@dataclass(frozen=True)
class Resumo:
    assunto: str
    texto: str
    html: str
    prazos: int = 0
    novos: int = 0
    alterados: int = 0
    falhas: int = 0
    # Os editais dos prazos (para quem quiser anexar a agenda).
    acompanhados: list[EditalResumo] = field(default_factory=list)

    @property
    def vazio(self) -> bool:
        return not (self.prazos or self.novos or self.alterados or self.falhas)


# ---------- Formatação ----------


def _curto(texto: str, limite: int = LIMITE_OBJETO) -> str:
    texto = " ".join(texto.split())
    return texto if len(texto) <= limite else texto[: limite - 1].rstrip() + "…"


def _quando(encerramento: datetime) -> str:
    return encerramento.strftime("%d/%m às %H:%M")


def _em_dias(dias: int) -> str:
    return {0: "hoje", 1: "amanhã"}.get(dias, f"em {dias} dias")


def _orgao(edital: EditalResumo) -> str:
    return f"{edital.orgao_nome}{f' ({edital.uf})' if edital.uf else ''}"


def veredito_curto(edital: EditalResumo, considerar_veredito: bool) -> str:
    """ "apto", "verificar: atestado", "inapto pelo perfil", "análise pendente"."""
    if not considerar_veredito:
        return "sem veredito (perfil de exemplo)"
    if edital.veredito is None:
        return "análise pendente"
    if edital.veredito == "verificar":
        motivo = (edital.motivo_verificar or "").replace("_", " ").strip()
        return f"verificar: {motivo}" if motivo else "verificar"
    if edital.veredito == "inapto":
        return "inapto pelo perfil"
    return edital.veredito


def _reais(valor: Decimal) -> str:
    inteiro, _, centavos = f"{valor:,.2f}".partition(".")
    return f"R$ {inteiro.replace(',', '.')},{centavos}"


def _valor_legivel(campo: str, valor: str | None) -> str:
    """Data só nos campos `data_*`; reais no `valor_estimado`; o resto como texto."""
    if valor is None or valor == "":
        return "vazio"
    if campo.startswith("data_"):
        try:
            return datetime.fromisoformat(valor).strftime("%d/%m/%Y %H:%M")
        except ValueError:
            return _curto(valor, 60)
    if campo == "valor_estimado":
        try:
            return _reais(Decimal(valor))
        except (InvalidOperation, ValueError):
            return _curto(valor, 60)
    return _curto(valor, 60)


def mudanca_relevante(mudanca: "Mudanca") -> bool:
    if mudanca.campo in CAMPOS_RELEVANTES:
        return True
    return mudanca.campo == "situacao" and situacao_anormal(mudanca.valor_novo)


def descrever_mudanca(mudanca: Mudanca) -> str:
    campo = ROTULOS_CAMPO.get(mudanca.campo, mudanca.campo.replace("_", " "))
    if mudanca.campo == "documento_novo":
        return f"{campo}: {_curto(mudanca.valor_novo or '', 80)}"
    antes = _valor_legivel(mudanca.campo, mudanca.valor_anterior)
    return f"{campo}: {antes} → {_valor_legivel(mudanca.campo, mudanca.valor_novo)}"


def _plural(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


# ---------- Montagem ----------


@dataclass(frozen=True)
class _Item:
    linha: str
    detalhes: tuple[str, ...]
    link: str | None


@dataclass(frozen=True)
class _Bloco:
    titulo: str
    subtitulo: str | None
    grupos: list[tuple[str | None, list[_Item]]]


def _item_prazo(edital: EditalResumo, agora: datetime, url_painel: str | None) -> _Item:
    estado = edital.triagem.estado if edital.triagem else None
    selo = ROTULOS_TRIAGEM.get(estado or "", edital.veredito or "sem triagem")
    if edital.data_encerramento_proposta is None:
        quando = "data a confirmar"
    else:
        dias = dias_ate_encerrar(edital.data_encerramento_proposta, agora)
        quando = f"encerra {_quando(edital.data_encerramento_proposta)} ({_em_dias(dias)})"
    return _Item(
        f"[{selo}] {_orgao(edital)}: {quando}",
        (_curto(edital.objeto),),
        link_do_edital(url_painel, edital.id_publico),
    )


def _bloco_prazos(
    acompanhados: list[EditalResumo], criterio: str, agora: datetime, url_painel: str | None
) -> tuple[_Bloco | None, int]:
    grupos: list[tuple[str | None, list[_Item]]] = []
    total = 0
    restantes = []
    a_confirmar = []
    for edital in acompanhados:
        if edital.prazo_a_confirmar:
            a_confirmar.append(edital)
            continue
        if edital.data_encerramento_proposta is None:
            continue
        dias = dias_ate_encerrar(edital.data_encerramento_proposta, agora)
        if 0 <= dias <= DIAS_CRITICOS:
            restantes.append((dias, edital))
    restantes.sort(key=lambda par: (par[1].data_encerramento_proposta, par[1].id_publico))
    piso = -1
    for rotulo, teto in FAIXAS:
        faixa = [e for dias, e in restantes if piso < dias <= teto]
        piso = teto
        if faixa:
            grupos.append((rotulo, [_item_prazo(e, agora, url_painel) for e in faixa]))
            total += len(faixa)
    if a_confirmar:
        # Listado, mas fora da contagem do assunto: o adiado sem data nova ficaria dias seguidos
        # como "prazo crítico".
        grupos.append(
            ("Data a confirmar", [_item_prazo(e, agora, url_painel) for e in a_confirmar])
        )
    if not grupos:
        return None, 0
    subtitulo = (
        "dos editais triados como Avaliando ou Vamos participar"
        if criterio == "triados"
        else "dos aptos e a verificar (nenhum edital triado ainda)"
    )
    return _Bloco("Prazos críticos", subtitulo, grupos), total


def _bloco_novos(
    novos: list[EditalResumo], considerar_veredito: bool, url_painel: str | None
) -> _Bloco | None:
    if not novos:
        return None
    ordenados = sorted(
        novos,
        key=lambda e: (
            ORDEM_VEREDITO.get(e.veredito, 2) if considerar_veredito else 0,
            e.data_encerramento_proposta or datetime.max,
            e.id_publico,
        ),
    )
    itens = []
    for edital in ordenados[:LIMITE_NOVOS]:
        prazo = (
            f"encerra {_quando(edital.data_encerramento_proposta)}"
            if edital.data_encerramento_proposta
            else "data a confirmar"
        )
        itens.append(
            _Item(
                f"{veredito_curto(edital, considerar_veredito)} · {_orgao(edital)} · {prazo}",
                (_curto(edital.objeto),),
                link_do_edital(url_painel, edital.id_publico),
            )
        )
    if len(ordenados) > LIMITE_NOVOS:
        itens.append(_Item(f"e mais {len(ordenados) - LIMITE_NOVOS} no painel", (), None))
    return _Bloco(f"Novos desde o último resumo ({len(novos)})", None, [(None, itens)])


def _bloco_alterados(
    base: list[EditalResumo],
    fora: Sequence[EditalResumo],
    mudancas: Sequence[Mudanca] | None,
    url_painel: str | None,
) -> tuple[_Bloco | None, int]:
    """Editais com mudança, abertos ou não (`fora`: os que saíram dos abertos). As mudanças
    já vêm filtradas por relevância (`mudancas_desde`). Corta em 30.

    Sem registro de mudanças (`mudancas` None), o acompanhado que saiu dos abertos por situação
    anormal entra assim mesmo, com a situação atual."""
    por_edital: dict[tuple[str, str], list[Mudanca]] = {}
    for mudanca in sorted(mudancas or [], key=lambda m: m.momento):
        por_edital.setdefault((mudanca.fonte, mudanca.id_na_fonte), []).append(mudanca)
    vistos = {(e.fonte, e.id_na_fonte) for e in base}
    candidatos = [*base, *(e for e in fora if (e.fonte, e.id_na_fonte) not in vistos)]
    itens = []
    for edital in candidatos:
        lista = por_edital.get((edital.fonte, edital.id_na_fonte), [])
        saiu = fora_dos_abertos(edital)
        if not lista and not (saiu and mudancas is None):
            continue
        detalhes = [descrever_mudanca(m) for m in lista]
        if saiu and isinstance(edital, EditalDetalhe):
            detalhes.append(f"saiu dos abertos: {_curto(edital.situacao_nome, 60)}")
        estado = edital.triagem.estado if edital.triagem else None
        selo = f"[{ROTULOS_TRIAGEM[estado]}] " if estado in ROTULOS_TRIAGEM else ""
        itens.append(
            _Item(
                f"{selo}{_orgao(edital)}: {_curto(edital.objeto, 80)}",
                tuple(detalhes),
                link_do_edital(url_painel, edital.id_publico),
            )
        )
    if not itens:
        return None, 0
    total = len(itens)
    if total > LIMITE_ALTERADOS:
        itens = [
            *itens[:LIMITE_ALTERADOS],
            _Item(f"e mais {total - LIMITE_ALTERADOS} no painel", (), None),
        ]
    return _Bloco(f"Alterados ({total})", None, [(None, itens)]), total


def _bloco_falhas(falhas: Sequence[tuple[str, str]]) -> _Bloco | None:
    if not falhas:
        return None
    itens = [
        _Item(f"{fonte}: {MOTIVOS_FALHA.get(motivo, motivo)}", (), None) for fonte, motivo in falhas
    ]
    return _Bloco("Coleta com problema", None, [(None, itens)])


def _assunto(agora: datetime, prazos: int, novos: int, alterados: int, falhas: int) -> str:
    partes = []
    if prazos:
        partes.append(_plural(prazos, "prazo crítico", "prazos críticos"))
    if novos:
        partes.append(_plural(novos, "novo", "novos"))
    if alterados:
        partes.append(_plural(alterados, "alterado", "alterados"))
    if falhas:
        partes.append("coleta com problema")
    corpo = ", ".join(partes) if partes else "nada novo"
    return f"Radar {agora.astimezone(FUSO).strftime('%d/%m')}: {corpo}"


def _texto(titulo: str, blocos: list[_Bloco], vazio: str | None, url_painel: str | None) -> str:
    linhas = [titulo, ""]
    if vazio:
        linhas += [vazio, ""]
    for bloco in blocos:
        linhas.append(bloco.titulo.upper())
        if bloco.subtitulo:
            linhas.append(f"({bloco.subtitulo})")
        for rotulo, itens in bloco.grupos:
            if rotulo:
                linhas.append(f"{rotulo}:")
            for item in itens:
                linhas.append(f"- {item.linha}")
                linhas += [f"  {d}" for d in item.detalhes]
                if item.link:
                    linhas.append(f"  {item.link}")
        linhas.append("")
    if url_painel:
        linhas.append(f"Painel: {url_painel.rstrip('/')}/#/")
    linhas.append("Resumo automático do Radar de licitações.")
    return "\n".join(linhas) + "\n"


def _html(titulo: str, blocos: list[_Bloco], vazio: str | None, url_painel: str | None) -> str:
    e = html.escape
    partes = [
        '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">',
        f"<title>{e(titulo)}</title></head>",
        '<body style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#1a1a1a;'
        'max-width:680px;margin:0 auto;padding:16px">',
        f'<h1 style="font-size:18px">{e(titulo)}</h1>',
    ]
    if vazio:
        partes.append(f"<p>{e(vazio)}</p>")
    for bloco in blocos:
        partes.append(f'<h2 style="font-size:16px;margin-top:20px">{e(bloco.titulo)}</h2>')
        if bloco.subtitulo:
            partes.append(f'<p style="color:#555;margin-top:0">{e(bloco.subtitulo)}</p>')
        for rotulo, itens in bloco.grupos:
            if rotulo:
                partes.append(f'<h3 style="font-size:14px;margin-bottom:4px">{e(rotulo)}</h3>')
            partes.append('<ul style="padding-left:20px;margin-top:4px">')
            for item in itens:
                principal = (
                    f'<a href="{e(item.link)}">{e(item.linha)}</a>' if item.link else e(item.linha)
                )
                detalhes = "".join(
                    f'<br><span style="color:#555">{e(d)}</span>' for d in item.detalhes
                )
                partes.append(f'<li style="margin-bottom:6px">{principal}{detalhes}</li>')
            partes.append("</ul>")
    if url_painel:
        painel = f"{url_painel.rstrip('/')}/#/"
        partes.append(f'<p style="margin-top:24px"><a href="{e(painel)}">Abrir o painel</a></p>')
    partes.append(
        '<p style="color:#777;font-size:12px">Resumo automático do Radar de licitações.</p>'
    )
    partes.append("</body></html>")
    return "\n".join(partes) + "\n"


def montar_resumo(
    editais: Iterable[EditalResumo],
    agora: datetime,
    *,
    desde: datetime | None,
    considerar_veredito: bool,
    url_painel: str | None = None,
    falhas: Sequence[tuple[str, str]] = (),
    mudancas: Sequence[Mudanca] | None = None,
    editais_fora: Sequence[EditalResumo] = (),
) -> Resumo:
    """O e-mail do dia a partir da base dos abertos (a mesma do `GET /api/painel`).

    `desde` é o último envio (None: os novos do painel, últimos 3 dias). `mudancas` None quer
    dizer "não há registro de mudanças" (tabela ausente): o bloco some sem aviso.
    """
    base = [e for e in editais if not (e.triagem and e.triagem.estado == "nao_vamos")]
    acompanhados, criterio = selecionar_acompanhados(base, considerar_veredito)
    novos = [
        e
        for e in base
        if e.triagem is None
        and e.primeiro_visto_em is not None
        and (
            e.primeiro_visto_em > desde
            if desde is not None
            else eh_novo(e.primeiro_visto_em, agora)
        )
    ]
    bloco_prazos, prazos = _bloco_prazos(acompanhados, criterio, agora, url_painel)
    fora = [e for e in editais_fora if not (e.triagem and e.triagem.estado == "nao_vamos")]
    bloco_alterados, alterados = _bloco_alterados(base, fora, mudancas, url_painel)
    blocos = [
        b
        for b in (
            bloco_prazos,
            _bloco_novos(novos, considerar_veredito, url_painel),
            bloco_alterados,
            _bloco_falhas(falhas),
        )
        if b is not None
    ]
    titulo = f"Radar de licitações · resumo de {agora.astimezone(FUSO).strftime('%d/%m/%Y')}"
    vazio = None if blocos else "Nada novo desde o último resumo; coleta em dia."
    if not considerar_veredito:
        aviso = "Aderência indisponível: perfil não carregado."
        vazio = aviso if vazio is None else f"{vazio} {aviso}"
    return Resumo(
        assunto=_assunto(agora, prazos, len(novos), alterados, len(falhas)),
        texto=_texto(titulo, blocos, vazio, url_painel),
        html=_html(titulo, blocos, vazio, url_painel),
        prazos=prazos,
        novos=len(novos),
        alterados=alterados,
        falhas=len(falhas),
        acompanhados=acompanhados,
    )


# ---------- Banco: trava de envio e mudanças ----------


def ultimo_envio(sessao: Session, destinatario: str | None = None) -> datetime | None:
    """O último `enviado_em` (do destinatário; sem ele, de qualquer um)."""
    consulta = select(func.max(ResumoEnviado.enviado_em))
    if destinatario is not None:
        consulta = consulta.where(ResumoEnviado.destinatario == destinatario)
    return sessao.scalar(consulta)


def reservar_envio(sessao: Session, dia: date, destinatario: str, agora: datetime) -> bool:
    """Insere a linha do dia; False se já existe (outro envio do dia). Sem commit.

    Duas execuções ao mesmo tempo: a segunda espera o commit da primeira na chave primária e
    recebe False; se a primeira desfizer (falha do SES), a segunda segue e envia.
    """
    resultado = sessao.execute(
        insert(ResumoEnviado)
        .values(dia=dia, destinatario=destinatario, enviado_em=agora)
        .on_conflict_do_nothing(index_elements=["dia", "destinatario"])
        .returning(ResumoEnviado.dia)
    )
    return resultado.first() is not None


def marcar_id_mensagem(sessao: Session, dia: date, destinatario: str, id_mensagem: str) -> None:
    linha = sessao.get(ResumoEnviado, (dia, destinatario))
    if linha is not None:
        linha.id_mensagem = id_mensagem or None


def mudancas_desde(sessao: Session, desde: datetime) -> list[Mudanca] | None:
    """As mudanças relevantes de `edital_mudanca` depois de `desde`; None se a tabela não
    existe (a frente "o que mudou" ainda não entrou): o resumo segue sem o bloco.

    Com a coluna booleana `relevante` (a da frente "o que mudou"), vale só ela: a reabertura
    ("Divulgada no PNCP" de novo) é relevante lá e não casaria com o regex. Sem a coluna, a
    reserva é `mudanca_relevante`."""
    if sessao.scalar(text("SELECT to_regclass('edital_mudanca')")) is None:
        return None
    tem_relevante = sessao.scalar(
        text(
            "SELECT EXISTS (SELECT FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'edital_mudanca' "
            "AND column_name = 'relevante')"
        )
    )
    filtro = " AND relevante" if tem_relevante else ""
    linhas: Any = sessao.execute(
        text(
            "SELECT fonte, id_na_fonte, momento, campo, valor_anterior, valor_novo "
            f"FROM edital_mudanca WHERE momento > :desde{filtro} ORDER BY momento"
        ),
        {"desde": desde},
    )
    mudancas = [Mudanca(*linha) for linha in linhas]
    return mudancas if tem_relevante else [m for m in mudancas if mudanca_relevante(m)]


def editais_das_mudancas(
    sessao: Session,
    criterios: Criterios,
    mudancas: Sequence[Mudanca] | None,
    conhecidos: Iterable[tuple[str, str]],
    modelo: str | None,
    agora: datetime,
) -> list[EditalDetalhe]:
    """Os editais das mudanças que não estão em `conhecidos` (a base dos abertos), sem o filtro
    de aberto: o suspenso, revogado ou anulado não some do bloco "Alterados".

    Entra o acompanhado (Avaliando/Vamos participar) e o sem triagem que casa com as linhas e
    UFs do filtro; o "Não vamos" fica fora. Uma consulta só, já nas UFs (a coleta do PNCP é
    nacional); fora dos abertos, só com prazo nulo ou de até 7 dias atrás."""
    vistos = set(conhecidos)
    chaves = [
        chave
        for chave in dict.fromkeys((m.fonte, m.id_na_fonte) for m in mudancas or [])
        if chave not in vistos
    ]
    corte = (agora - JANELA_FORA_DOS_ABERTOS).astimezone(FUSO).replace(tzinfo=None)
    achados: list[EditalDetalhe] = []
    for edital in obter_editais_nas_ufs(sessao, chaves, criterios, modelo):
        estado = edital.triagem.estado if edital.triagem else None
        if not (estado in ESTADOS_ACOMPANHADOS or (estado is None and edital.linhas)):
            continue
        prazo = edital.data_encerramento_proposta
        if fora_dos_abertos(edital) and prazo is not None and prazo < corte:
            continue
        achados.append(edital)
    return achados


def inicio_padrao(agora: datetime) -> datetime:
    """Sem envio anterior: as mudanças do último dia."""
    return agora - timedelta(days=1)
