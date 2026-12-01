"""Estatística do comparativo de modelos: bootstrap por edital, pareado e F1 ponderado."""

from decimal import Decimal
from pathlib import Path

import pytest

from radar.analise.evals import (
    CAMPOS_EVAL,
    Contagem,
    Relatorio,
    carregar_pesos,
    comparar_pareado,
    comparativo_para_markdown,
    erros_graves_por_edital,
    f1_ponderado,
    intervalo_f1,
)

RAIZ = Path(__file__).resolve().parents[2]

PESOS = {metrica: 1.0 for metrica in CAMPOS_EVAL} | {"capital_social_minimo": 3.0}


def _editais(acertos: list[bool]) -> dict[str, dict[str, Contagem]]:
    """Um edital por item: acerto = VP no capital; erro = FN no capital e alucinação no prazo."""
    editais: dict[str, dict[str, Contagem]] = {}
    for i, acertou in enumerate(acertos):
        if acertou:
            capital = Contagem(vp=1)
            prazo = Contagem(vp=1)
        else:
            capital = Contagem(fn=1)
            prazo = Contagem(fp=1, ausentes=1, alucinacoes=1)
        editais[f"edital-{i:02d}"] = {
            "capital_social_minimo": capital,
            "prazo_execucao_dias": prazo,
        }
    return editais


def _relatorio(modelo: str, acertos: list[bool], custo: str = "0.10") -> Relatorio:
    relatorio = Relatorio(modelo=modelo, contra="referencia")
    relatorio.por_edital = _editais(acertos)
    for contagens in relatorio.por_edital.values():
        for campo, contagem in contagens.items():
            relatorio.por_campo.setdefault("ajuste", {}).setdefault(campo, Contagem()).somar(
                contagem
            )
    relatorio.editais_medidos = len(acertos)
    relatorio.custo_editais_usd = Decimal(custo) * len(acertos)
    relatorio.custo_usd = relatorio.custo_editais_usd
    return relatorio


MISTO = [True, False, True, True, False, True, True, True, False, True, True, True]


def test_f1_ponderado_pesa_os_campos_criticos() -> None:
    contagens = {
        "capital_social_minimo": Contagem(vp=1),
        "prazo_execucao_dias": Contagem(fn=1),
    }
    # micro: 2·1 / (2·1 + 1) = 0,667; ponderado: 2·3 / (2·3 + 1) = 0,857
    assert f1_ponderado(contagens) == pytest.approx(2 / 3)
    assert f1_ponderado(contagens, PESOS) == pytest.approx(6 / 7)
    assert f1_ponderado({}, PESOS) is None


def test_bootstrap_e_deterministico_com_a_semente() -> None:
    editais = _editais(MISTO)
    assert intervalo_f1(editais, PESOS, semente=7) == intervalo_f1(editais, PESOS, semente=7)
    # Com poucas reamostras a semente aparece no resultado (com 2000 o IC já estabiliza).
    assert intervalo_f1(editais, PESOS, reamostras=10, semente=7) != intervalo_f1(
        editais, PESOS, reamostras=10, semente=8
    )


def test_intervalo_contem_o_valor_pontual() -> None:
    editais = _editais(MISTO)
    pontual = f1_ponderado(_somar(editais), PESOS)
    ic = intervalo_f1(editais, PESOS)
    assert ic is not None and pontual is not None
    assert ic[0] <= pontual <= ic[1]
    assert ic[0] < ic[1]


def _somar(editais: dict[str, dict[str, Contagem]]) -> dict[str, Contagem]:
    soma: dict[str, Contagem] = {}
    for contagens in editais.values():
        for campo, contagem in contagens.items():
            soma.setdefault(campo, Contagem()).somar(contagem)
    return soma


def test_intervalo_sem_editais_e_none() -> None:
    assert intervalo_f1({}, PESOS) is None


def test_pareado_modelos_iguais_e_empate() -> None:
    a = _editais(MISTO)
    pareado = comparar_pareado(a, _editais(MISTO), PESOS)
    assert pareado is not None
    assert pareado.diferenca == 0
    assert pareado.ic == (0, 0)
    assert pareado.empate
    assert pareado.fracao_a_frente == 0


def test_pareado_detecta_vantagem_clara() -> None:
    # O melhor acerta o capital em todo edital; o outro erra em todos.
    melhor = _editais([True] * 12)
    pior = _editais([False] * 12)
    pareado = comparar_pareado(melhor, pior, PESOS)
    assert pareado is not None
    assert pareado.diferenca > 0
    assert pareado.ic[0] > 0
    assert not pareado.empate
    assert pareado.fracao_a_frente == 1.0


