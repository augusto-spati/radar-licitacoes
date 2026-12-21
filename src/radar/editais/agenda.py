"""Agenda dos prazos em iCalendar (RFC 5545), escrita à mão (sem dependência nova).

Um `VEVENT` por prazo conhecido dos editais acompanhados: o encerramento das propostas (da
fonte) e, se a análise trouxer (`exigencias.prazos_processo`, da frente de campos de IA),
sessão, visita técnica, impugnação e esclarecimento com data escrita no edital. Prazo relativo
("até 3 dias úteis antes da abertura") não vira evento: nada de prazo legal calculado.

Horários do banco são de Brasília sem fuso; no arquivo vão em UTC (`...Z`), o que dispensa o
bloco `VTIMEZONE`. O `UID` é estável por edital e tipo de prazo, e o `SEQUENCE` cresce com a
`data_atualizacao` do edital: data que mudou move o evento em vez de duplicá-lo.
"""

import hashlib
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from urllib.parse import quote

from sqlalchemy import column, select, table, tuple_
from sqlalchemy.dialects.postgresql import JSONB, distinct_on
from sqlalchemy.orm import Session

from radar.editais.filtro import (
    FUSO,
    Criterios,
    EditalDetalhe,
    EditalResumo,
    Recorte,
    filtrar,
    obter_edital,
)
from radar.editais.modelos import Edital

ESTADOS_ACOMPANHADOS = ("avaliando", "participar")
VEREDITOS_SEM_TRIAGEM = ("apto", "verificar")
DURACAO_EVENTO = timedelta(minutes=30)
ALARMES_ENCERRAMENTO = (timedelta(days=3), timedelta(days=1))
_EPOCA_SEQUENCIA = datetime(2020, 1, 1)
LIMITE_OCTETOS = 75
# Acompanhado que saiu dos abertos com situação anormal continua na agenda (cancelado) e no
# resumo até uma semana depois do prazo.
JANELA_FORA_DOS_ABERTOS = timedelta(days=7)
# Situação "anormal" (texto original da fonte, sem acento): suspensão, revogação, anulação,
# cancelamento, adiamento, impugnação, republicação, deserta, fracassada, retificação. A marcha
# natural (divulgada, em julgamento, encerrada, homologada) não conta.
_SITUACAO_ANORMAL = re.compile(
    r"suspens|revog|anul|cancel|adia|impugn|republic|desert|fracass|retific|sem efeito"
)
_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

ROTULOS_PRAZO = {
    "encerramento": "Encerramento das propostas",
    "sessao": "Sessão pública",
    "visita_tecnica": "Visita técnica",
    "impugnacao": "Prazo de impugnação",
    "esclarecimento": "Prazo de esclarecimento",
}

# Prazo lido pela IA sem acerto medido: vai na descrição do evento.
AVISO_PRAZO_LIDO = "Data lida pela IA no edital, ainda não conferida: confira no edital."

# `editais` não importa `analise`: lê só o JSONB `exigencias` da análise mais nova.
_ANALISE = table(
    "analise_edital",
    column("id"),
    column("fonte"),
    column("id_na_fonte"),
    column("modelo"),
    column("criada_em"),
    column("exigencias", JSONB),
)


@dataclass(frozen=True)
class Evento:
    uid: str
    titulo: str
    descricao: str
    # datetime: Brasília sem fuso (ou com fuso); date: dia inteiro.
    inicio: datetime | date
    sequencia: int = 0
    url: str | None = None
    # Último dia (inclusive) de um evento de dia inteiro com período (visita "de 01/12 a 05/12").
    fim: date | None = None
    alarmes: tuple[timedelta, ...] = field(default_factory=tuple)
    # STATUS:CANCELLED (edital suspenso, revogado, anulado...): o evento sai do calendário de
    # quem importou, em vez de ficar lá com a data velha.
    cancelado: bool = False
    # Chave de `ROTULOS_PRAZO` (vazio em evento montado à mão): o quadro de acompanhamento lê.
    tipo: str = ""


def situacao_anormal(situacao: str | None) -> bool:
    """A situação da fonte foge da marcha natural (suspensa, revogada, anulada, adiada...)."""
    if not situacao:
        return False
    decomposto = unicodedata.normalize("NFKD", situacao)
    plano = "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()
    return _SITUACAO_ANORMAL.search(plano) is not None


