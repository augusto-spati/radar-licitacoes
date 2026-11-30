import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from radar.analise.evals import (
    AnaliseParaEval,
    Gabarito,
    RelatorioGravadas,
    gabaritos_conferidos,
    gravadas_para_texto,
    relatorio_gravadas,
)
from radar.analise.exigencias import CategoriaEvidencia, Exigencias, ValorEvidencia
from radar.analise.perfil import carregar_perfil

RAIZ = Path(__file__).resolve().parent.parent.parent
PERFIL = carregar_perfil(RAIZ / "config" / "perfil.toml")  # exemplo: capital 1.000.000
ID = "pncp~1-1-000001/2026"


def _gabarito(exigencias: Exigencias, conferido: bool = True) -> Gabarito:
    return Gabarito(
        edital=ID,
        documentos=[],
        conjunto="ajuste",
        conferido=conferido,
        conferido_por="teste" if conferido else None,
        conferido_em=date(2026, 11, 29) if conferido else None,
        observacoes="",
        exigencias=exigencias,
    )


TRECHO = "capital social mínimo de R$ 2.000.000"


def _capital(valor: str, trecho: str = TRECHO, pagina: int = 1) -> ValorEvidencia:
    return ValorEvidencia(numero=Decimal(valor), trecho=trecho, pagina=pagina)


def _texto(raiz: Path, paginas: list[str]) -> None:
    (raiz / "textos").mkdir(parents=True, exist_ok=True)
    corpo = {"edital": ID, "paginas": paginas}
    (raiz / "textos" / "pncp_1-1-000001_2026.json").write_text(json.dumps(corpo), "utf-8")


def test_zero_conferidos_diz_claramente(tmp_path: Path) -> None:
    (tmp_path / "gabarito").mkdir()
    gab = _gabarito(Exigencias(), conferido=False)
    (tmp_path / "gabarito" / "pncp_1-1-000001_2026.json").write_text(gab.model_dump_json(), "utf-8")
    assert gabaritos_conferidos(tmp_path) == []
    texto = gravadas_para_texto(RelatorioGravadas(), "m")
    assert texto.startswith("Nenhum gabarito conferido")


def test_recall_lastro_e_falso_apto(tmp_path: Path) -> None:
    _texto(tmp_path, ["O capital social mínimo de R$ 2.000.000 é exigido.", "outra página"])
    # Gabarito: capital de 2 milhões (perfil tem 1 milhão → inapto) e consórcio vedado.
    gabarito = _gabarito(
        Exigencias(
            capital_social_minimo=_capital("2000000"),
            consorcio=CategoriaEvidencia(valor="vedado", trecho="vedada", pagina=2),
        )
    )
    # A IA perdeu o capital e citou um trecho que não existe: diz apto (falso).
    previsto = Exigencias(
        consorcio=CategoriaEvidencia(valor="vedado", trecho="trecho inventado", pagina=2),
    )
    r = relatorio_gravadas(tmp_path, [gabarito], {ID: AnaliseParaEval(previsto, False)}, PERFIL)

    assert r.conferidos == 1 and r.editais == 1
    assert r.por_campo["capital_social_minimo"].recall == 0.0
    assert r.por_campo["consorcio"].recall == 1.0
    assert (r.trechos_com_lastro, r.trechos_conferidos) == (0, 1)
    assert r.aptos_ia == 1 and r.falsos_aptos == [ID]
    texto = gravadas_para_texto(r, "m")
    assert "falso apto: 1 de 1" in texto and "Recall por campo" in texto


def test_acerto_tem_lastro_e_nao_e_falso_apto(tmp_path: Path) -> None:
    _texto(tmp_path, ["O capital social mínimo de R$ 2.000.000 é exigido."])
    gabarito = _gabarito(Exigencias(capital_social_minimo=_capital("2000000")))
    previsto = Exigencias(capital_social_minimo=_capital("2000000"))
    r = relatorio_gravadas(tmp_path, [gabarito], {ID: AnaliseParaEval(previsto, False)}, PERFIL)

    assert r.precisao_lastro == 1.0
    assert r.aptos_ia == 0 and r.falsos_aptos == []


def test_conferido_sem_analise_fica_fora(tmp_path: Path) -> None:
    r = relatorio_gravadas(tmp_path, [_gabarito(Exigencias())], {}, PERFIL)
    assert r.conferidos == 1 and r.editais == 0 and r.sem_analise == [ID]
    assert "sem análise gravada" in gravadas_para_texto(r, "m")
