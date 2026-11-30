"""Trecho mostrado sem a hifenização de fim de linha da extração ("efe- tuar" vira "efetuar"),
sem perder a ancoragem literal nem o hífen que é da palavra."""

import pytest

from radar.analise.exigencias import Achado
from radar.analise.normalizacao import ancorar, sem_hifenizacao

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
        ("executa-\ndos", "executados"),
        ("segunda-\nfeira", "segunda-feira"),
        ("e-\nmail", "e-mail"),
        ("aplica-\nse o disposto", "aplica-se o disposto"),
        ("realizar-\nse", "realizar-se"),
        ("apresentá-\nlo", "apresentá-lo"),
        ("tabe-\nla de preços", "tabela de preços"),
        ("ba-\nse de cálculo", "base de cálculo"),
        ("clas-\nse", "classe"),
        # Sem quebra logo depois, ou sem letra antes, ou maiúscula depois: não mexe.
        ("pré-moldado e e-mail", "pré-moldado e e-mail"),
        ("itens:\n- item um", "itens:\n- item um"),
        ("Anexo II-\nA", "Anexo II-\nA"),
        ("R$ 10,00-\nvalor", "R$ 10,00-\nvalor"),
    ],
)
def test_sem_hifenizacao(bruto: str, esperado: str) -> None:
    assert sem_hifenizacao(bruto) == esperado


def _ancorar(trecho: str, texto: str, campo: str = "pagamento") -> list[str]:
    achado = Achado(campo=campo, valor="medição mensal", numero=None, unidade="", trecho=trecho)
    ancorados, _ = ancorar([achado], f"[[pagina 73]]\n{texto}", 73)
    return [a.achado.trecho for a in ancorados]


def test_trecho_citado_com_hifen_e_espaco_sai_sem_hifenizacao() -> None:
    """O modelo copia "executa- dos" (a quebra virou espaço): o trecho guardado é o do edital,
    sem a hifenização."""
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
