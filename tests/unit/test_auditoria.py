"""Auditoria independente do gabarito de referência: aplicar, convenção do pipeline, dúvida
fora da métrica e edital fora da métrica."""

import json
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from radar import cli
from radar.analise.auditoria import ORIGEM_AUDITADA, AuditoriaEdital, aplicar_auditoria
from radar.analise.evals import (
    Gabarito,
    Proveniencia,
    comparar_com_gabarito,
    id_item,
    sem_duvidas,
    validar_gabaritos,
)
from radar.analise.exigencias import (
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    ItemRisco,
)

RAIZ = Path(__file__).resolve().parents[2]
BRINQUEDO = RAIZ / "tests" / "dados" / "evals"
EDITAL = "pncp~00000000000001-1-000001/2026"
runner = CliRunner()


def _gabarito(exigencias: Exigencias) -> Gabarito:
    return Gabarito(
        edital="pncp~x",
        documentos=[],
        conjunto="ajuste",
        conferido=False,
        conferido_por=None,
        conferido_em=None,
        observacoes="",
        exigencias=exigencias,
        origem="referencia:us.anthropic.claude-sonnet-4-6",
    )


def _risco(campo: str, tipo: str, trecho: str, numero: str | None = None) -> ItemRisco:
    return ItemRisco(
        campo=campo,  # type: ignore[arg-type]
        tipo=tipo,
        numero=None if numero is None else Decimal(numero),
        trecho=trecho,
        pagina=2,
    )


def _exigencias() -> Exigencias:
    return Exigencias(
        consorcio=CategoriaEvidencia(
            valor="permitido", trecho="isoladamente ou em consórcio", pagina=1
        ),
        atestados=[
            Atestado(
                descricao="rede",
                quantidade=Decimal("0.5"),
                unidade="km",
                trecho="500 m de rede",
                pagina=3,
            ),
            Atestado(
                descricao="barragem",
                quantidade=Decimal("0.0029"),
                unidade="km",
                trecho="altura 2,90 m",
                pagina=3,
            ),
        ],
        documentos=[CategoriaEvidencia(valor="certidao_fgts", trecho="FGTS", pagina=4)],
        riscos=[
            _risco("penalidade", "outra", "0,33% por dia de atraso", "0.33"),
            _risco("reajuste", "orcamento", "reajuste pelo IPCA a partir do orçamento"),
        ],
    )


def _auditoria(
    itens: list[dict[str, Any]], faltantes: list[dict[str, Any]] | None = None
) -> AuditoriaEdital:
    return AuditoriaEdital.model_validate(
        {"edital": "x", "itens": itens, "faltantes": faltantes or []}
    )


def _todos(**trocas: dict[str, Any]) -> list[dict[str, Any]]:
    padrao = {
        "consorcio": {"campo": "consorcio", "indice": None, "veredito": "confirma"},
        "at0": {"campo": "atestados", "indice": 0, "veredito": "confirma"},
        "at1": {"campo": "atestados", "indice": 1, "veredito": "confirma"},
        "doc": {"campo": "documentos", "indice": 0, "veredito": "confirma"},
        "pen": {"campo": "riscos", "indice": 0, "veredito": "confirma"},
        "rea": {"campo": "riscos", "indice": 1, "veredito": "confirma"},
    }
    padrao.update(trocas)
    return list(padrao.values())


