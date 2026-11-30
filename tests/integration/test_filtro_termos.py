"""Os termos reais do config/filtro.toml contra objetos típicos: o que casa e o que não casa.

Mudou um termo do filtro.toml, rode este teste. Cada caso positivo diz a linha esperada; os
negativos são o ruído que um termo ambíguo traria sem a exigência de contexto.
"""

import copy
import json
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.orm import Session

from radar.editais import carregar_criterios, filtrar, registrar
from radar.editais.modelos import MODALIDADE_DISPENSA, MODO_DISPENSA_COM_DISPUTA

RAIZ = Path(__file__).resolve().parent.parent.parent
AMOSTRA: dict[str, Any] = json.loads(
    (RAIZ / "tests" / "dados" / "registro_pregao.json").read_text(encoding="utf-8")
)
CRITERIOS = carregar_criterios(RAIZ / "config" / "filtro.toml")
AGORA = datetime(2026, 11, 26, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))

POSITIVOS = [
    ("Prestação de serviços de corte e religação de ligações de água", "comercial"),
    ("Serviços de supressão e restabelecimento do abastecimento por inadimplência", "comercial"),
    ("Contratação de empresa para execução de religações e supressões de ligações", "comercial"),
    ("Substituição preventiva de hidrômetros e instalação de micromedidores", "perdas"),
    ("Serviços de hidrometração e micromedição no município", "comercial"),
    ("Combate a fraudes e irregularidades em ligações de água", "comercial"),
    (
        "Fiscalização de ligações irregulares e clandestinas no sistema de abastecimento de água",
        "comercial",
    ),
    ("Prestação de serviços técnicos e comerciais de saneamento", "comercial"),
    ("Leitura de hidrômetros com impressão simultânea e entrega de contas", "comercial"),
    ("Programa de redução de perdas reais e aparentes com metas de desempenho", "perdas"),
    ("Global service: manutenção de redes de água e redução de perdas", "perdas"),
    ("Reposição de pavimento asfáltico em valas abertas para reparo de redes de esgoto", "redes"),
    ("Recomposição de calçadas danificadas pelos serviços do SAAE", "redes"),
    ("Reparo de calçadas após conserto de vazamentos", "redes"),
    ("Execução de ramais prediais e ligações intradomiciliares de esgoto", "redes"),
    ("Pesquisa de vazamentos não visíveis com geofone", "perdas"),
]

NEGATIVOS = [
    "Sistema de prevenção a fraudes em transações bancárias",
    "Apuração de irregularidades em processos administrativos disciplinares",
    "Recomposição de pavimento asfáltico em vias urbanas do município",
    "Reparo de calçadas na praça central",
    "Supressão de vegetação em área de preservação",
    "Restabelecimento de energia elétrica em prédios públicos",
    "Prestação de serviços comerciais de telefonia móvel",
    "Aquisição de cavaletes de sinalização viária",
    "Recomposição de pavimento em galerias de águas pluviais",
    "Contrato de performance para eficiência energética em iluminação pública",
    "Atendimento comercial em agência de turismo",
]


def _registro(numero: str, objeto: str, **campos: Any) -> dict[str, Any]:
    registro = copy.deepcopy(AMOSTRA)
    registro["numeroControlePNCP"] = numero
    registro["objetoCompra"] = objeto
    registro["unidadeOrgao"]["ufSigla"] = "SP"
    registro["dataEncerramentoProposta"] = "2026-12-11T10:00:00"
    registro["situacaoCompraId"] = 1
    registro.update(campos)
    return registro


@pytest.mark.parametrize(("objeto", "linha"), POSITIVOS)
def test_objeto_do_nucleo_casa_a_linha(sessao: Session, objeto: str, linha: str) -> None:
    registrar(sessao, [_registro("p/2026", objeto)])

    resultado = filtrar(sessao, CRITERIOS, AGORA)

    assert len(resultado) == 1, objeto
    assert linha in resultado[0].linhas


@pytest.mark.parametrize("objeto", NEGATIVOS)
def test_termo_ambiguo_sem_contexto_nao_casa(sessao: Session, objeto: str) -> None:
    registrar(sessao, [_registro("n/2026", objeto)])

    assert filtrar(sessao, CRITERIOS, AGORA) == []


OBJETO_DISPENSA = "Recomposição de calçadas após reparos de rede de água"


def _dispensa(numero: str, modo: int, valor: float | None) -> dict[str, Any]:
    return _registro(
        numero,
        OBJETO_DISPENSA,
        modalidadeId=MODALIDADE_DISPENSA,
        modalidadeNome="Dispensa",
        modoDisputaId=modo,
        valorTotalEstimado=valor,
    )


def test_dispensa_com_disputa_e_valor_minimo_entra(sessao: Session) -> None:
    assert CRITERIOS.dispensa is not None
    minimo = float(CRITERIOS.dispensa.valor_minimo)
    registrar(
        sessao,
        [
            _dispensa("ok/2026", MODO_DISPENSA_COM_DISPUTA, minimo),
            _dispensa("pequena/2026", MODO_DISPENSA_COM_DISPUTA, minimo - 1),
            _dispensa("sem-valor/2026", MODO_DISPENSA_COM_DISPUTA, None),
        ],
    )

    assert [r.id_na_fonte for r in filtrar(sessao, CRITERIOS, AGORA)] == ["ok/2026"]


def test_dispensa_sem_disputa_nem_e_gravada(sessao: Session) -> None:
    resultado = registrar(sessao, [_dispensa("direta/2026", 5, 500000.0)])

    assert (resultado.inseridos, resultado.ignorados) == (0, 1)
    assert filtrar(sessao, CRITERIOS, AGORA, somente_abertos=False) == []


def test_coleta_pede_tambem_a_dispensa() -> None:
    assert CRITERIOS.modalidades_coleta == [4, 5, 6, 7, MODALIDADE_DISPENSA]
    assert "supressao" in CRITERIOS.todos_os_termos()