def fora_dos_abertos(edital: EditalResumo) -> bool:
    """Edital (detalhe) que já não está aberto na fonte."""
    return isinstance(edital, EditalDetalhe) and edital.situacao_normalizada != "aberta"


def acompanhados_fora_dos_abertos(
    sessao: Session, criterios: Criterios, agora: datetime, modelo: str | None
) -> list[EditalDetalhe]:
    """Triados Avaliando/Vamos participar que saíram dos abertos por situação anormal
    (suspenso, revogado, anulado, adiado...), com prazo até uma semana atrás ou nulo.

    A base do painel só tem abertos: sem isto o edital que o diretor ia disputar sumiria do
    resumo e da agenda sem aviso.
    """
    recorte = Recorte(triagens=frozenset(ESTADOS_ACOMPANHADOS))
    triados = filtrar(
        sessao,
        criterios,
        agora,
        somente_abertos=False,
        limite=None,
        modelo_analise=modelo,
        recorte=recorte,
    )
    corte = (agora - JANELA_FORA_DOS_ABERTOS).astimezone(FUSO).replace(tzinfo=None)
    achados: list[EditalDetalhe] = []
    for resumo in triados:
        prazo = resumo.data_encerramento_proposta
        if prazo is not None and prazo < corte:
            continue
        detalhe = obter_edital(sessao, resumo.fonte, resumo.id_na_fonte, criterios, modelo)
        if (
            detalhe is not None
            and detalhe.situacao_normalizada != "aberta"
            and situacao_anormal(detalhe.situacao_nome)
        ):
            achados.append(detalhe)
    return achados


def selecionar_acompanhados(
    editais: Iterable[EditalResumo], considerar_veredito: bool
) -> tuple[list[EditalResumo], str]:
    """Os editais triados como Avaliando ou Vamos participar e o critério usado.

    Sem nenhum triado, com perfil real, vale apto e verificar sem triagem (critério
    "aptos"). Com perfil de exemplo e sem triagem: nenhum (o veredito não vale nada).
    """
    lista = list(editais)
    triados = [e for e in lista if e.triagem and e.triagem.estado in ESTADOS_ACOMPANHADOS]
    if triados:
        return triados, "triados"
    if not considerar_veredito:
        return [], "nenhum"
    return [e for e in lista if e.triagem is None and e.veredito in VEREDITOS_SEM_TRIAGEM], "aptos"


def link_do_edital(url_painel: str | None, id_publico: str) -> str | None:
    """`<painel>/#/edital/<id>` (o front usa HashRouter); None sem endereço do painel."""
    if not url_painel:
        return None
    return f"{url_painel.rstrip('/')}/#/edital/{quote(id_publico, safe='~')}"


def _uid(id_publico: str, tipo: str) -> str:
    resumo = hashlib.sha256(id_publico.encode("utf-8")).hexdigest()[:24]
    return f"{tipo}-{resumo}@radar-licitacoes"


