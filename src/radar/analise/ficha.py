"""Ficha de risco e caixa de uma análise gravada, pronta para a API: texto em pt-BR de cada
item e prazos do processo com data ISO. Só leitura; nada aqui entra no veredito."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from radar.analise.exigencias import ItemRisco, PrazoProcesso

# Os editais dão a hora de Brasília, que não tem horário de verão desde 2019.
FUSO_BRASILIA = "-03:00"

_TIPOS: dict[str, dict[str, str]] = {
    "penalidade": {"multa": "Multa", "rescisao": "Rescisão", "outra": "Penalidade"},
    "mobilizacao": {
        "prazo": "Prazo para iniciar",
        "equipe": "Equipe mínima",
        "equipamento": "Equipamento mínimo",
        "veiculo": "Veículos",
    },
    "exigencia_operacional": {
        "aplicativo": "Aplicativo ou sistema",
        "gps": "GPS ou rastreamento",
        "relatorio": "Relatórios",
        "sla": "Prazo de atendimento",
        "produtividade": "Produtividade mínima",
        "quilometragem": "Quilometragem",
    },
    "criterio_julgamento": {
        "menor_preco": "Menor preço",
        "maior_desconto": "Maior desconto",
        "tecnica_e_preco": "Técnica e preço",
        "melhor_tecnica": "Melhor técnica",
        "maior_lance": "Maior lance",
        "maior_retorno_economico": "Maior retorno econômico",
    },
    "modo_disputa": {
        "aberto": "Aberto",
        "fechado": "Fechado",
        "aberto_fechado": "Aberto e fechado",
        "fechado_aberto": "Fechado e aberto",
    },
}
_DATA_BASE = {
    "orcamento": "data do orçamento",
    "proposta": "data da proposta",
    "assinatura": "assinatura do contrato",
}


def _br(numero: Decimal) -> str:
    return f"{numero.normalize():f}".replace(".", ",")


def _medida(item: ItemRisco) -> str:
    """ "30 dias", "0,5%", "4 equipes"; vazio sem número."""
    if item.numero is None:
        return ""
    if item.unidade == "%":
        return f"{_br(item.numero)}%"
    return f"{_br(item.numero)} {item.unidade}".strip()


def texto_do_risco(item: ItemRisco) -> str:
    """Uma linha em pt-BR para o item; o trecho literal vai ao lado, na API."""
    medida = _medida(item)
    if item.campo == "pagamento":
        prazo = f"prazo de {medida}" if medida else ""
        return "; ".join(p for p in (item.descricao, prazo) if p) or "Condição de pagamento"
    if item.campo == "reajuste":
        partes = [f"Reajuste pelo {item.descricao}" if item.descricao else "Reajuste"]
        if medida:
            partes.append(f"a cada {medida}")
        if item.tipo in _DATA_BASE:
            partes.append(f"data-base: {_DATA_BASE[item.tipo]}")
        return ", ".join(partes)
    if item.campo == "bdi_referencia":
        return f"BDI de referência: {medida}" if medida else "BDI de referência"
    rotulo = _TIPOS.get(item.campo, {}).get(item.tipo, item.tipo)
    if item.campo == "penalidade" and item.descricao:
        rotulo = item.descricao
    return f"{rotulo}: {medida}" if medida else rotulo


@dataclass(frozen=True)
class RiscoLido:
    item: ItemRisco
    texto: str


def data_hora_iso(data: date | None, hora: str | None) -> str | None:
    """ "2026-12-10T09:30:00-03:00" quando há data e hora; senão None (a data vai à parte)."""
    if data is None or hora is None:
        return None
    return f"{data.isoformat()}T{hora}:00{FUSO_BRASILIA}"


def ler_ficha(exigencias: dict[str, Any]) -> tuple[list[RiscoLido], list[PrazoProcesso]]:
    """Riscos e prazos do JSON gravado em `analise_edital.exigencias`. Análise antiga (sem os
    campos) devolve listas vazias; item que não valida (campo de um vocabulário futuro, depois
    de um rollback) é pulado sozinho: a ficha é informativa e não derruba a resposta da
    análise nem perde os outros itens."""
    riscos: list[ItemRisco] = []
    prazos: list[PrazoProcesso] = []
    brutos_riscos, brutos_prazos = exigencias.get("riscos"), exigencias.get("prazos_processo")
    for bruto in brutos_riscos if isinstance(brutos_riscos, list) else []:
        try:
            riscos.append(ItemRisco.model_validate(bruto))
        except ValidationError:
            continue
    for bruto in brutos_prazos if isinstance(brutos_prazos, list) else []:
        try:
            prazos.append(PrazoProcesso.model_validate(bruto))
        except ValidationError:
            continue
    return [RiscoLido(r, texto_do_risco(r)) for r in riscos], prazos
