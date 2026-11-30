"""O prompt não traz valor-exemplo que o modelo papagaia nos campos da ficha de risco.

Medido nas respostas gravadas (evals/respostas, 30/11/2026): "medição mensal" voltou literal
8 vezes em 62 pagamentos, todas em trecho sem medição; "multa por dia de atraso" 7 em 112
penalidades e "rescisão por paralisação" 3 (4 delas sem lastro); "IPCA" 15 em 23 reajustes
(2 sem o índice no trecho). Agora o prompt pede as palavras copiadas do trecho."""

import pytest

from radar.analise.extrator import SISTEMA
from radar.analise.normalizacao import sem_acento


@pytest.mark.parametrize(
    "exemplo",
    [
        "medição mensal",
        "multa por dia de atraso",
        "rescisão por paralisação",
        "IPCA",
        "INCC",
        "`horas`, `km`",
    ],
)
def test_prompt_sem_o_exemplo_copiado(exemplo: str) -> None:
    assert sem_acento(exemplo) not in sem_acento(SISTEMA)


def test_campos_de_texto_livre_pedem_palavras_do_trecho() -> None:
    linhas = {
        linha.split("|")[1].strip(): linha
        for linha in SISTEMA.splitlines()
        if linha.startswith("| `")
    }
    for campo in ("`pagamento`", "`penalidade`", "`reajuste`"):
        assert "copiad" in linhas[campo]