def test_aplicar_cada_veredito_e_proveniencia() -> None:
    gabarito = _gabarito(_exigencias())
    auditoria = _auditoria(
        _todos(
            consorcio={
                "campo": "consorcio",
                "indice": None,
                "veredito": "remove",
                "motivo": "art. 14",
            },
            at1={
                "campo": "atestados",
                "indice": 1,
                "veredito": "corrige",
                "motivo": "altura",
                "correcao": {"quantidade": "2.9", "unidade": "m"},
            },
            doc={
                "campo": "documentos",
                "indice": 0,
                "veredito": "duvida",
                "motivo": "certidão alternativa?",
            },
            pen={
                "campo": "riscos",
                "indice": 0,
                "veredito": "corrige",
                "correcao": {"tipo": "multa"},
            },
            rea={
                "campo": "riscos",
                "indice": 1,
                "veredito": "corrige",
                "correcao": {"tipo": "IPCA"},
            },
        ),
        [
            {
                "campo": "consorcio",
                "item": {"valor": "vedado", "trecho": "vedado o consórcio", "pagina": 5},
                "motivo": "12.2 e",
            }
        ],
    )

    novo, r = aplicar_auditoria(gabarito, auditoria)

    assert novo.origem == ORIGEM_AUDITADA
    assert novo.exigencias.consorcio is not None and novo.exigencias.consorcio.valor == "vedado"
    barragem = novo.exigencias.atestados[1]
    assert (barragem.quantidade, barragem.unidade) == (Decimal("0.0029"), "km")  # convenção
    penalidade, reajuste = novo.exigencias.riscos
    assert penalidade.tipo == "outra"  # o trecho não diz "multa": o pipeline dá "outra"
    assert (reajuste.tipo, reajuste.descricao) == ("orcamento", "IPCA")
    assert len(r.convencao) == 3
    assert r.vereditos == {"confirma": 1, "remove": 1, "corrige": 3, "duvida": 1, "acrescenta": 1}
    vereditos = {p.veredito for p in novo.auditoria.values()}
    assert vereditos == {"confirma", "corrige", "duvida", "acrescenta"}
    assert novo.ids_em_duvida() == {id_item("documentos", "FGTS", 4)}
    assert "Removido pela auditoria: consorcio: permitido" in novo.observacoes
    assert r.duvidas[0]["campo"] == "documentos"


def test_auditoria_que_nao_fecha_com_o_gabarito_falha() -> None:
    with pytest.raises(ValueError, match="não fecha"):
        aplicar_auditoria(_gabarito(_exigencias()), _auditoria(_todos()[:-1]))


def test_faltante_em_escalar_preenchido_vira_aviso() -> None:
    auditoria = _auditoria(
        _todos(),
        [{"campo": "consorcio", "item": {"valor": "vedado", "trecho": "outro", "pagina": 5}}],
    )
    novo, r = aplicar_auditoria(_gabarito(_exigencias()), auditoria)
    assert novo.exigencias.consorcio is not None and novo.exigencias.consorcio.valor == "permitido"
    assert r.avisos and "já tem" in r.avisos[0]


def test_duvida_fica_fora_da_metrica() -> None:
    exigencias = _exigencias()
    gabarito = _gabarito(exigencias).model_copy(
        update={
            "auditoria": {
                id_item("consorcio", "isoladamente ou em consórcio", 1): Proveniencia(
                    fonte="auditoria", veredito="duvida"
                ),
                id_item("documentos", "FGTS", 4): Proveniencia(
                    fonte="auditoria", veredito="duvida"
                ),
            }
        }
    )
    previsto = Exigencias(
        documentos=[CategoriaEvidencia(valor="certidao_fgts", trecho="t", pagina=1)]
    )

    p, e, pular = sem_duvidas(previsto, gabarito)
    contagens = comparar_com_gabarito(p, e, [c for c in gabarito.cobertos() if c not in pular])

    assert "consorcio" in pular and "consorcio" not in contagens
    assert (contagens["documentos"].vp, contagens["documentos"].fp, contagens["documentos"].fn) == (
        0,
        0,
        0,
    )


