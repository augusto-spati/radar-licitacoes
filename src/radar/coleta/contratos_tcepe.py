"""Contratos da Compesa pelo TCE-PE (dados abertos "Remessa"), na mesma tabela `contrato`.

A Compesa é estatal e não publica contratos no PNCP. O TCE-PE devolve numa chamada só
(`Remessa_InstrumentoJuridico!json?unidadeJurisdicionadaId=802`, ~2,7 MB, 3.238 instrumentos em
2026-11-30) todos os instrumentos da companhia com `DataInicioVigencia` e `DataFimVigencia`.

Fica: contrato (não ata de registro de preço, convênio, acordo ou termo de colaboração), em
execução ou suspenso, de natureza que não seja "Compras", com fim de vigência e objeto que casa
com as linhas do filtro de contratos (as mesmas regras de termos e contexto do PNCP). A
contratada vem de `Remessa_InstrumentoJuridicoParticipantes` (uma requisição por contrato, só
para os que ainda não têm, até o limite da rodada).

A vigência é a informada pela Compesa ao tribunal; o radar não lê aditivos aqui, então a página
mostra a data como "a confirmar" (`termos_consultados_em` fica nulo e a rodada de termos do PNCP
não toca estas linhas, que têm `fonte = 'tcepe'`).

Cortesia: o `ClienteTcepe` (UA do projeto, uma requisição por vez); aqui com 2 s entre elas.
"""

import logging
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from radar.coleta.contratos_pncp import CriteriosContrato, linhas_do_objeto
from radar.coleta.historico import _normalizar
from radar.coleta.modelos import Contrato
from radar.coleta.tcepe import ClienteTcepe, ErroTcepe, link_tcepe

logger = logging.getLogger(__name__)

FONTE = "tcepe"
FONTE_CONTRATOS_TCEPE = "tcepe_compesa"
PAUSA_TCEPE_CONTRATOS = 2.0
UJ_COMPESA = 802
CNPJ_COMPESA = "09769035000164"
NOME_COMPESA = "Companhia Pernambucana de Saneamento - COMPESA"
UF_COMPESA = "PE"
PESSOA_FISICA = "Pessoa física"
PREFIXO_ID = "tcepe:"

# Tipos de instrumento que são contrato (o resto é ata, convênio, acordo, termo com OSC).
TIPOS_CONTRATO = frozenset({"contrato com pc / arp", "contrato com arp (ug nao participante)"})
ESTAGIOS_VIGENTES = frozenset({"em execucao", "suspenso"})
NATUREZAS_EXCLUIDAS = frozenset({"compras", "obras"})
# Na Compesa, "redes" só conta com serviço contínuo no objeto: "SISTEMA DE ABASTECIMENTO DE
# ÁGUA" e "ADUTORA" sozinhos são obra/implantação, não a licitação de serviço que interessa.
CONTEXTO_REDES_COMPESA = frozenset({"manutencao", "operacao", "ligacao"})
# Abaixo disto (fração das linhas tcepe já gravadas) a leitura é tratada como parcial.
FRACAO_MINIMA_LEITURA = 0.8


def _chave(texto: Any) -> str:
    """Minúsculas sem acento, para comparar os nomes do TCE-PE (que podem vir com "?")."""
    if not isinstance(texto, str):
        return ""
    sem_acento = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in sem_acento if not unicodedata.combining(c)).casefold().strip()


def _data(valor: Any) -> date | None:
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        return date.fromisoformat(valor.strip()[:10])
    except ValueError:
        return None


def _decimal(valor: Any) -> Decimal | None:
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        numero = Decimal(valor.strip())
    except InvalidOperation:
        return None
    return numero if numero > 0 else None


def _texto(valor: Any) -> str | None:
    return valor.strip() if isinstance(valor, str) and valor.strip() else None


