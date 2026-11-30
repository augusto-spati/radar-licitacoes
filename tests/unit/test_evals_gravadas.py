import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from radar.analise.evals import (
    AnaliseParaEval,
    Gabarito,
    RelatorioGravadas,
    TextoEval,
    gabaritos_conferidos,
    gravadas_para_texto,
    hash_dos_documentos,
    relatorio_gravadas,
)
from radar.analise.exigencias import Atestado, CategoriaEvidencia, Exigencias, ValorEvidencia
from radar.analise.perfil import carregar_perfil

RAIZ = Path(__file__).resolve().parent.parent.parent
PERFIL = carregar_perfil(RAIZ / "config" / "perfil.toml")  # exemplo: capital 1.000.000
ID = "pncp~1-1-000001/2026"
VERSAO = "v-atual"
DOCUMENTOS: list[dict[str, object]] = [{"sequencial": 1, "sha256": "a", "sha256_aberto": "b"}]
HASH = hash_dos_documentos(TextoEval(edital=ID, documentos=DOCUMENTOS, paginas=[]))
PAGINA_1 = "O capital social mínimo de R$ 2.000.000,00 é exigido; atestado de 500 m de rede."
PAGINA_2 = "Fica vedada a participação em consórcio."


def _gabarito(
    exigencias: Exigencias,
    conferido: bool = True,
    conjunto: Literal["ajuste", "teste"] = "ajuste",
) -> Gabarito:
    return Gabarito(
        edital=ID,
        documentos=[],
        conjunto=conjunto,
        conferido=conferido,
        conferido_por="teste" if conferido else None,
        conferido_em=date(2026, 11, 29) if conferido else None,
        observacoes="",
        exigencias=exigencias,
    )


def _valor(numero: str, trecho: str, pagina: int = 1) -> ValorEvidencia:
    return ValorEvidencia(numero=Decimal(numero), trecho=trecho, pagina=pagina)


def _consorcio(pagina: int = 2) -> CategoriaEvidencia:
    return CategoriaEvidencia(valor="vedado", trecho="Fica vedada a participação", pagina=pagina)


def _texto(raiz: Path) -> None:
    (raiz / "textos").mkdir(parents=True, exist_ok=True)
    corpo = {"edital": ID, "documentos": DOCUMENTOS, "paginas": [PAGINA_1, PAGINA_2]}
    (raiz / "textos" / "pncp_1-1-000001_2026.json").write_text(json.dumps(corpo), "utf-8")


def _analise(
    exigencias: Exigencias,
    versao: str = VERSAO,
    hash_documentos: str = HASH,
    veredito: str = "verificar",
) -> AnaliseParaEval:
    return AnaliseParaEval(exigencias, False, versao, hash_documentos, veredito)


def _relatorio(
    raiz: Path,
    gabarito: Gabarito,
    analise: AnaliseParaEval,
    conjunto: Literal["ajuste", "teste"] = "ajuste",
) -> RelatorioGravadas:
    return relatorio_gravadas(raiz, [gabarito], {ID: analise}, PERFIL, VERSAO, conjunto)


CAPITAL_GAB = _valor("2000000", "capital social mínimo de R$ 2.000.000,00")


def test_zero_conferidos_diz_claramente(tmp_path: Path) -> None:
    (tmp_path / "gabarito").mkdir()
    gab = _gabarito(Exigencias(), conferido=False)
    (tmp_path / "gabarito" / "pncp_1-1-000001_2026.json").write_text(gab.model_dump_json(), "utf-8")
    assert gabaritos_conferidos(tmp_path) == []
    texto = gravadas_para_texto(RelatorioGravadas(), "m")
    assert texto.startswith("Nenhum gabarito conferido no conjunto ajuste")


def test_lastro_exige_numero_do_gabarito_no_trecho_e_mesma_pagina(tmp_path: Path) -> None:
    _texto(tmp_path)
    gab = Exigencias(capital_social_minimo=CAPITAL_GAB, consorcio=_consorcio())
    # Trecho que existe no texto (a ancoragem do pipeline garante isso), mas sem o número.
    ia = Exigencias(
        capital_social_minimo=_valor("2000000", "O capital social mínimo de R$"),
        consorcio=_consorcio(pagina=1),
    )
    r = _relatorio(tmp_path, _gabarito(gab), _analise(ia))

    assert (r.lastro_certo, r.lastro_pares) == (0, 1)
    assert (r.pagina_certa, r.pagina_pares) == (0, 1)
    assert r.integridade_lastro == 0.5  # o consórcio "na página 1" não está nela

    ok = _relatorio(tmp_path, _gabarito(gab), _analise(gab))
    assert ok.precisao_lastro == 1.0 and ok.acerto_pagina == 1.0
    assert ok.integridade_lastro == 1.0


