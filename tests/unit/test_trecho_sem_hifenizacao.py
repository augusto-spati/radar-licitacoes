"""Hifenização de fim de linha: desfeita no texto que vai ao modelo e no trecho mostrado
("efe- tuar" vira "efetuar"), sem perder a ancoragem literal nem o hífen que é da palavra."""

import pytest

from radar.analise.exigencias import Achado
from radar.analise.hifenizacao import paginas_sem_hifenizacao, sem_hifenizacao
from radar.analise.normalizacao import ancorar

# Como a extração entrega o texto (U+FFFE do PDFium vira "-\n", como no pypdf).
MEDICAO = (
    "As medições serão em período mensal, contemplando somente os serviços efetivamente executa-\n"
    "dos, com base nos relatórios aceitos pela Fiscalização de Serviços."
)


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        ("efe-\ntuar a medição", "efetuar a medição"),
        ("previs-\n  tas nas composições", "previstas nas composições"),
        ("executa- \ndos", "executados"),
        ("segunda-\nfeira", "segunda-feira"),
        ("e-\nmail", "e-mail"),
        ("aplica-\nse o disposto", "aplica-se o disposto"),
        ("realizar-\nse", "realizar-se"),
        ("apresentá-\nlo", "apresentá-lo"),
        ("dar-se-\ná", "dar-se-á"),
        ("econômico-\nfinanceiro", "econômico-financeiro"),
        ("técnico-\noperacional", "técnico-operacional"),
        ("seguro-\ngarantia", "seguro-garantia"),
        ("semi-\nintegrada", "semi-integrada"),
        ("tabe-\nla de preços", "tabela de preços"),
        ("ba-\nse de cálculo", "base de cálculo"),
        ("clas-\nse", "classe"),
        ("fornecedo-\nres", "fornecedores"),
        # Maiúscula depois: o hífen fica, sem a quebra.
        ("Físico-\nFinanceiro", "Físico-Financeiro"),
        ("Anexo II-\nA", "Anexo II-A"),
        # Sem quebra logo depois, sem letra antes, ou no meio da linha: não mexe.
        ("pré-moldado e e-mail", "pré-moldado e e-mail"),
        ("itens:\n- item um", "itens:\n- item um"),
        ("R$ 10,00-\nvalor", "R$ 10,00-\nvalor"),
        ("econômico- financeiro", "econômico- financeiro"),
    ],
)
def test_sem_hifenizacao(bruto: str, esperado: str) -> None:
    assert sem_hifenizacao(bruto) == esperado


def test_vocabulario_do_documento_decide_antes_da_regra_local() -> None:
    """O documento escreve "hidrômetro" e "contra-ataque" inteiros em outra página: a quebra
    "hidrô-metro" junta e "contra-ataque" fica; sem o vocabulário, a regra local."""
    paginas = [
        "Troca de hidrômetro e contra-ataque.",
        "O hidrô-\nmetro novo; o contra-\nataque; o proto-\ncolo; a análi-\nse.",
    ]
    assert paginas_sem_hifenizacao(paginas)[1] == (
        "O hidrômetro novo; o contra-ataque; o protocolo; a análise."
    )


def test_paginas_sem_quebra_nao_mudam() -> None:
    paginas = ["sem quebra", "e-mail na mesma linha"]
    assert paginas_sem_hifenizacao(paginas) is paginas


def _ancorar(trecho: str, texto: str, campo: str = "pagamento") -> list[str]:
    achado = Achado(campo=campo, valor="medição mensal", numero=None, unidade="", trecho=trecho)
    ancorados, _ = ancorar([achado], f"[[pagina 73]]\n{texto}", 73)
    return [a.achado.trecho for a in ancorados]


def test_trecho_citado_com_hifen_e_espaco_sai_sem_hifenizacao() -> None:
    """Texto cru (evals, análise antiga): o modelo copia "executa- dos" (a quebra virou
    espaço), e o trecho guardado é o do edital, sem a hifenização."""
    citado = (
        "As medições serão em período mensal, contemplando somente os serviços efetivamente"
        " executa- dos, com base nos relatórios aceitos pela Fiscalização de Serviços."
    )
    assert _ancorar(citado, MEDICAO) == [
        "As medições serão em período mensal, contemplando somente os serviços efetivamente"
        " executados, com base nos relatórios aceitos pela Fiscalização de Serviços."
    ]


def test_trecho_citado_com_a_quebra_literal_tambem_sai_sem_hifenizacao() -> None:
    """O encaixe exato (o modelo devolveu o "-\\n" do texto) também guarda o trecho limpo."""
    (trecho,) = _ancorar(MEDICAO, MEDICAO)
    assert "executados," in trecho and "executa-" not in trecho


def test_trecho_guardado_ancora_de_novo_no_mesmo_texto() -> None:
    """O trecho limpo, e o que manteve o hífen da palavra ("aplica-se"), ancoram de novo no
    texto com a quebra (é o que `_marcar_comunicado` faz), inclusive em campo só de encaixe
    exato."""
    texto = (
        "10.1 Aplica-\nse a vedação: não será permitida a participação de empresas reunidas em"
        " consórcio, efe-\ntuada a análise."
    )
    (primeiro,) = _ancorar(texto, texto, campo="consorcio")
    assert primeiro.startswith("10.1 Aplica-se a vedação") and "efetuada" in primeiro
    assert _ancorar(primeiro, texto, campo="consorcio") == [primeiro]


def test_texto_limpo_ancora_o_trecho_que_o_modelo_copia_dele() -> None:
    """Produção: o modelo recebe o texto já limpo e copia "econômico-financeira" e
    "efetuar"; o trecho ancora exato e sai igual."""
    limpo = paginas_sem_hifenizacao(
        [
            "A qualificação econômico-\nfinanceira será comprovada. A contratada deverá efe-\n"
            "tuar o pagamento das taxas e não será permitida a participação em consórcio."
        ]
    )[0]
    citado = "A contratada deverá efetuar o pagamento das taxas e não será permitida"
    assert _ancorar(citado, limpo) == [citado]
    assert "econômico-financeira" in limpo