def interpretar_instrumento(
    bruto: dict[str, Any], criterios: CriteriosContrato
) -> dict[str, Any] | None:
    """Linha de `contrato` do instrumento do TCE-PE, ou None se ele fica de fora."""
    if UF_COMPESA not in criterios.ufs:
        return None
    if _chave(bruto.get("tipoInstrumentoJuridicoNome")) not in TIPOS_CONTRATO:
        return None
    if _chave(bruto.get("estagioInstrumentoJuridicoNome")) not in ESTAGIOS_VIGENTES:
        return None
    if _chave(bruto.get("naturezaNome")) in NATUREZAS_EXCLUIDAS:
        return None
    fim = _data(bruto.get("DataFimVigencia"))
    objeto = _texto(bruto.get("Objeto"))
    if fim is None or objeto is None:
        return None
    linhas = linhas_do_objeto(objeto, criterios)
    if (
        linhas
        and "redes" in linhas
        and not CONTEXTO_REDES_COMPESA & set(_normalizar(objeto).split())
    ):
        linhas = [nome for nome in linhas if nome != "redes"] or None
    if linhas is None:
        return None
    instrumento = _texto(bruto.get("instrumentoJuridicoId"))
    ano = _texto(bruto.get("Ano"))
    if not (instrumento and instrumento.isdigit() and ano and ano.isdigit()):
        logger.warning("contrato_tcepe_sem_chave", extra={"instrumento": instrumento})
        return None
    numero = _texto(bruto.get("Numero"))
    processo = _texto(bruto.get("NumeroProcessoContratacao"))
    ano_processo = _texto(bruto.get("AnoProcessoContratacao"))
    return {
        "id_pncp": f"{PREFIXO_ID}{instrumento}",
        "fonte": FONTE,
        "orgao_cnpj": CNPJ_COMPESA,
        "orgao_nome": NOME_COMPESA,
        "unidade_nome": _texto(bruto.get("unidadeJurisdicionadaNome")),
        "uf": UF_COMPESA,
        "municipio": None,
        "ano": int(ano),
        "sequencial": int(instrumento),
        "numero": f"{numero}/{ano}" if numero else None,
        "tipo": _texto(bruto.get("tipoInstrumentoJuridicoNome")),
        "categoria": _texto(bruto.get("naturezaNome")),
        "id_compra": f"{processo}/{ano_processo}" if processo and ano_processo else None,
        "objeto": objeto,
        "valor_global": _decimal(bruto.get("ValorGlobalAtualizado")),
        "valor_acumulado": None,
        "data_assinatura": _data(bruto.get("DataAssinatura")),
        "vigencia_inicio": _data(bruto.get("DataInicioVigencia")),
        "vigencia_fim": fim,
        "data_publicacao": None,
        "linhas": linhas,
        "bruto": bruto,
    }


# Campos que a releitura atualiza; a contratada (lida à parte) e o `primeiro_visto_em` ficam.
_CAMPOS_DO_REGISTRO = (
    "fonte",
    "orgao_cnpj",
    "orgao_nome",
    "unidade_nome",
    "uf",
    "ano",
    "sequencial",
    "numero",
    "tipo",
    "categoria",
    "id_compra",
    "objeto",
    "valor_global",
    "data_assinatura",
    "vigencia_inicio",
    "vigencia_fim",
    "linhas",
    "bruto",
)


def gravar_instrumentos(sessao: Session, linhas: list[dict[str, Any]], agora: datetime) -> int:
    """Upsert por `id_pncp` sem apagar a contratada já lida."""
    unicos = {linha["id_pncp"]: linha for linha in linhas}
    if not unicos:
        return 0
    valores = [
        {**linha, "primeiro_visto_em": agora, "atualizado_em": agora} for linha in unicos.values()
    ]
    comando = pg_insert(Contrato).values(valores)
    comando = comando.on_conflict_do_update(
        index_elements=[Contrato.id_pncp],
        set_={
            **{c: comando.excluded[c] for c in _CAMPOS_DO_REGISTRO},
            "atualizado_em": comando.excluded.atualizado_em,
        },
    )
    sessao.execute(comando)
    return len(valores)