def test_lastro_de_atestado_aceita_a_quantidade_do_gabarito(tmp_path: Path) -> None:
    _texto(tmp_path)
    atestado = Atestado(
        descricao="rede",
        quantidade=Decimal("500"),
        unidade="m",
        trecho="atestado de 500 m de rede",
        pagina=1,
    )
    r = _relatorio(
        tmp_path,
        _gabarito(Exigencias(atestados=[atestado])),
        _analise(Exigencias(atestados=[atestado])),
    )
    assert (r.lastro_certo, r.lastro_pares) == (1, 1)


def test_recall_e_falso_apto(tmp_path: Path) -> None:
    _texto(tmp_path)
    # Gabarito: capital de 2 milhões (perfil tem 1 milhão → inapto) e consórcio vedado.
    gabarito = _gabarito(Exigencias(capital_social_minimo=CAPITAL_GAB, consorcio=_consorcio()))
    # A IA perdeu o capital: diz apto (falso). O veredito gravado era outro.
    r = _relatorio(tmp_path, gabarito, _analise(Exigencias(consorcio=_consorcio())))

    assert r.conferidos == 1 and r.editais == 1
    assert r.por_campo["capital_social_minimo"].recall == 0.0
    assert r.por_campo["consorcio"].recall == 1.0
    assert r.aptos_ia == 1 and r.falsos_aptos == [ID]
    assert r.veredito_desatualizado == [ID]
    texto = gravadas_para_texto(r, "m")
    assert "falso apto causado pela extração: 1 de 1" in texto
    assert "Diagnóstico (não é qualidade)" in texto and "Recall por campo" in texto


def test_apto_verdadeiro_nao_e_falso(tmp_path: Path) -> None:
    _texto(tmp_path)
    capital = _valor("500000", "capital social mínimo de R$ 2.000.000,00")
    gab = Exigencias(capital_social_minimo=capital)
    r = _relatorio(tmp_path, _gabarito(gab), _analise(gab, veredito="apto"))
    assert r.aptos_ia == 1 and r.falsos_aptos == []
    assert r.veredito_desatualizado == []


def test_teste_so_com_conjunto_teste(tmp_path: Path) -> None:
    _texto(tmp_path)
    gab = _gabarito(Exigencias(), conjunto="teste")
    analise = _analise(Exigencias())
    assert _relatorio(tmp_path, gab, analise).conferidos == 0
    assert _relatorio(tmp_path, gab, analise, conjunto="teste").editais == 1


def test_incomparaveis_ficam_fora(tmp_path: Path) -> None:
    gab = _gabarito(Exigencias(capital_social_minimo=CAPITAL_GAB))
    sem_texto = _relatorio(tmp_path, gab, _analise(Exigencias()))
    assert sem_texto.incomparaveis == {ID: "sem texto do eval"}

    _texto(tmp_path)
    antiga = _relatorio(tmp_path, gab, _analise(Exigencias(), versao="v-velha"))
    assert antiga.incomparaveis == {ID: "versão do prompt v-velha"}
    outros = _relatorio(tmp_path, gab, _analise(Exigencias(), hash_documentos="x"))
    assert outros.incomparaveis == {ID: "documentos diferentes dos do texto do eval"}
    assert outros.editais == 0 and not outros.por_campo
    assert "incomparável" in gravadas_para_texto(outros, "m")


def test_hash_dos_documentos_igual_ao_do_pipeline() -> None:
    import hashlib

    esperado = hashlib.sha256(b"1:b").hexdigest()
    assert HASH == esperado
    sem_aberto = TextoEval(edital=ID, documentos=[{"sequencial": 1, "sha256": "a"}], paginas=[])
    assert hash_dos_documentos(sem_aberto) == hashlib.sha256(b"1:a").hexdigest()


def test_conferido_sem_analise_fica_fora(tmp_path: Path) -> None:
    r = relatorio_gravadas(tmp_path, [_gabarito(Exigencias())], {}, PERFIL, VERSAO)
    assert r.conferidos == 1 and r.editais == 0 and r.sem_analise == [ID]
    assert "sem análise gravada" in gravadas_para_texto(r, "m")


def test_outra_ocorrencia_valida_conta_como_pagina_certa(tmp_path: Path) -> None:
    # A cláusula do capital se repete na página 2 (minuta); o gabarito aponta a página 1.
    (tmp_path / "textos").mkdir()
    paginas = [PAGINA_1, "Minuta: " + PAGINA_1, PAGINA_2]
    corpo = {"edital": ID, "documentos": DOCUMENTOS, "paginas": paginas}
    (tmp_path / "textos" / "pncp_1-1-000001_2026.json").write_text(json.dumps(corpo), "utf-8")
    gab = Exigencias(capital_social_minimo=CAPITAL_GAB)
    na_minuta = Exigencias(
        capital_social_minimo=_valor("2000000", CAPITAL_GAB.trecho, pagina=2),
    )
    fora = Exigencias(capital_social_minimo=_valor("2000000", CAPITAL_GAB.trecho, pagina=3))

    assert _relatorio(tmp_path, _gabarito(gab), _analise(na_minuta)).precisao_lastro == 1.0
    assert _relatorio(tmp_path, _gabarito(gab), _analise(fora)).precisao_lastro == 0.0