def _sequencia(atualizado: datetime | None) -> int:
    """Minutos desde 2020 da última atualização do edital: cresce quando a fonte muda."""
    if atualizado is None:
        return 0
    ingenuo = atualizado.astimezone(FUSO).replace(tzinfo=None) if atualizado.tzinfo else atualizado
    return max(0, int((ingenuo - _EPOCA_SEQUENCIA).total_seconds() // 60))


def _hora(texto: Any) -> time | None:
    if not isinstance(texto, str):
        return None
    horas, _, minutos = texto.strip().partition(":")
    try:
        return time(int(horas), int(minutos or 0))
    except ValueError:
        return None


def _data(texto: Any) -> date | None:
    if not isinstance(texto, str):
        return None
    try:
        return date.fromisoformat(texto[:10])
    except ValueError:
        return None


def eventos_do_edital(
    edital: EditalResumo,
    prazos_processo: Sequence[Any] = (),
    atualizado: datetime | None = None,
    url_painel: str | None = None,
    prazos_medidos: bool = False,
) -> list[Evento]:
    """Os eventos de um edital. `prazos_processo` é a lista crua do JSONB (pode faltar).

    Edital fora dos abertos (`fora_dos_abertos`) sai com os eventos cancelados. Sem acerto
    medido da leitura dos prazos (`prazos_medidos`, do `[campos_medidos]` de config/ia.toml),
    o evento do prazo lido pela IA diz no título e na descrição que é a conferir."""
    cancelado = fora_dos_abertos(edital)
    link = link_do_edital(url_painel, edital.id_publico)
    sequencia = _sequencia(atualizado)
    cabecalho = f"{edital.orgao_nome}{f' ({edital.uf})' if edital.uf else ''}"
    descricao = "\n".join(
        parte for parte in (cabecalho, edital.objeto, link or edital.link_origem or "") if parte
    )
    curto = edital.objeto if len(edital.objeto) <= 80 else edital.objeto[:79].rstrip() + "…"
    eventos: list[Evento] = []
    encerramento = edital.data_encerramento_proposta
    if encerramento is not None and not edital.prazo_a_confirmar:
        eventos.append(
            Evento(
                uid=_uid(edital.id_publico, "encerramento"),
                titulo=f"{ROTULOS_PRAZO['encerramento']}: {edital.orgao_nome} · {curto}",
                descricao=descricao,
                inicio=encerramento,
                sequencia=sequencia,
                url=link,
                alarmes=() if cancelado else ALARMES_ENCERRAMENTO,
                cancelado=cancelado,
                tipo="encerramento",
            )
        )
    vistos: dict[str, int] = {}
    for prazo in prazos_processo:
        if not isinstance(prazo, dict):
            continue
        tipo = prazo.get("tipo")
        dia = _data(prazo.get("data"))
        if tipo not in ROTULOS_PRAZO or tipo == "encerramento" or dia is None:
            continue
        hora = _hora(prazo.get("hora"))
        inicio: datetime | date = dia if hora is None else datetime.combine(dia, hora)
        # A sessão costuma ser o próprio encerramento: não repete o evento.
        if tipo == "sessao" and encerramento is not None and inicio == encerramento:
            continue
        indice = vistos.get(tipo, 0)
        vistos[tipo] = indice + 1
        fim = _data(prazo.get("data_fim")) if hora is None else None
        rotulo = ROTULOS_PRAZO[tipo] if prazos_medidos else f"{ROTULOS_PRAZO[tipo]} (a conferir)"
        eventos.append(
            Evento(
                uid=_uid(edital.id_publico, tipo if indice == 0 else f"{tipo}{indice + 1}"),
                titulo=f"{rotulo}: {edital.orgao_nome} · {curto}",
                descricao=descricao if prazos_medidos else f"{AVISO_PRAZO_LIDO}\n{descricao}",
                inicio=inicio,
                sequencia=sequencia,
                url=link,
                fim=fim if fim is not None and fim >= dia else None,
                cancelado=cancelado,
                tipo=tipo,
            )
        )
    return eventos


def complementos_da_agenda(
    sessao: Session, chaves: Sequence[tuple[str, str]], modelo: str | None
) -> tuple[dict[tuple[str, str], datetime], dict[tuple[str, str], list[Any]]]:
    """`data_atualizacao` de cada edital e os `prazos_processo` da análise mais nova do modelo.

    Análise sem a chave (anterior à frente de campos de IA) devolve lista vazia.
    """
    if not chaves:
        return {}, {}
    atualizados = {
        (fonte, id_na_fonte): atualizado
        for fonte, id_na_fonte, atualizado in sessao.execute(
            select(Edital.fonte, Edital.id_na_fonte, Edital.data_atualizacao).where(
                tuple_(Edital.fonte, Edital.id_na_fonte).in_(list(chaves))
            )
        )
    }
    prazos: dict[tuple[str, str], list[Any]] = {}
    if modelo is not None:
        consulta = (
            select(
                _ANALISE.c.fonte,
                _ANALISE.c.id_na_fonte,
                _ANALISE.c.exigencias["prazos_processo"].label("prazos"),
            )
            .where(
                tuple_(_ANALISE.c.fonte, _ANALISE.c.id_na_fonte).in_(list(chaves)),
                _ANALISE.c.modelo == modelo,
            )
            .ext(distinct_on(_ANALISE.c.fonte, _ANALISE.c.id_na_fonte))
            .order_by(
                _ANALISE.c.fonte,
                _ANALISE.c.id_na_fonte,
                _ANALISE.c.criada_em.desc(),
                _ANALISE.c.id.desc(),
            )
        )
        for fonte, id_na_fonte, lista in sessao.execute(consulta):
            prazos[(fonte, id_na_fonte)] = lista if isinstance(lista, list) else []
    return atualizados, prazos


def eventos_da_agenda(
    sessao: Session,
    editais: Sequence[EditalResumo],
    modelo: str | None,
    url_painel: str | None,
    prazos_medidos: bool = False,
) -> list[Evento]:
    """Os eventos de `editais` (já escolhidos por `selecionar_acompanhados`)."""
    chaves = [(e.fonte, e.id_na_fonte) for e in editais]
    atualizados, prazos = complementos_da_agenda(sessao, chaves, modelo)
    eventos: list[Evento] = []
    for edital in editais:
        chave = (edital.fonte, edital.id_na_fonte)
        eventos.extend(
            eventos_do_edital(
                edital, prazos.get(chave, []), atualizados.get(chave), url_painel, prazos_medidos
            )
        )
    return eventos


# ---------- Serialização RFC 5545 ----------


def escapar_texto(valor: str) -> str:
    """TEXT (RFC 5545 3.3.11): barra, ponto e vírgula, vírgula e quebra de linha; os outros
    caracteres de controle (proibidos em TEXT, salvo HTAB) viram espaço."""
    return (
        _CONTROLE.sub(" ", valor.replace("\r\n", "\n"))
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def dobrar_linha(linha: str) -> str:
    """Dobra em linhas de até 75 octetos (UTF-8), sem partir caractere; a continuação começa
    com um espaço, que conta nos 75."""
    if len(linha.encode("utf-8")) <= LIMITE_OCTETOS:
        return linha
    partes: list[str] = []
    atual: list[str] = []
    tamanho = 0
    for caractere in linha:
        octetos = len(caractere.encode("utf-8"))
        if tamanho + octetos > LIMITE_OCTETOS:
            partes.append("".join(atual))
            atual, tamanho = [" "], 1
        atual.append(caractere)
        tamanho += octetos
    partes.append("".join(atual))
    return "\r\n".join(partes)


def _utc(momento: datetime) -> str:
    com_fuso = momento if momento.tzinfo else momento.replace(tzinfo=FUSO)
    return com_fuso.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _duracao_negativa(antes: timedelta) -> str:
    if antes.seconds == 0:
        return f"-P{antes.days}D"
    return f"-PT{int(antes.total_seconds() // 60)}M"


def _linhas_evento(evento: Evento, carimbo: str) -> list[str]:
    linhas = [
        "BEGIN:VEVENT",
        f"UID:{evento.uid}",
        f"DTSTAMP:{carimbo}",
        f"SEQUENCE:{evento.sequencia}",
    ]
    if isinstance(evento.inicio, datetime):
        linhas.append(f"DTSTART:{_utc(evento.inicio)}")
        linhas.append(f"DTEND:{_utc(evento.inicio + DURACAO_EVENTO)}")
    else:
        ultimo = evento.fim or evento.inicio
        linhas.append(f"DTSTART;VALUE=DATE:{evento.inicio.strftime('%Y%m%d')}")
        linhas.append(f"DTEND;VALUE=DATE:{(ultimo + timedelta(days=1)).strftime('%Y%m%d')}")
    linhas.append(f"SUMMARY:{escapar_texto(evento.titulo)}")
    if evento.descricao:
        linhas.append(f"DESCRIPTION:{escapar_texto(evento.descricao)}")
    if evento.url:
        linhas.append(f"URL:{evento.url}")
    if evento.cancelado:
        linhas.append("STATUS:CANCELLED")
    linhas.append("TRANSP:TRANSPARENT")
    for antes in evento.alarmes:
        linhas += [
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{escapar_texto(evento.titulo)}",
            f"TRIGGER:{_duracao_negativa(antes)}",
            "END:VALARM",
        ]
    linhas.append("END:VEVENT")
    return linhas


def gerar_ics(eventos: Iterable[Evento], agora: datetime) -> str:
    """O VCALENDAR inteiro, com CRLF e linhas dobradas."""
    carimbo = _utc(agora)
    linhas = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//radar-licitacoes//agenda de prazos//PT-BR",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escapar_texto('Radar de licitações: prazos')}",
        "X-WR-TIMEZONE:America/Sao_Paulo",
    ]
    for evento in eventos:
        linhas += _linhas_evento(evento, carimbo)
    linhas.append("END:VCALENDAR")
    return "".join(dobrar_linha(linha) + "\r\n" for linha in linhas)
