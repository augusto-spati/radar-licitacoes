"""Fixture de exemplo para o front: editais reais do banco, no formato do detalhe.

O exemplo.json é público: a triagem (quem decidiu e o quê) nunca sai daqui.
"""

from dataclasses import replace
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from radar.api.modelos import detalhe_out, iso_com_fuso
from radar.coleta import ultima_atualizacao
from radar.editais import Criterios, Recorte, filtrar, listar_abertos, obter_edital


def exportar_exemplo(
    sessao: Session, criterios: Criterios, agora: datetime, maximo: int
) -> dict[str, Any]:
    """Abertos que casam com alguma linha; se faltar para `maximo`, completa com outros abertos
    (linhas vazias). Ordenados por prazo, como a lista da API.

    Entram também os "Não vamos" (o recorte padrão da Lista os esconderia), e todo
    edital sai com `triagem` nula: a decisão e o nome de quem triou não vão a público.
    """
    escolhidos = [
        edital
        for resumo in filtrar(
            sessao,
            criterios,
            agora,
            limite=maximo,
            recorte=Recorte(incluir_nao_vamos=True),
            incluir_triados=False,
        )
        if (edital := obter_edital(sessao, resumo.fonte, resumo.id_na_fonte, criterios))
    ]
    if len(escolhidos) < maximo:
        presentes = {e.id_publico for e in escolhidos}
        outros = listar_abertos(sessao, criterios, agora, limite=maximo + len(presentes))
        escolhidos += [e for e in outros if e.id_publico not in presentes][
            : maximo - len(escolhidos)
        ]
    escolhidos.sort(key=lambda e: e.data_encerramento_proposta or datetime.max)
    return {
        "atualizado_em": iso_com_fuso(ultima_atualizacao(sessao)),
        "editais": [
            detalhe_out(replace(e, triagem=None)).model_dump(mode="json") for e in escolhidos
        ],
    }