def test_pareado_usa_so_os_editais_em_comum() -> None:
    melhor = _editais([True] * 4)
    pior = _editais([True] * 3)
    pareado = comparar_pareado(melhor, pior, PESOS)
    assert pareado is not None and pareado.editais == 3


def test_erros_graves_contam_fn_e_alucinacao_so_nos_criticos() -> None:
    relatorio = _relatorio("m", [False, False, True, True])
    # 2 FN no capital (peso 3) em 4 editais; a alucinação no prazo (peso 1) não conta.
    assert erros_graves_por_edital(relatorio, PESOS) == 0.5
    assert erros_graves_por_edital(Relatorio(modelo="vazio"), PESOS) is None


def test_carregar_pesos_do_ia_toml() -> None:
    pesos = carregar_pesos(RAIZ / "config" / "ia.toml")
    assert set(pesos) == set(CAMPOS_EVAL)
    assert pesos["atestados"] == 3
    assert pesos["documentos"] == 3
    assert pesos["indices_contabeis"] == 3
    assert pesos["garantia_proposta_percentual"] == 3
    assert pesos["prazo_execucao_dias"] == 1


def test_peso_desconhecido_falha(tmp_path: Path) -> None:
    caminho = tmp_path / "ia.toml"
    caminho.write_text("[evals.pesos]\natestado_tecnico = 3\ncapital_socal = 3\n", "utf-8")
    with pytest.raises(ValueError, match="capital_socal"):
        carregar_pesos(caminho)


def test_peso_invalido_falha(tmp_path: Path) -> None:
    caminho = tmp_path / "ia.toml"
    caminho.write_text('[evals.pesos]\natestado_tecnico = "alto"\n', "utf-8")
    with pytest.raises(ValueError, match="atestado_tecnico"):
        carregar_pesos(caminho)


def test_sem_secao_de_pesos_tudo_pesa_1(tmp_path: Path) -> None:
    caminho = tmp_path / "ia.toml"
    caminho.write_text('regiao = "us-east-2"\n', "utf-8")
    assert set(carregar_pesos(caminho).values()) == {1.0}


def test_resumo_no_topo_do_comparativo_ordenado_por_f1_ponderado() -> None:
    fraco = _relatorio("modelo.fraco", [False] * 6 + [True] * 6, custo="0.01")
    forte = _relatorio("modelo.forte", [True] * 12, custo="0.50")
    texto = comparativo_para_markdown([fraco, forte], PESOS)

    resumo = texto.index("## Resumo")
    assert resumo < texto.index("| modelo | editais |")  # tabelas antigas continuam, abaixo
    linhas = texto[resumo:].splitlines()
    assert any("F1 ponderado" in linha and "P(melhor à frente)" in linha for linha in linhas)
    forte_i = next(i for i, linha in enumerate(linhas) if linha.startswith("| modelo.forte"))
    fraco_i = next(i for i, linha in enumerate(linhas) if linha.startswith("| modelo.fraco"))
    assert forte_i < fraco_i
    assert "empate técnico" in texto.lower()
    assert "| 0.50 |" in linhas[fraco_i]  # 6 FN no capital em 12 editais


def test_comparativo_de_modelos_iguais_marca_empate() -> None:
    a = _relatorio("modelo.a", MISTO)
    b = _relatorio("modelo.b", MISTO)
    texto = comparativo_para_markdown([a, b], PESOS)
    linha_b = next(linha for linha in texto.splitlines() if linha.startswith("| modelo.b"))
    assert "empate técnico" in linha_b


def test_rodada_sem_editais_vai_para_o_fim_e_nao_e_o_melhor() -> None:
    vazio = Relatorio(modelo="modelo.sem.respostas", contra="referencia")
    medido = _relatorio("modelo.medido", MISTO)
    texto = comparativo_para_markdown([vazio, medido], PESOS)
    linhas = texto[texto.index("## Resumo") :].splitlines()
    medido_i = next(i for i, linha in enumerate(linhas) if linha.startswith("| modelo.medido"))
    vazio_i = next(i for i, linha in enumerate(linhas) if linha.startswith("| modelo.sem"))
    assert medido_i < vazio_i
    assert "| melhor |" in linhas[medido_i]
