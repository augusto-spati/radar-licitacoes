"""Campo novo no esquema de extração não entra sem régua: cada campo do achado precisa de uma
métrica no eval e de ao menos um exemplo no corpus (um gabarito, feito à mão ou de referência,
com valor nele, ou um caso em evals/casos que o limite).

`PENDENTES` é a lista dos que ainda não têm exemplo. Ela só encolhe: campo novo sem exemplo
falha aqui, e campo que ganhou exemplo (ao commitar os gabaritos de referência) também falha,
pedindo para sair da lista. Ver docs/etapas/06c-regua-da-extracao.md.
"""

from pathlib import Path

from radar.analise.conferencia import ROTULOS, metricas_presentes
from radar.analise.evals import (
    CAMPOS_EVAL,
    METRICA_DO_CAMPO,
    PASTA_GABARITO,
    PASTA_REFERENCIA,
    Gabarito,
    ler_casos,
)
from radar.analise.exigencias import CAMPOS

EVALS = Path(__file__).resolve().parents[2] / "evals"

# Sem exemplo no corpus em 30/11/2026: os 12 gabaritos feitos à mão só anotam os 10 campos
# originais. Saem daqui quando `radar avaliar referencia` gravar exemplos deles.
PENDENTES = frozenset(
    {
        "valor_estimado",
        "subcontratacao",
        "municipio_execucao",
        "qualificacao_pessoal",
        "indices_contabeis",
        "riscos.pagamento",
        "riscos.penalidade",
        "riscos.mobilizacao",
        "riscos.exigencia_operacional",
        "riscos.reajuste",
        "riscos.criterio_julgamento",
        "riscos.modo_disputa",
        "riscos.bdi_referencia",
        "prazos_processo",
    }
)
# Campo-lista de `Exigencias` que um caso limita → a métrica que ele exercita. `riscos` não
# entra: o limite é da lista toda, não de um campo da ficha.
_METRICA_DO_CASO = {
    "atestados": "atestados",
    "documentos": "documentos",
    "qualificacao_pessoal": "qualificacao_pessoal",
    "indices_contabeis": "indices_contabeis",
    "prazos_processo": "prazos_processo",
}


def _cobertas() -> set[str]:
    cobertas: set[str] = set()
    for pasta in (PASTA_GABARITO, PASTA_REFERENCIA):
        for caminho in sorted((EVALS / pasta).glob("*.json")):
            gabarito = Gabarito.model_validate_json(caminho.read_text(encoding="utf-8"))
            cobertas |= metricas_presentes(gabarito.exigencias) & set(gabarito.cobertos())
    for caso in ler_casos(EVALS):
        for campo in (*caso.maximo, *caso.minimo):
            if campo in _METRICA_DO_CASO:
                cobertas.add(_METRICA_DO_CASO[campo])
    return cobertas


def test_todo_campo_do_esquema_tem_metrica_no_eval() -> None:
    sem_metrica = sorted(set(CAMPOS) - set(METRICA_DO_CAMPO))
    assert not sem_metrica, (
        f"campos do achado sem métrica no eval: {sem_metrica}. Inclua em METRICA_DO_CAMPO e "
        "CAMPOS_EVAL (radar/analise/evals.py), com a comparação em comparar_com_gabarito."
    )
    assert set(METRICA_DO_CAMPO) <= set(CAMPOS)
    assert set(METRICA_DO_CAMPO.values()) <= set(CAMPOS_EVAL)
    assert set(CAMPOS_EVAL) <= set(ROTULOS)


def test_todo_campo_tem_exemplo_no_corpus_ou_esta_pendente() -> None:
    sem_exemplo = set(CAMPOS_EVAL) - _cobertas()
    novos = sorted(sem_exemplo - PENDENTES)
    assert not novos, (
        f"métricas sem nenhum exemplo em evals/gabarito, evals/referencia ou evals/casos: "
        f"{novos}. Campo novo precisa de gabarito ou caso cobrindo-o (rode `radar avaliar "
        "referencia` nos editais que o têm, ou crie um caso)."
    )
    resolvidos = sorted(PENDENTES - sem_exemplo)
    assert not resolvidos, f"já têm exemplo no corpus: tire de PENDENTES {resolvidos}"
