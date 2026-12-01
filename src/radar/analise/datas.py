"""Datas e horas escritas num trecho de edital. Código puro: a data nunca vem do modelo."""

import re
import unicodedata
from datetime import date

_MESES = (
    "janeiro",
    "fevereiro",
    "marco",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)
# Com ponto só vale ano de 4 dígitos: "10.1.25" é número de item, não data.
_DATA_NUMERICA = re.compile(
    r"(?<![\d/.])(\d{1,2})(?:/(\d{1,2})/(\d{4}|\d{2})|\.(\d{1,2})\.(\d{4}))(?![\d/])"
)
_DATA_POR_EXTENSO = re.compile(rf"(?<!\d)(\d{{1,2}})o? de ({'|'.join(_MESES)}) de (\d{{4}})(?!\d)")
# "09:00", "9h", "14h30min", "08h00m", "10:00:00". "12 horas" e "24 h" (duração) não são hora
# do dia. Colada nos dois-pontos do rótulo ("sessão pública:10h", Sanepar OE-299/26) vale; os
# dois-pontos depois de algarismo ("10:00:00", segundos) não.
_HORA = re.compile(
    r"(?<![\d/.,])(?<!\d:)([01]?\d|2[0-3])\s?(?:h|:)\s?([0-5]\d)?(?:min|m)?(?![\da-z/])"
)


def _plano(texto: str) -> str:
    """Minúsculo, sem acento e com espaços colapsados."""
    decomposto = unicodedata.normalize("NFKD", texto)
    sem = "".join(c for c in decomposto if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", sem)


def _data(ano: int, mes: int, dia: int) -> date | None:
    if ano < 100:
        ano += 2000
    if not 2000 <= ano <= 2100:
        return None
    try:
        return date(ano, mes, dia)
    except ValueError:
        return None


def datas_do_texto(texto: str) -> list[date]:
    """As datas distintas escritas no texto ("10/12/2026", "10.12.2026", "10 de dezembro de
    2026"), na ordem em que aparecem."""
    plano = _plano(texto)
    achadas: list[tuple[int, date | None]] = []
    for m in _DATA_NUMERICA.finditer(plano):
        mes, ano = (m.group(2), m.group(3)) if m.group(2) else (m.group(4), m.group(5))
        achadas.append((m.start(), _data(int(ano), int(mes), int(m.group(1)))))
    for m in _DATA_POR_EXTENSO.finditer(plano):
        mes_numero = _MESES.index(m.group(2)) + 1
        achadas.append((m.start(), _data(int(m.group(3)), mes_numero, int(m.group(1)))))
    datas: list[date] = []
    for _, data in sorted(achadas, key=lambda par: par[0]):
        if data is not None and data not in datas:
            datas.append(data)
    return datas


def horas_do_texto(texto: str) -> list[str]:
    """As horas do dia distintas escritas no texto, como "HH:MM"."""
    plano = _plano(texto)
    # As datas saem antes: "10.12.2026" e "10/12/2026" não têm hora dentro.
    plano = _DATA_POR_EXTENSO.sub(" ", _DATA_NUMERICA.sub(" ", plano))
    horas: list[str] = []
    for m in _HORA.finditer(plano):
        hora = f"{int(m.group(1)):02d}:{m.group(2) or '00'}"
        if hora not in horas:
            horas.append(hora)
    return horas
