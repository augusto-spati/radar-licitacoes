"""Aderência na API: nota e quebra na lista e no detalhe, ordenar por aderência e portas."""

import copy
import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import TracebackType
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from radar.analise import AnaliseEdital, carregar_config_ia, carregar_perfil, gravar_perfil_resumo
from radar.api.app import criar_app
from radar.editais import ResultadoBusca, registrar

RAIZ = Path(__file__).resolve().parent.parent.parent
AMOSTRA: dict[str, Any] = json.loads(
    (RAIZ / "tests" / "dados" / "registro_pregao.json").read_text(encoding="utf-8")
)
AGORA = datetime(2026, 11, 26, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
MODELO = carregar_config_ia(RAIZ / "config" / "ia.toml").modelo_padrao


class _SessaoEmprestada:
    def __init__(self, sessao: Session) -> None:
        self._sessao = sessao

    def __enter__(self) -> Session:
        return self._sessao

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        erro: BaseException | None,
        pilha: TracebackType | None,
    ) -> None:
        return None


def _app(sessao: Session, pasta: Path, com_aderencia: bool = True) -> TestClient:
    filtro = pasta / "filtro.toml"
    filtro.write_text(
        'ufs = ["SP", "PE"]\nmodalidades = [6]\n\n'
        '[linhas]\ncomercial = ["religacao"]\nredes = ["rede de agua"]\n',
        encoding="utf-8",
    )
    if com_aderencia:
        shutil.copy(RAIZ / "config" / "aderencia.toml", pasta / "aderencia.toml")
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    return TestClient(criar_app(fabrica, filtro, relogio=lambda: AGORA))


@pytest.fixture
def cliente(sessao: Session, tmp_path: Path) -> TestClient:
    return _app(sessao, tmp_path)


def _registro(numero: str, objeto: str, municipio: str, uf: str, **campos: Any) -> dict[str, Any]:
    registro = copy.deepcopy(AMOSTRA)
    registro["numeroControlePNCP"] = numero
    registro["objetoCompra"] = objeto
    registro["unidadeOrgao"]["ufSigla"] = uf
    registro["unidadeOrgao"]["municipioNome"] = municipio
    registro["dataEncerramentoProposta"] = "2026-12-11T10:00:00"
    registro["situacaoCompraId"] = 1
    registro["valorTotalEstimado"] = 800000.0
    registro.update(campos)
    return registro


def _perfil(sessao: Session) -> None:
    """O perfil de exemplo (bases fictícias em Campinas/SP e Curitiba/PR), como se fosse real."""
    perfil = carregar_perfil(RAIZ / "config" / "perfil.toml").model_copy(update={"exemplo": False})
    gravar_perfil_resumo(sessao, perfil, AGORA)
    sessao.flush()


def _analise(sessao: Session, id_na_fonte: str, veredito: str, itens: list[dict[str, Any]]) -> None:
    sessao.add(
        AnaliseEdital(
            fonte="pncp",
            id_na_fonte=id_na_fonte,
            modelo=MODELO,
            versao_prompt="v1",
            hash_documentos="h",
            veredito=veredito,
            incompleta=False,
            exigencias={},
            comparacao={"veredito": veredito, "itens": itens},
            trechos=0,
            trechos_invalidos=0,
            achados_descartados=0,
            truncado=False,
            tokens_entrada=1,
            tokens_saida=1,
            custo_usd=0,
            criada_em=datetime(2026, 11, 25, 12, tzinfo=UTC),
        )
    )
    sessao.flush()


def _base(sessao: Session) -> None:
    registrar(
        sessao,
        [
            # Prazo igual: a prioridade desempata por fonte e id ("a" antes de "b").
            _registro("a/2026", "Implantação de rede de água", "Recife", "PE"),
            _registro("b/2026", "Corte e religação de ligações", "Limeira", "SP"),
        ],
    )


def _editais(resposta: Any) -> list[dict[str, Any]]:
    assert resposta.status_code == 200, resposta.text
    return cast(list[dict[str, Any]], resposta.json()["editais"])


def test_lista_traz_nota_e_quebra_por_criterio(cliente: TestClient, sessao: Session) -> None:
    _base(sessao)
    _perfil(sessao)

    editais = {e["id_publico"]: e for e in _editais(cliente.get("/api/editais"))}

    perto = editais["pncp~b/2026"]["aderencia"]
    longe = editais["pncp~a/2026"]["aderencia"]
    assert perto["pontos"] > longe["pontos"]
    assert [c["criterio"] for c in perto["criterios"]] == [
        "linha_servico",
        "habilitacao",
        "valor",
        "cliente",
        "geografia",
        "duracao",
        "concorrencia",
    ]
    geografia = next(c for c in perto["criterios"] if c["criterio"] == "geografia")
    assert geografia["pontos"] == geografia["maximo"] == 10
    assert "Sede (exemplo)" in geografia["motivo"]
    assert perto["portas"] == []


def test_ordenar_por_aderencia_decide_antes_do_limite(cliente: TestClient, sessao: Session) -> None:
    _base(sessao)
    _perfil(sessao)

    padrao = _editais(cliente.get("/api/editais", params={"limite": 1}))
    por_nota = _editais(cliente.get("/api/editais", params={"limite": 1, "ordenar": "aderencia"}))

    assert [e["id_publico"] for e in padrao] == ["pncp~a/2026"]
    assert [e["id_publico"] for e in por_nota] == ["pncp~b/2026"]
    assert cliente.get("/api/editais", params={"ordenar": "outra"}).status_code == 422