def test_cli_auditar_aplica_e_marca_fora_da_metrica(tmp_path: Path) -> None:
    raiz = tmp_path / "evals"
    shutil.copytree(BRINQUEDO, raiz)
    original = next((raiz / "gabarito").glob("*000001*.json"))
    dados = json.loads(original.read_text(encoding="utf-8"))
    dados.update(conferido=False, conferido_por=None, conferido_em=None, origem="referencia:s")
    (raiz / "referencia").mkdir()
    (raiz / "referencia" / original.name).write_text(json.dumps(dados), encoding="utf-8")
    gabarito = Gabarito.model_validate(dados)
    itens = []
    for campo, valor in gabarito.exigencias:
        if isinstance(valor, list):
            itens += [
                {"campo": campo, "indice": i, "veredito": "confirma"} for i in range(len(valor))
            ]
        elif valor is not None:
            itens.append({"campo": campo, "indice": None, "veredito": "confirma"})
    pasta = tmp_path / "auditoria"
    pasta.mkdir()
    (pasta / original.name).write_text(
        json.dumps({"edital": "x", "itens": itens, "faltantes": []}), encoding="utf-8"
    )
    relatorio = tmp_path / "relatorio.md"

    resultado = runner.invoke(
        cli.app,
        [
            "avaliar",
            "auditar",
            "--aplicar",
            str(pasta),
            "--fora-da-metrica",
            f"{EDITAL}=fora do domínio",
            "--relatorio",
            str(relatorio),
            "--raiz",
            str(raiz),
        ],
    )

    assert resultado.exit_code == 0, resultado.output
    novo = Gabarito.model_validate_json((raiz / "referencia" / original.name).read_text("utf-8"))
    assert novo.origem == ORIGEM_AUDITADA
    assert novo.fora_da_metrica == "fora do domínio"
    assert validar_gabaritos(raiz) == []
    assert "## Totais (1 editais)" in relatorio.read_text(encoding="utf-8")
    de_novo = runner.invoke(
        cli.app, ["avaliar", "auditar", "--aplicar", str(pasta), "--raiz", str(raiz)]
    )
    assert "já auditado" in de_novo.output


def test_pagina_da_auditoria_e_resposta_humana_resolvem_a_duvida(tmp_path: Path) -> None:
    from datetime import date

    from radar.analise.conferencia import Respostas, aplicar_respostas, cartoes_da_auditoria
    from radar.analise.referencia import escrever_gabarito

    raiz = tmp_path / "evals"
    shutil.copytree(BRINQUEDO, raiz)
    original = next((raiz / "gabarito").glob("*000001*.json"))
    gabarito = Gabarito.model_validate_json(original.read_text(encoding="utf-8"))
    capital = gabarito.exigencias.capital_social_minimo
    visita = gabarito.exigencias.visita_tecnica
    assert capital is not None and visita is not None
    id_capital = id_item("capital_social_minimo", capital.trecho, capital.pagina)
    id_visita = id_item("visita_tecnica", visita.trecho, visita.pagina)
    gabarito = gabarito.model_copy(
        update={
            "conferido": False,
            "conferido_por": None,
            "conferido_em": None,
            "origem": ORIGEM_AUDITADA,
            "auditoria": {
                id_capital: Proveniencia(fonte="auditoria", veredito="duvida", motivo="lote?"),
                id_visita: Proveniencia(fonte="auditoria", veredito="corrige", motivo="x"),
            },
        }
    )
    (raiz / "referencia").mkdir()
    escrever_gabarito(raiz / "referencia" / original.name, gabarito)
    assert validar_gabaritos(raiz) == []

    cartoes = cartoes_da_auditoria(raiz, 5, 1)
    assert [c.id for c in cartoes] == [id_capital, id_visita]
    assert cartoes[0].nota.startswith("Dúvida do auditor: lote?")

    respostas = Respostas.model_validate(
        {
            "conferido_por": "Augusto",
            "respostas": [
                {
                    "edital": EDITAL,
                    "metrica": "capital_social_minimo",
                    "id": id_capital,
                    "veredito": "certo",
                }
            ],
        }
    )
    resultado = aplicar_respostas(raiz, respostas, date(2026, 12, 1), escrever_gabarito)
    assert resultado.erros == []
    novo = Gabarito.model_validate_json((raiz / "referencia" / original.name).read_text("utf-8"))
    assert novo.ids_em_duvida() == set()
    assert novo.auditoria[id_capital].fonte == "humano"


def test_itens_com_o_mesmo_trecho_tem_ids_diferentes() -> None:
    from radar.analise.evals import itens_com_id

    trecho = "regularidade com a Fazenda Estadual ou Municipal"
    exigencias = Exigencias(
        documentos=[
            CategoriaEvidencia(valor="certidao_estadual", trecho=trecho, pagina=3),
            CategoriaEvidencia(valor="certidao_municipal", trecho=trecho, pagina=3),
        ]
    )
    ids = [ident for _, _, _, ident in itens_com_id(exigencias)]
    assert len(set(ids)) == 2
    assert ids[1] == f"{ids[0]}-2"
