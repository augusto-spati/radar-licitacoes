"""Os termos reais do config/filtro.toml contra objetos típicos: o que casa e o que não casa.

Mudou um termo do filtro.toml, rode este teste. Cada caso positivo diz a linha esperada; os
negativos são o ruído que um termo ambíguo traria sem a exigência de contexto (ou sem os
termos de fora).
"""

import copy
import json
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from radar.editais import carregar_criterios, filtrar, registrar
from radar.editais.filtro import Dispensa
from radar.editais.modelos import MODALIDADE_DISPENSA, MODO_DISPENSA_COM_DISPUTA, Edital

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
    ("Serviço de substituição de medidores de água", "comercial"),
    ("Fornecimento e instalação de hidrômetros", "perdas"),
    ("Substituição de hidrômetros", "perdas"),
    ("Corte e religação de ligações de água", "comercial"),
    ("Supressão de ramais inativos de abastecimento", "comercial"),
    ("Execução dos serviços de implantação da rede de distribuição de água na Rua X", "redes"),
    ("Implantação de rede coletora de esgoto no Loteamento Sonho Meu", "redes"),
    ("Execução de rede coletora e ligações prediais de esgoto", "redes"),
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
    # Água para beber (contexto_fora).
    "Fornecimento de água mineral e restabelecimento de bebedouros",
    "Fornecimento de água mineral em garrafões de 20 litros e cavaletes para garrafão",
    # Dentro do saneamento, mas não a linha: supressão/restabelecimento só de ligação.
    "Poda e supressão de árvores na área da ETE do SAAE",
    "Restabelecimento de energia na estação elevatória de esgoto",
    "Supressão de incêndio na estação de tratamento de água do SAAE",
    "Detecção de vazamento de gás e supressão de incêndio",
    # Irregularidade só de ligação ou hidrômetro.
    "Apuração de irregularidades no contrato de coleta de esgoto",
    # Medidor e hidrômetro só como serviço.
    "Aquisição de medidores de água e conexões",
    "Aquisição de hidrômetros multijato DN 20",
    # Religação de energia elétrica (distribuidora).
    "Religação de energia elétrica em unidades consumidoras",
    "Corte e religação de energia elétrica",
    # contexto_fora vale também para termo solto.
    "Fornecimento de água mineral e religação de bebedouros",
    "Fornecimento de água mineral para a equipe de leitura de hidrômetros",
    # "Implantação de rede" e "rede coletora" sem saneamento (casos reais de 02/12/2026).
    "Aquisição de sistema pedagógico de ensino e suporte à implantação na Rede Municipal de Ensino",
    "Implantação, operação e gestão de conectividade, abrangendo a infraestrutura de rede de dados",
    "Drenagem pluvial em rede coletora convencional e galerias por tunnel liner",
    "Implantação de rede condutora de águas pluviais junto à rodovia",
    # Fora do ramo, mesmo citando rede de esgoto, e compra de material (contexto_fora).
    "Controle de pragas urbanas com desinsetização e desratização na rede de esgoto",
    "Registro de preços para aquisição de tubos e conexões para manutenção das redes de esgoto",
    "Aquisição de 01 equipamento de hidrojateamento para limpeza de redes de esgoto",
    "Fornecimento parcelado de materiais para obras em geral e insumos para rede de esgoto",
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


def test_supressao_vegetal_em_obra_de_rede_e_redes_e_nao_comercial(sessao: Session) -> None:
    objeto = "Supressão vegetal para implantação de rede coletora de esgoto e ramal"
    registrar(sessao, [_registro("v/2026", objeto)])

    assert [r.linhas for r in filtrar(sessao, CRITERIOS, AGORA)] == [["redes"]]


def test_portal_de_companhia_e_contexto_de_saneamento(sessao: Session) -> None:
    """Na Compesa, "implantação de rede" é rede de água; no PNCP o mesmo texto não basta."""
    objeto = "Implantação de rede para atendimento do aeroporto de Petrolina"
    registrar(sessao, [_registro("c/2026", objeto)])
    assert filtrar(sessao, CRITERIOS, AGORA) == []

    sessao.execute(update(Edital).values(fonte="compesa"))

    assert [r.linhas for r in filtrar(sessao, CRITERIOS, AGORA)] == [["redes"]]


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


COM_DISPENSA = replace(
    CRITERIOS, dispensa=Dispensa(modalidades=[MODALIDADE_DISPENSA], valor_minimo=Decimal(50000))
)


def test_dispensa_com_disputa_e_valor_minimo_entra(sessao: Session) -> None:
    minimo = 50000.0
    registrar(
        sessao,
        [
            _dispensa("ok/2026", MODO_DISPENSA_COM_DISPUTA, minimo),
            _dispensa("pequena/2026", MODO_DISPENSA_COM_DISPUTA, minimo - 1),
            _dispensa("sem-valor/2026", MODO_DISPENSA_COM_DISPUTA, None),
        ],
    )

    assert [r.id_na_fonte for r in filtrar(sessao, COM_DISPENSA, AGORA)] == ["ok/2026"]
    assert filtrar(sessao, CRITERIOS, AGORA) == []  # desligada no filtro.toml


def test_dispensa_sem_disputa_nem_e_gravada(sessao: Session) -> None:
    resultado = registrar(sessao, [_dispensa("direta/2026", 5, 500000.0)])

    assert (resultado.inseridos, resultado.ignorados) == (0, 1)
    assert filtrar(sessao, CRITERIOS, AGORA, somente_abertos=False) == []


def test_dispensa_desligada_ate_existir_retencao_da_pagina_bruta() -> None:
    assert CRITERIOS.dispensa is None
    assert CRITERIOS.modalidades_coleta == [4, 5, 6, 7]
    assert COM_DISPENSA.modalidades_coleta == [4, 5, 6, 7, MODALIDADE_DISPENSA]
    assert "supressao" in CRITERIOS.todos_os_termos()


def test_termos_sem_contexto_somam_so_as_regras_que_bastam_sozinhas() -> None:
    """Integração com a querido-diario: a busca nos diários usa os termos soltos e os das
    regras com `contexto = []` (vazamento, religação); as de contexto padrão ficam de fora."""
    criterios = carregar_criterios(Path(__file__).resolve().parents[2] / "config" / "filtro.toml")
    termos = criterios.termos_sem_contexto()
    assert set(termos) == set(criterios.linhas)
    assert {"vazamento", "vazamentos"} <= set(termos["perdas"])
    assert {"religacao", "corte e religacao"} <= set(termos["comercial"])
    assert "fraude" not in termos["comercial"]
    assert "reposicao de pavimento" not in termos["redes"]