def test_detalhe_traz_nota_e_porta_sem_esconder(cliente: TestClient, sessao: Session) -> None:
    _base(sessao)
    _perfil(sessao)
    _analise(
        sessao,
        "b/2026",
        "inapto",
        [{"campo": "me_epp", "situacao": "nao_atende", "exigido": "exclusiva", "trecho": "x"}],
    )

    detalhe = cliente.get("/api/editais/pncp~b/2026").json()
    na_lista = [e["id_publico"] for e in _editais(cliente.get("/api/editais"))]

    assert detalhe["aderencia"]["portas"] == [
        {
            "chave": "me_epp",
            "rotulo": "Fora: exclusivo ME/EPP",
            "motivo": "edital exclusivo para ME/EPP",
            "fora": True,
        }
    ]
    habilitacao = next(
        c for c in detalhe["aderencia"]["criterios"] if c["criterio"] == "habilitacao"
    )
    assert habilitacao["pontos"] == 0
    assert "pncp~b/2026" in na_lista


def test_concorrencia_usa_o_desconto_mediano_do_orgao(cliente: TestClient, sessao: Session) -> None:
    _base(sessao)
    _perfil(sessao)
    passados = [
        _registro(f"p{i}/2025", "Religação de ligações", "Limeira", "SP",
                  dataEncerramentoProposta="2026-06-01T10:00:00", situacaoCompraId=2)
        for i in range(3)
    ]  # fmt: skip
    registrar(sessao, passados)
    for i, desconto in enumerate(("0.30", "0.35", "0.40")):
        sessao.add(
            ResultadoBusca(
                fonte="pncp",
                id_na_fonte=f"p{i}/2025",
                buscado_em=AGORA,
                itens=1,
                situacao="homologada",
                desconto=Decimal(desconto),
            )
        )
    sessao.flush()

    edital = cliente.get("/api/editais/pncp~b/2026").json()
    concorrencia = next(
        c for c in edital["aderencia"]["criterios"] if c["criterio"] == "concorrencia"
    )

    assert concorrencia["pontos"] == 1
    assert "35%" in concorrencia["motivo"]


def test_sem_config_de_aderencia_a_nota_vem_nula(sessao: Session, tmp_path: Path) -> None:
    cliente = _app(sessao, tmp_path, com_aderencia=False)
    _base(sessao)

    editais = _editais(cliente.get("/api/editais", params={"ordenar": "aderencia"}))

    assert [e["aderencia"] for e in editais] == [None, None]


def test_lista_traz_estimados_e_soma_da_quebra(cliente: TestClient, sessao: Session) -> None:
    _base(sessao)
    _perfil(sessao)

    for edital in _editais(cliente.get("/api/editais")):
        aderencia = edital["aderencia"]
        assert sum(c["pontos"] for c in aderencia["criterios"]) == aderencia["pontos"]
        assert sum(c["maximo"] for c in aderencia["criterios"]) == 100
        estimados = sum(1 for c in aderencia["criterios"] if c["estimado"])
        assert aderencia["estimados"] == estimados
        # Sem análise e sem histórico do órgão: habilitação, duração e concorrência.
        assert estimados >= 3 and aderencia["baixa_confianca"]


def test_ordenar_por_encaixe_manda_porta_fora_para_o_fim(
    cliente: TestClient, sessao: Session
) -> None:
    _base(sessao)
    _perfil(sessao)
    # b/2026 seria o primeiro pela nota; exclusivo ME/EPP, vai para depois do a/2026.
    _analise(sessao, "b/2026", "inapto", [{"campo": "me_epp", "situacao": "nao_atende"}])

    editais = _editais(cliente.get("/api/editais", params={"ordenar": "aderencia"}))

    assert [e["id_publico"] for e in editais] == ["pncp~a/2026", "pncp~b/2026"]
    assert editais[1]["aderencia"]["pontos"] <= 30


def test_ordenar_por_encaixe_avalia_so_o_teto_da_prioridade(
    cliente: TestClient, sessao: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    import radar.api.app as app

    _base(sessao)
    _perfil(sessao)
    monkeypatch.setattr(app, "TETO_ORDENAR_ENCAIXE", 1)

    editais = _editais(
        cliente.get("/api/editais", params={"ordenar": "aderencia", "todos": "true"})
    )

    # Só o primeiro da prioridade (a/2026) entra na conta, mesmo com b/2026 de nota maior.
    assert [e["id_publico"] for e in editais] == ["pncp~a/2026"]


def test_banco_sem_a_coluna_0026_nao_derruba_a_lista(cliente: TestClient, sessao: Session) -> None:
    _base(sessao)
    _perfil(sessao)
    sessao.execute(text("ALTER TABLE perfil_resumo DROP COLUMN aderencia"))
    sessao.expire_all()

    resposta = cliente.get("/api/editais")
    detalhe = cliente.get("/api/editais/pncp~b/2026")

    assert [e["aderencia"] for e in _editais(resposta)] == [None, None]
    assert detalhe.status_code == 200 and detalhe.json()["aderencia"] is None