def _contratada(participantes: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    """O primeiro participante PJ; pessoa física vira "Pessoa física" (sem nome nem CPF)."""
    for p in participantes:
        documento = _texto(p.get("participanteDocumento"))
        nome = _texto(p.get("participanteNome"))
        if documento and documento.isdigit() and len(documento) == 14 and nome:
            return documento, nome
    if participantes:
        return None, PESSOA_FISICA
    return None, None


@dataclass
class ResumoTcepe:
    lidos: int = 0
    gravados: int = 0
    contratadas: int = 0
    apagados: int = 0
    falhas: int = 0


def coletar_compesa(
    sessao: Session,
    cliente: ClienteTcepe,
    criterios: CriteriosContrato,
    agora: Callable[[], datetime],
    limite_contratadas: int,
    hoje: date,
) -> ResumoTcepe:
    """Lê os instrumentos da Compesa, grava os que casam e busca a contratada dos que vencem
    de hoje em diante (do mais cedo), até `limite_contratadas` requisições."""
    resumo = ResumoTcepe()
    try:
        registros = cliente.instrumentos_da_uj(UJ_COMPESA)
    except ErroTcepe:
        logger.exception("contratos_tcepe_falhou")
        resumo.falhas += 1
        return resumo
    resumo.lidos = len(registros)
    linhas = [
        linha
        for bruto in registros
        if isinstance(bruto, dict) and (linha := interpretar_instrumento(bruto, criterios))
    ]
    anteriores = (
        sessao.scalar(select(func.count()).select_from(Contrato).where(Contrato.fonte == FONTE))
        or 0
    )
    if anteriores and len(linhas) < FRACAO_MINIMA_LEITURA * anteriores:
        # Resposta parcial (ou filtro que encolheu demais): não grava nem apaga nada.
        logger.error(
            "contratos_tcepe_leitura_parcial",
            extra={"casaram": len(linhas), "anteriores": anteriores},
        )
        resumo.falhas += 1
        return resumo
    resumo.gravados = gravar_instrumentos(sessao, linhas, agora())
    # Leitura completa: o que não veio (rescindido, concluído, fora do filtro) sai da tabela.
    resultado = sessao.execute(
        delete(Contrato).where(
            Contrato.fonte == FONTE,
            Contrato.id_pncp.not_in([linha["id_pncp"] for linha in linhas] or [""]),
        )
    )
    resumo.apagados = int(getattr(resultado, "rowcount", 0) or 0)
    sessao.commit()
    if limite_contratadas <= 0:
        return resumo
    sem_contratada = sessao.scalars(
        select(Contrato)
        .where(
            Contrato.fonte == FONTE,
            Contrato.fornecedor_nome.is_(None),
            Contrato.vigencia_fim >= hoje,
        )
        .order_by(Contrato.vigencia_fim.asc(), Contrato.id_pncp)
        .limit(limite_contratadas)
    ).all()
    for contrato in sem_contratada:
        try:
            participantes = cliente.participantes_instrumento(contrato.sequencial)
        except ErroTcepe:
            logger.warning("contratos_tcepe_contratada_falhou", extra={"id": contrato.id_pncp})
            resumo.falhas += 1
            break
        cnpj, nome = _contratada(participantes)
        if nome is None:
            continue
        contrato.fornecedor_cnpj = cnpj
        contrato.fornecedor_nome = nome
        sessao.commit()
        resumo.contratadas += 1
    return resumo


__all__ = [
    "CNPJ_COMPESA",
    "FONTE",
    "FONTE_CONTRATOS_TCEPE",
    "PAUSA_TCEPE_CONTRATOS",
    "ResumoTcepe",
    "coletar_compesa",
    "gravar_instrumentos",
    "interpretar_instrumento",
    "link_tcepe",
]
