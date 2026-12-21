import copy
import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import TracebackType
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from radar.api.app import criar_app
from radar.api.identidade import IDENTIDADE_LOCAL, Identidade
from radar.coleta.modelos import ColetaJanela, ColetaRetrato
from radar.editais import Triagem, registrar, registrar_normalizados
from radar.precos import PrecoItem

RAIZ = Path(__file__).resolve().parent.parent.parent
AMOSTRA: dict[str, Any] = json.loads(
    (RAIZ / "tests" / "dados" / "registro_pregao.json").read_text(encoding="utf-8")
)
AGORA = datetime(2026, 11, 26, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))


class _SessaoEmprestada:
    """Entrega a sessão do teste sem fechá-la ao fim de cada requisição."""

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


@pytest.fixture
def config_filtro(tmp_path: Path) -> Path:
    caminho = tmp_path / "filtro.toml"
    caminho.write_text(
        'ufs = ["SP", "PR"]\nmodalidades = [6]\n\n'
        '[linhas]\nperdas = ["hidrometro", "vazamento"]\nredes = ["rede de agua"]\n',
        encoding="utf-8",
    )
    return caminho


@pytest.fixture
def cliente(sessao: Session, config_filtro: Path) -> TestClient:
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    return TestClient(criar_app(fabrica, config_filtro, relogio=lambda: AGORA))


@pytest.fixture
def cliente_escrita(sessao: Session, config_filtro: Path) -> TestClient:
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    identidade = Identidade("sub-teste", "ana@exemplo.com")
    return TestClient(
        criar_app(fabrica, config_filtro, relogio=lambda: AGORA, identidade_fixa=identidade)
    )


@pytest.fixture
def outro_cliente(sessao: Session, config_filtro: Path) -> TestClient:
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    identidade = Identidade("sub-outro", "bia@exemplo.com")
    return TestClient(
        criar_app(fabrica, config_filtro, relogio=lambda: AGORA, identidade_fixa=identidade)
    )


def _registro(
    numero: str,
    objeto: str,
    uf: str = "SP",
    encerramento: str | None = "2026-12-11T10:00:00",
    valor: float | None = 1369661.52,
) -> dict[str, Any]:
    registro = copy.deepcopy(AMOSTRA)
    registro["numeroControlePNCP"] = numero
    registro["objetoCompra"] = objeto
    registro["unidadeOrgao"]["ufSigla"] = uf
    registro["dataEncerramentoProposta"] = encerramento
    registro["valorTotalEstimado"] = valor
    registro["situacaoCompraId"] = 1
    return registro


def test_status_sem_coleta_devolve_nulo(cliente: TestClient) -> None:
    resposta = cliente.get("/api/status")

    assert resposta.status_code == 200
    assert resposta.json() == {"atualizado_em": None}


def test_status_com_coleta_devolve_iso_com_fuso(cliente: TestClient, sessao: Session) -> None:
    sessao.add(
        ColetaJanela(
            endpoint="publicacao",
            data_ini=AGORA.date(),
            data_fim=AGORA.date(),
            modalidade=6,
            status="concluida",
            paginas=1,
            registros=1,
            concluida_em=datetime(2026, 11, 26, 15, 30, tzinfo=UTC),
        )
    )
    sessao.flush()

    atualizado = cliente.get("/api/status").json()["atualizado_em"]

    assert datetime.fromisoformat(atualizado) == datetime(2026, 11, 26, 15, 30, tzinfo=UTC)
    assert atualizado.endswith("-03:00")


def test_lista_abertos_ordenados_por_prazo(cliente: TestClient, sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("tarde/2026", "Conserto de vazamento", encerramento="2026-12-20T10:00:00"),
            _registro("cedo/2026", "Conserto de vazamento", encerramento="2026-12-01T10:00:00"),
            _registro("velho/2026", "Conserto de vazamento", encerramento="2026-11-20T10:00:00"),
        ],
    )

    abertos = cliente.get("/api/editais").json()
    todos = cliente.get("/api/editais", params={"todos": "true"}).json()

    assert [e["id_publico"] for e in abertos["editais"]] == ["pncp~cedo/2026", "pncp~tarde/2026"]
    assert [e["id_publico"] for e in todos["editais"]] == [
        "pncp~velho/2026",
        "pncp~cedo/2026",
        "pncp~tarde/2026",
    ]
    assert abertos["editais"][0]["data_encerramento_proposta"] == "2026-12-01T10:00:00"
    assert abertos["editais"][0]["linhas"] == ["perdas"]
    assert abertos["atualizado_em"] is None


def test_lista_filtra_linha_e_uf(cliente: TestClient, sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("perdas-sp/2026", "Conserto de vazamento", "SP"),
            _registro("perdas-pr/2026", "Conserto de vazamento", "PR"),
            _registro("redes-sp/2026", "Manutenção de rede de água", "SP"),
        ],
    )

    por_linha = cliente.get("/api/editais", params={"linha": "redes"}).json()
    por_uf = cliente.get("/api/editais", params=[("uf", "PR")]).json()
    por_duas_ufs = cliente.get("/api/editais", params=[("uf", "PR"), ("uf", "SP")]).json()

    assert [e["id_publico"] for e in por_linha["editais"]] == ["pncp~redes-sp/2026"]
    assert [e["id_publico"] for e in por_uf["editais"]] == ["pncp~perdas-pr/2026"]
    assert len(por_duas_ufs["editais"]) == 3


@pytest.mark.parametrize(
    ("params", "campo"),
    [({"linha": "inexistente"}, "linha"), ([("uf", "BA")], "uf")],
)
def test_linha_ou_uf_fora_dos_criterios_422_da_validacao(
    cliente: TestClient, params: Any, campo: str
) -> None:
    # Enum vindo do filtro.toml: o FastAPI valida e responde no formato padrão.
    resposta = cliente.get("/api/editais", params=params)

    assert resposta.status_code == 422
    [erro] = resposta.json()["detail"]
    assert erro["loc"][:2] == ["query", campo]
    assert erro["type"] == "enum"


def test_openapi_traz_linhas_e_ufs_dos_criterios(cliente: TestClient) -> None:
    esquemas = cliente.app.openapi()["components"]["schemas"]  # type: ignore[attr-defined]

    assert esquemas["Linha"]["enum"] == ["perdas", "redes"]
    assert esquemas["UF"]["enum"] == ["SP", "PR"]


def test_detalhe_com_barra_no_id(cliente: TestClient, sessao: Session) -> None:
    numero = "00394460000141-1-000123/2026"
    registrar(sessao, [_registro(numero, "Leitura de hidrômetros e vazamento")])

    resposta = cliente.get(f"/api/editais/pncp~{numero}")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert (corpo["fonte"], corpo["id_publico"]) == ("pncp", f"pncp~{numero}")
    assert corpo["link_origem"]  # o da fonte ou, na falta, o do PNCP
    assert set(corpo["linhas"]) == {"perdas"}
    assert corpo["orgao_cnpj"]
    assert corpo["situacao_nome"]
    assert corpo["situacao_normalizada"] == "aberta"
    assert corpo["data_publicacao"]
    assert "data_abertura_proposta" in corpo


def test_detalhe_inexistente_404(cliente: TestClient) -> None:
    resposta = cliente.get("/api/editais/nao/existe/2026")

    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "edital não encontrado"}


# Toda rota com `{id_publico:path}`, com o corpo que passaria na validação: o NUL (`%00`) e o
# substituto solto chegam ao id depois de decodificada a URL.
_ROTAS_COM_ID: list[tuple[str, str, dict[str, Any]]] = [
    ("GET", "/api/editais/{id}", {}),
    ("GET", "/api/historicos/{id}", {}),
    ("GET", "/api/precos/{id}", {}),
    ("GET", "/api/planilhas/{id}", {}),
    ("GET", "/api/analises/{id}", {}),
    ("GET", "/api/mercado/editais/{id}", {}),
    ("GET", "/api/contestaveis/{id}", {}),
    ("GET", "/api/agenda/{id}.ics", {}),
    ("PUT", "/api/triagem/{id}", {"json": {"estado": "participar"}}),
    ("DELETE", "/api/triagem/{id}", {}),
    ("PUT", "/api/acompanhamento/{id}", {"json": {"etapa": "proposta_enviada"}}),
    ("DELETE", "/api/acompanhamento/{id}", {}),
    ("GET", "/api/checklist/{id}", {}),
    ("PUT", "/api/checklist/{id}", {"json": {"item": "Garantia", "feito": True}}),
    ("DELETE", "/api/checklist/{id}", {"params": {"item": "Garantia"}}),
    ("PUT", "/api/adiar/{id}", {"json": {"ate": "2026-12-01"}}),
    ("DELETE", "/api/adiar/{id}", {}),
    ("GET", "/api/anotacoes/{id}", {}),
    ("POST", "/api/anotacoes/{id}", {"json": {"texto": "Ligar para o órgão"}}),
    ("DELETE", "/api/anotacoes/{id}/1", {}),
    (
        "POST",
        "/api/contestacoes/{id}",
        {"json": {"campo": "capital_social_minimo", "trecho": "capital", "tipo": "errado"}},
    ),
]


@pytest.mark.parametrize("id_ruim", ["pncp~a%00b", "pncp~%00", "pncp~a%ED%A0%80b"])
@pytest.mark.parametrize(("metodo", "rota", "argumentos"), _ROTAS_COM_ID)
def test_id_com_caractere_invalido_nao_derruba(
    cliente_escrita: TestClient, metodo: str, rota: str, argumentos: dict[str, Any], id_ruim: str
) -> None:
    """Antes o NUL ia até o Postgres e a rota respondia 500 (`psycopg.DataError`)."""
    resposta = cliente_escrita.request(metodo, rota.format(id=id_ruim), **argumentos)

    # O DELETE idempotente (anotação que não existe) continua 204; as outras não acham o edital.
    assert resposta.status_code in (404, 204), (metodo, rota, resposta.status_code, resposta.text)
    if metodo != "DELETE":
        assert resposta.status_code == 404


def test_valor_sai_como_string_decimal(cliente: TestClient, sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("com-valor/2026", "Conserto de vazamento", valor=1369661.52),
            _registro("sem-valor/2026", "Conserto de vazamento", valor=None),
        ],
    )

    editais = {e["id_publico"]: e for e in cliente.get("/api/editais").json()["editais"]}

    assert editais["pncp~com-valor/2026"]["valor_estimado"] == "1369661.52"
    assert editais["pncp~sem-valor/2026"]["valor_estimado"] is None


def test_valor_e_municipio_tirados_do_edital_quando_a_fonte_nao_traz(
    cliente: TestClient, sessao: Session
) -> None:
    from sqlalchemy import text

    registro = _registro("sem-valor/2026", "Conserto de vazamento", valor=None)
    registro["unidadeOrgao"]["municipioNome"] = None
    registrar(sessao, [registro, _registro("sigiloso/2026", "Conserto de vazamento", valor=None)])
    _gravar_analise(sessao, "sem-valor/2026")
    _gravar_analise(sessao, "sigiloso/2026")
    sessao.execute(
        text(
            "UPDATE analise_edital SET valor_estimado_edital = 2500000.00, "
            "municipio_edital = 'Ponta Grossa' WHERE id_na_fonte = 'sem-valor/2026'"
        )
    )
    sessao.execute(
        text(
            "UPDATE analise_edital SET orcamento_sigiloso = true "
            "WHERE id_na_fonte = 'sigiloso/2026'"
        )
    )

    detalhe = cliente.get("/api/editais/pncp~sem-valor/2026").json()
    assert (detalhe["valor_estimado"], detalhe["municipio"]) == ("2500000.00", "Ponta Grossa")
    assert detalhe["valor_do_edital"] and detalhe["municipio_do_edital"]
    assert not detalhe["orcamento_sigiloso"]
    editais = {e["id_publico"]: e for e in cliente.get("/api/editais").json()["editais"]}
    assert editais["pncp~sem-valor/2026"]["valor_do_edital"]
    sigiloso = editais["pncp~sigiloso/2026"]
    assert sigiloso["valor_estimado"] is None and sigiloso["orcamento_sigiloso"]
    assert sigiloso["municipio"] == "São Luís" and not sigiloso["municipio_do_edital"]


def _gravar_analise(
    sessao: Session,
    id_na_fonte: str,
    pagina: int = 4,
    segundo_documento: bool = False,
    leitura: tuple[int, int] | None = (1, 1),
) -> None:
    from radar.analise import AnaliseEdital, DocumentoEdital, carregar_config_ia

    modelo = carregar_config_ia(RAIZ / "config" / "ia.toml").modelo_padrao
    item = {
        "campo": "capital_social_minimo",
        "situacao": "atende",
        "exigido": "R$ 250.000,00",
        "perfil": "R$ 1.000.000,00",
        "motivo": "perfil ≥ exigido",
        "trecho": "capital social mínimo de R$ 250.000,00",
        "pagina": pagina,
    }
    sessao.add_all(
        [
            AnaliseEdital(
                fonte="pncp",
                id_na_fonte=id_na_fonte,
                modelo=modelo,
                versao_prompt="abc123def456",
                hash_documentos="h",
                veredito="apto",
                incompleta=False,
                exigencias={},
                comparacao={"veredito": "apto", "itens": [item]},
                trechos=1,
                trechos_invalidos=0,
                achados_descartados=0,
                truncado=False,
                tokens_entrada=10,
                tokens_saida=5,
                custo_usd=0,
                documentos_lidos=None if leitura is None else leitura[0],
                documentos_disponiveis=None if leitura is None else leitura[1],
                criada_em=datetime(2026, 11, 27, 12, tzinfo=UTC),
            ),
            DocumentoEdital(
                fonte="pncp",
                id_na_fonte=id_na_fonte,
                sequencial=1,
                titulo="edital.pdf",
                tipo_nome="Edital",
                url="https://pncp.gov.br/pncp-api/v1/orgaos/1/compras/2026/298/arquivos/1",
                sha256="s",
                paginas=12,
                pagina_inicial=1,
                status="extraido",
                baixado_em=datetime(2026, 11, 27, 12, tzinfo=UTC),
            ),
        ]
    )
    if segundo_documento:
        sessao.add(
            DocumentoEdital(
                fonte="pncp",
                id_na_fonte=id_na_fonte,
                sequencial=2,
                titulo="termo de referencia.pdf",
                tipo_nome="Termo de Referência",
                url="https://pncp.gov.br/pncp-api/v1/orgaos/1/compras/2026/298/arquivos/2",
                sha256="t",
                paginas=5,
                pagina_inicial=13,
                status="extraido",
                baixado_em=datetime(2026, 11, 27, 12, tzinfo=UTC),
            )
        )
    sessao.flush()


def test_analise_404_sem_analise(cliente: TestClient) -> None:
    assert cliente.get("/api/analises/pncp~78200482000110-1-000298/2026").status_code == 404
    assert cliente.get("/api/analises/sem-fonte").status_code == 404


def test_analise_com_barra_no_id(cliente: TestClient, sessao: Session) -> None:
    _gravar_analise(sessao, "78200482000110-1-000298/2026")

    resposta = cliente.get("/api/analises/pncp~78200482000110-1-000298/2026")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["veredito"] == "apto"
    assert corpo["id_publico"] == "pncp~78200482000110-1-000298/2026"
    assert corpo["criada_em"] == "2026-11-27T09:00:00-03:00"
    assert "extraídas do edital por ia" in corpo["aviso"].lower()
    assert (corpo["documentos_lidos"], corpo["documentos_disponiveis"]) == (1, 1)
    assert corpo["itens"][0]["pagina"] == 4
    assert corpo["itens"][0]["documento"] == "edital.pdf"
    assert corpo["documentos"] == [
        {
            "titulo": "edital.pdf",
            "url": "https://pncp.gov.br/pncp-api/v1/orgaos/1/compras/2026/298/arquivos/1",
            "paginas": 12,
            "paginas_total": None,
            "status": "extraido",
            "baixado": True,
            "zip_sem_edital": False,
        }
    ]
    codificado = cliente.get("/api/analises/pncp~78200482000110-1-000298%2F2026")
    assert codificado.status_code == 200


def test_analise_diz_o_motivo_real_do_documento_nao_lido(
    cliente: TestClient, sessao: Session
) -> None:
    from radar.analise import ZIP_SEM_DOCUMENTO_UTIL, DocumentoEdital

    _gravar_analise(sessao, "motivo/2026")
    base = {
        "fonte": "pncp",
        "id_na_fonte": "motivo/2026",
        "tipo_nome": "Edital",
        "url": "https://pncp.gov.br/x",
        "baixado_em": AGORA,
    }
    sessao.add_all(
        [
            DocumentoEdital(**base, sequencial=2, titulo="parte 2", sha256="a", paginas=300,
                            paginas_total=835, pagina_inicial=13, status="parcial"),
            DocumentoEdital(**base, sequencial=3, titulo="parte 3", sha256="b",
                            status="falha", erro="extração passou do prazo de 120 s"),
            DocumentoEdital(**base, sequencial=4, titulo="aviso", status="falha",
                            erro="HTTP 500"),
            DocumentoEdital(**base, sequencial=5, titulo="anexos.zip", sha256="c",
                            status="nao_pdf", erro=ZIP_SEM_DOCUMENTO_UTIL),
        ]
    )  # fmt: skip
    sessao.flush()

    documentos = cliente.get("/api/analises/pncp~motivo/2026").json()["documentos"]

    resumo = {
        d["titulo"]: (d["status"], d["paginas"], d["paginas_total"], d["baixado"],
                       d["zip_sem_edital"])
        for d in documentos
    }  # fmt: skip
    assert resumo["parte 2"] == ("parcial", 300, 835, True, False)
    assert resumo["parte 3"] == ("falha", None, None, True, False)
    assert resumo["aviso"] == ("falha", None, None, False, False)
    assert resumo["anexos.zip"] == ("nao_pdf", None, None, True, True)
    assert "prazo" not in str(documentos) and "HTTP" not in str(documentos)


def test_analise_sem_config_ia_da_503_e_o_resto_funciona(
    sessao: Session, config_filtro: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RADAR_CONFIG_IA", str(tmp_path / "nao-existe.toml"))
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, config_filtro, relogio=lambda: AGORA))

    assert cliente.get("/api/analises/pncp~1-1-1/2026").status_code == 503
    assert cliente.get("/api/status").status_code == 200


def test_analise_devolve_documento_e_pagina_dentro_do_pdf(
    cliente: TestClient, sessao: Session
) -> None:
    # Página 15 do texto juntado = página 3 do 2º documento (que começa na 13).
    _gravar_analise(sessao, "78200482000110-1-000298/2026", pagina=15, segundo_documento=True)

    [item] = cliente.get("/api/analises/pncp~78200482000110-1-000298/2026").json()["itens"]

    assert item["documento"] == "termo de referencia.pdf"
    assert item["pagina"] == 3


@pytest.mark.parametrize(
    "conteudo",
    [
        "isto nao e toml = = =",
        'regiao = "us-east-2"\n',
        'regiao = "sa-east-1"\nmodelo_padrao = "x"',
        'regiao = "us-east-2"\nteto_mensal_usd = "dez"\n',
    ],
)
def test_analise_com_config_ia_invalida_da_503_e_o_resto_funciona(
    sessao: Session,
    config_filtro: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    conteudo: str,
) -> None:
    arquivo = tmp_path / "ia.toml"
    arquivo.write_text(conteudo, encoding="utf-8")
    monkeypatch.setenv("RADAR_CONFIG_IA", str(arquivo))
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, config_filtro, relogio=lambda: AGORA))

    assert cliente.get("/api/analises/pncp~1-1-1/2026").status_code == 503
    assert cliente.get("/api/status").status_code == 200


def test_analise_com_teto_nao_decimal_da_503_e_o_resto_funciona(
    sessao: Session, config_filtro: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ia = (RAIZ / "config" / "ia.toml").read_text(encoding="utf-8")
    assert "teto_mensal_usd = 40.0" in ia
    arquivo = tmp_path / "ia.toml"
    arquivo.write_text(ia.replace("teto_mensal_usd = 40.0", 'teto_mensal_usd = "dez"'), "utf-8")
    monkeypatch.setenv("RADAR_CONFIG_IA", str(arquivo))
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, config_filtro, relogio=lambda: AGORA))

    assert cliente.get("/api/analises/pncp~1-1-1/2026").status_code == 503
    assert cliente.get("/api/status").status_code == 200


def _gravar_resultado(sessao: Session, id_na_fonte: str, desconto: str | None = "0.2") -> None:
    from decimal import Decimal

    from radar.editais import ResultadoBusca

    sessao.add(
        ResultadoBusca(
            fonte="pncp",
            id_na_fonte=id_na_fonte,
            buscado_em=AGORA,
            itens=1,
            situacao="homologada",
            desconto=None if desconto is None else Decimal(desconto),
            valor_estimado_considerado=Decimal("100"),
            valor_homologado_considerado=Decimal("80"),
            vencedor_ni="111",
            vencedor_nome="Acme Ltda",
            vencedor_porte="ME",
        )
    )
    sessao.flush()


def test_historico_do_orgao(cliente: TestClient, sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("alvo/2026", "Conserto de vazamento", encerramento="2026-12-11T10:00:00"),
            _registro("velho/2025", "Troca de hidrometro", encerramento="2026-09-10T10:00:00"),
        ],
    )
    _gravar_resultado(sessao, "velho/2025")

    resposta = cliente.get("/api/historicos/pncp~alvo/2026")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["contagens"] == {"homologada": 1}
    assert corpo["total"] == 1
    assert (corpo["regime"], corpo["limite_inexequivel"]) == ("lei_14133", "0.75")
    [passada] = corpo["ultimas"]
    assert passada["id_publico"] == "pncp~velho/2025"
    assert passada["data"] == "2026-09-10T10:00:00-03:00"
    assert passada["desconto"] == "0.2"
    assert passada["valor_estimado"] == "100"
    assert passada["vencedor_nome"] == "Acme Ltda"
    assert passada["origem"] == "PNCP"
    assert corpo["vencedores"][0]["nome"] == "Acme Ltda"
    assert corpo["vencedores"][0]["vitorias"] == 1
    assert corpo["reguas"][0]["poucos_casos"] is True
    # Uma vitória só: a concentração não sai (vale com 5 ou mais).
    assert corpo["concorrencia"]["concentracao"] == {
        "amostras": 1,
        "pessoas_fisicas": 0,
        "maiores": [],
        "maior_participacao": None,
        "hhi": None,
        "poucas_amostras": True,
    }
    codificado = cliente.get("/api/historicos/pncp~alvo%2F2026")
    assert codificado.json() == corpo


def test_historico_serializa_o_dossie_de_concorrencia(cliente: TestClient, sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("alvo/2026", "Troca de hidrometro", encerramento="2026-12-11T10:00:00"),
            _registro("velho/2025", "Troca de hidrometro", encerramento="2026-09-10T10:00:00"),
        ],
    )
    _gravar_resultado(sessao, "velho/2025")

    concorrencia = cliente.get("/api/historicos/pncp~alvo/2026").json()["concorrencia"]

    assert concorrencia["linhas"] == ["perdas"]
    assert (concorrencia["amostras"], concorrencia["pessoas_fisicas"]) == (1, 0)
    assert concorrencia["poucas_amostras"] is True
    [acme] = concorrencia["concorrentes"]
    assert acme == {
        "nome": "Acme Ltda",
        "porte": "ME",
        "vitorias": 1,
        "desconto_mediano": None,  # 1 desconto só
        "descontos": 1,
        "ultimo": {
            "id_publico": "pncp~velho/2025",
            "orgao_nome": acme["ultimo"]["orgao_nome"],
            # Sem data de resultado, o encerramento, com o fuso de Brasília.
            "data": "2026-09-10T10:00:00-03:00",
            "valor_homologado": None,  # sem itens gravados
            "desconto": "0.2",
            "origem": "PNCP",
        },
    }
    incumbente = concorrencia["incumbente"]
    assert (incumbente["nome"], incumbente["contrato"]["id_publico"]) == (
        "Acme Ltda",
        "pncp~velho/2025",
    )
    assert incumbente["na_faixa"] is True


def test_historico_da_compesa_vem_do_tcepe(cliente: TestClient, sessao: Session) -> None:
    from radar.editais import ResultadoExterno
    from radar.editais.modelos import Edital

    compesa = "09769035000164"
    sessao.add(
        Edital(
            fonte="compesa",
            id_na_fonte="2026LC213CEL-1",
            objeto="Implantacao de rede de agua",
            orgao_cnpj=compesa,
            orgao_nome="COMPESA",
            uf="PE",
            modalidade_nome="Licitação",
            situacao_original="Em andamento",
            situacao_normalizada="aberta",
            valor_estimado=Decimal("3000000"),
            data_encerramento_proposta=datetime(2026, 12, 11, 10, 0),
            data_atualizacao=datetime(2026, 11, 26, 10, 0),
            bruto={"numero": "LC 213/2026 CEL-1"},
        )
    )
    sessao.add(
        ResultadoExterno(
            fonte="tce_pe",
            id_na_fonte="60120073",
            orgao_cnpj=compesa,
            orgao_nome="COMPESA",
            uf="PE",
            objeto="EXECUÇÃO DAS OBRAS E SERVIÇOS DA ADUTORA DO AGRESTE",
            numero="68/2026",
            linhas=["redes"],
            data=datetime(2026, 4, 15),
            data_resultado=datetime(2026, 7, 1, tzinfo=ZoneInfo("America/Sao_Paulo")),
            situacao="homologada",
            valor_estimado=Decimal("21883600.48"),
            valor_homologado=Decimal("20345351.99"),
            desconto=Decimal("0.0703"),
            vencedor_ni="10514594000102",
            vencedor_nome="EMCOSA EMPRESA DE CONSTRUCOES E SANEAMENTO LTDA",
        )
    )
    sessao.flush()

    corpo = cliente.get("/api/historicos/compesa~2026LC213CEL-1").json()

    assert (corpo["total"], corpo["contagens"]) == (1, {"homologada": 1})
    [passada] = corpo["ultimas"]
    assert passada["origem"] == "TCE-PE"
    assert passada["id_publico"] == "tce_pe~60120073"
    assert passada["data"] == "2026-04-15T00:00:00-03:00"
    assert passada["desconto"] == "0.0703"
    assert corpo["vencedores"][0]["nome"].startswith("EMCOSA")
    assert (corpo["regime"], corpo["limite_inexequivel"]) == ("lei_13303", "0.70")
    # Régua redes × PE × acima de 5 mi? O edital vale 3 mi: faixa 1–5 mi, sem o caso de 21 mi;
    # com poucos casos vem a régua só da linha, que tem o caso do TCE-PE.
    assert [r["casos"] for r in corpo["reguas"]] == [0, 1]


def test_historico_vazio_devolve_200(cliente: TestClient, sessao: Session) -> None:
    registrar(sessao, [_registro("alvo/2026", "Conserto de vazamento")])

    resposta = cliente.get("/api/historicos/pncp~alvo/2026")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert (corpo["total"], corpo["contagens"], corpo["ultimas"], corpo["vencedores"]) == (
        0,
        {},
        [],
        [],
    )
    assert corpo["reguas"][0]["casos"] == 0


def test_historico_404_para_edital_inexistente(cliente: TestClient) -> None:
    assert cliente.get("/api/historicos/pncp~nao/existe").status_code == 404
    assert cliente.get("/api/historicos/sem-fonte").status_code == 404


def _gravar_preco(sessao: Session, chave: str, preco: str, uf: str = "PE", item: str = "1") -> None:
    sessao.add(
        PrecoItem(
            origem="tce_pe",
            chave_origem=f"{chave}:{item}",
            uf=uf,
            orgao_nome="Compesa",
            processo="802/1/2026",  # rótulo repetido: o processo é o prefixo da chave
            descricao="HIDROMETRO FORNECIMENTO E INSTALACAO",
            unidade="UN",
            preco_com_bdi=Decimal(preco),
            preco_contratado_com_bdi=Decimal(preco) * Decimal("0.8"),
            data_base=date(2025, 6, 1),
            servico="hidrometro",
            unidade_canonica="un",
            fator_unidade=Decimal(1),
        )
    )
    sessao.flush()


def test_precos_do_edital(cliente: TestClient, sessao: Session) -> None:
    registrar(sessao, [_registro("alvo/2026", "Troca de hidrometro")])
    for i, preco in enumerate(["100", "200", "300"]):
        _gravar_preco(sessao, f"h{i}", preco)
    # Segundo item do 1º processo: conta como item, não como processo (mediana dele: 120).
    _gravar_preco(sessao, "h0", "140", item="2")

    resposta = cliente.get("/api/precos/pncp~alvo/2026")

    assert resposta.status_code == 200
    assert resposta.json() == {
        "uf": "SP",
        "referencias": [
            {
                "servico": "hidrometro",
                "rotulo": "Hidrômetro, fornecimento e instalação",
                "linha": "perdas",
                "material": None,
                "dn": None,
                "escopo": None,
                "faixa": None,
                "unidade": "un",
                "abrangencia": "outras_ufs",
                "ufs": ["PE"],
                "origens": ["tce_pe"],
                "processos_estimado": 3,
                "itens_estimado": 4,
                "mediana_estimado": "200.00",
                # Medianas por processo 120, 200 e 300 (quartis "inclusive").
                "minimo_estimado": "120.00",
                "p25_estimado": "160.00",
                "p75_estimado": "250.00",
                "maximo_estimado": "300.00",
                "processos_contratado": 3,
                "itens_contratado": 4,
                "mediana_contratado": "160.00",
                "mediana_estimado_contratados": "200.00",
                # Contratado é 80% do estimado em todo item.
                "desconto_mediano": "0.2000",
                "poucos_casos": False,
                "data_base_inicio": "2025-06-01",
                "data_base_fim": "2025-06-01",
            }
        ],
    }
    assert cliente.get("/api/precos/pncp~alvo%2F2026").json() == resposta.json()


def test_precos_vazio_sem_linha_com_servico(cliente: TestClient, sessao: Session) -> None:
    registrar(sessao, [_registro("alvo/2026", "Pavimentacao de vias")])
    _gravar_preco(sessao, "h0", "100")

    resposta = cliente.get("/api/precos/pncp~alvo/2026")

    assert resposta.status_code == 200
    assert resposta.json() == {"uf": "SP", "referencias": []}


def test_precos_vazio_sem_dados(cliente: TestClient, sessao: Session) -> None:
    registrar(sessao, [_registro("alvo/2026", "Troca de hidrometro")])

    resposta = cliente.get("/api/precos/pncp~alvo/2026")

    assert resposta.status_code == 200
    assert resposta.json()["referencias"] == []


def test_precos_404_para_edital_inexistente(cliente: TestClient) -> None:
    assert cliente.get("/api/precos/pncp~nao/existe").status_code == 404
    assert cliente.get("/api/precos/sem-fonte").status_code == 404


def _fixar_primeiro_visto(sessao: Session, id_na_fonte: str, quando: datetime) -> None:
    sessao.execute(
        text("UPDATE edital SET primeiro_visto_em = :q WHERE id_na_fonte = :i"),
        {"q": quando, "i": id_na_fonte},
    )
    sessao.flush()


def _analise_com(sessao: Session, id_na_fonte: str, veredito: str, campo: str | None) -> None:
    from radar.analise import AnaliseEdital, carregar_config_ia

    modelo = carregar_config_ia(RAIZ / "config" / "ia.toml").modelo_padrao
    itens = [] if campo is None else [{"campo": campo, "situacao": "verificar"}]
    sessao.add(
        AnaliseEdital(
            fonte="pncp",
            id_na_fonte=id_na_fonte,
            modelo=modelo,
            versao_prompt="abc123def456",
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
            criada_em=datetime(2026, 11, 27, 12, tzinfo=UTC),
        )
    )
    sessao.flush()


def _base_do_painel(sessao: Session) -> None:
    """3 em até 20 dias (a1 novo), 2 depois (corte: 2026-12-17 00:00)."""
    registrar(
        sessao,
        [
            _registro("a1/2026", "Conserto de vazamento", encerramento="2026-12-01T10:00:00"),
            _registro("a2/2026", "Conserto de vazamento", encerramento="2026-12-05T10:00:00"),
            _registro("a3/2026", "Conserto de vazamento", encerramento="2026-12-16T23:59:00"),
            _registro("b1/2026", "Conserto de vazamento", encerramento="2026-12-17T00:00:00"),
            _registro("b2/2026", "Conserto de vazamento", encerramento="2026-12-30T10:00:00"),
        ],
    )
    antigo = datetime(2026, 11, 1, tzinfo=UTC)
    for i in ("a2/2026", "a3/2026", "b1/2026", "b2/2026"):
        _fixar_primeiro_visto(sessao, i, antigo)
    _fixar_primeiro_visto(sessao, "a1/2026", AGORA - timedelta(hours=2))


def _perfil_real(sessao: Session, uf_sede: str = "SP", valor: str = "5000000") -> None:
    from radar.analise import carregar_perfil, gravar_perfil_resumo

    perfil = carregar_perfil(RAIZ / "config" / "perfil.toml").model_copy(
        update={"exemplo": False, "uf_sede": uf_sede, "valor_maximo_obra": Decimal(valor)}
    )
    gravar_perfil_resumo(sessao, perfil, AGORA)
    sessao.flush()


def test_resumo_traz_veredito_motivo_e_primeiro_visto_em(
    cliente: TestClient, sessao: Session
) -> None:
    registrar(sessao, [_registro("v1/2026", "Conserto de vazamento")])
    _analise_com(sessao, "v1/2026", "verificar", "atestados")

    e = cliente.get("/api/editais").json()["editais"][0]

    assert e["veredito"] == "verificar" and e["motivo_verificar"] == "atestados"
    assert e["primeiro_visto_em"].endswith("-03:00")


def test_lista_filtra_encerra_em_dias_novos_e_veredito(
    cliente: TestClient, sessao: Session
) -> None:
    _base_do_painel(sessao)
    _analise_com(sessao, "a2/2026", "inapto", None)

    def ids(**params: Any) -> list[str]:
        corpo = cliente.get("/api/editais", params=params).json()
        return [e["id_publico"] for e in corpo["editais"]]

    assert ids(encerra_em_dias=20) == ["pncp~a1/2026", "pncp~a2/2026", "pncp~a3/2026"]
    assert ids(novos="true") == ["pncp~a1/2026"]
    assert ids(veredito=["inapto"]) == ["pncp~a2/2026"]
    assert "pncp~a2/2026" not in ids(veredito=["apto", "verificar", "sem_analise"])


@pytest.mark.parametrize(
    "params", [{"encerra_em_dias": "366"}, {"encerra_em_dias": "-1"}, {"veredito": "talvez"}]
)
def test_recorte_invalido_422(cliente: TestClient, params: dict[str, str]) -> None:
    assert cliente.get("/api/editais", params=params).status_code == 422


def test_painel_separa_e_conta_da_mesma_base(cliente: TestClient, sessao: Session) -> None:
    _base_do_painel(sessao)

    corpo = cliente.get("/api/painel").json()

    assert corpo["contadores"] == {"reta_final": 0, "decidir": 3, "novos": 1, "abertos": 5}
    assert [s["chave"] for s in corpo["secoes"]] == [
        "reta_final",
        "decidir",
        "acompanhando",
        "mais_adiante",
        "nao_vamos",
    ]
    assert [s["total"] for s in corpo["secoes"]] == [0, 3, 0, 2, 0]


def test_painel_contador_decidir_bate_com_a_lista_filtrada(
    cliente: TestClient, sessao: Session
) -> None:
    _base_do_painel(sessao)
    painel = cliente.get("/api/painel").json()

    lista = cliente.get(
        "/api/editais",
        params={"encerra_em_dias": 20, "veredito": ["apto", "verificar", "sem_analise"]},
    )

    assert len(lista.json()["editais"]) == painel["contadores"]["decidir"]


def test_painel_sem_perfil_resumo_e_exemplo_e_ignora_veredito(
    cliente: TestClient, sessao: Session
) -> None:
    _base_do_painel(sessao)
    _analise_com(sessao, "a2/2026", "inapto", None)

    corpo = cliente.get("/api/painel").json()

    ids_decidir = [e["id_publico"] for e in corpo["secoes"][1]["editais"]]
    assert corpo["perfil_exemplo"] is True and "pncp~a2/2026" in ids_decidir


def test_painel_com_perfil_real_tira_inapto_de_decidir(
    cliente: TestClient, sessao: Session
) -> None:
    _base_do_painel(sessao)
    _analise_com(sessao, "a2/2026", "inapto", None)
    _perfil_real(sessao)

    corpo = cliente.get("/api/painel").json()

    ids = [e["id_publico"] for s in corpo["secoes"] for e in s["editais"]]
    assert corpo["perfil_exemplo"] is False and "pncp~a2/2026" not in ids
    assert corpo["contadores"]["decidir"] == 2


def test_painel_lista_fonte_atrasada_sem_texto_de_erro(
    cliente: TestClient, sessao: Session
) -> None:
    sessao.add(
        ColetaRetrato(
            fonte="sanepar",
            status="falha",
            iniciado_em=AGORA - timedelta(hours=1),
            erro="http://interno/segredo",
        )
    )
    sessao.flush()

    resposta = cliente.get("/api/painel")

    assert {"fonte": "sanepar", "motivo": "atrasado", "dados_de": None} in resposta.json()["coleta"]
    assert "interno" not in resposta.text


def test_lista_traz_perfil_exemplo(cliente: TestClient, sessao: Session) -> None:
    assert cliente.get("/api/editais").json()["perfil_exemplo"] is True
    _perfil_real(sessao)
    assert cliente.get("/api/editais").json()["perfil_exemplo"] is False


ID_PUB = "pncp~alvo/2026"


def _lista_triagem(sessao: Session, id_publico: str) -> Triagem | None:
    fonte, _, id_na_fonte = id_publico.partition("~")
    sessao.expire_all()
    return sessao.get(Triagem, (fonte, id_na_fonte))


@pytest.fixture
def _alvo(sessao: Session) -> None:
    registrar(sessao, [_registro("alvo/2026", "Conserto de vazamento")])


@pytest.mark.usefixtures("_alvo")
def test_put_triagem_grava_e_devolve_quem(cliente_escrita: TestClient, sessao: Session) -> None:
    r = cliente_escrita.put(f"/api/triagem/{ID_PUB}", json={"estado": "participar"})

    assert r.status_code == 200
    assert r.json() == {
        "estado": "participar",
        "motivo": None,
        "alterado_por": "ana",
        "alterado_em": AGORA.isoformat(),
    }
    gravada = _lista_triagem(sessao, ID_PUB)
    assert gravada is not None
    assert (gravada.estado, gravada.alterado_por) == ("participar", "ana@exemplo.com")


@pytest.mark.usefixtures("_alvo")
def test_put_triagem_troca_e_apara_o_motivo(cliente_escrita: TestClient) -> None:
    cliente_escrita.put(f"/api/triagem/{ID_PUB}", json={"estado": "avaliando"})
    r = cliente_escrita.put(
        f"/api/triagem/{ID_PUB}", json={"estado": "nao_vamos", "motivo": "  caro  "}
    )

    assert r.status_code == 200
    assert (r.json()["estado"], r.json()["motivo"]) == ("nao_vamos", "caro")


def test_put_com_barra_no_id(cliente_escrita: TestClient, sessao: Session) -> None:
    registrar_normalizados(
        sessao,
        [
            {
                "fonte": "sanepar",
                "id_na_fonte": "OE-345/26",
                "objeto": "Pesquisa de vazamentos",
                "orgao_nome": "Companhia de Saneamento",
                "orgao_cnpj": None,
                "uf": "PR",
                "municipio": None,
                "modalidade_nome": "Licitação Eletrônica",
                "situacao_original": "Abertura",
                "situacao_normalizada": "aberta",
                "valor_estimado": None,
                "data_publicacao": "2026-11-20T00:00:00",
                "data_abertura_proposta": None,
                "data_encerramento_proposta": "2026-12-10T09:00:00",
                "link_origem": None,
                "anexos": [],
                "bruto": {},
            }
        ],
    )

    r = cliente_escrita.put("/api/triagem/sanepar~OE-345/26", json={"estado": "avaliando"})
    codificado = cliente_escrita.put(
        "/api/triagem/sanepar~OE-345%2F26", json={"estado": "participar"}
    )

    assert (r.status_code, codificado.status_code) == (200, 200)
    gravada = _lista_triagem(sessao, "sanepar~OE-345/26")
    assert gravada is not None and gravada.estado == "participar"


@pytest.mark.usefixtures("_alvo")
def test_delete_volta_a_sem_triagem(cliente_escrita: TestClient, sessao: Session) -> None:
    cliente_escrita.put(f"/api/triagem/{ID_PUB}", json={"estado": "avaliando"})

    r = cliente_escrita.delete(f"/api/triagem/{ID_PUB}")

    assert r.status_code == 204
    assert r.content == b""
    assert _lista_triagem(sessao, ID_PUB) is None
    assert cliente_escrita.get(f"/api/editais/{ID_PUB}").json()["triagem"] is None


@pytest.mark.parametrize("metodo", ["put", "delete"])
@pytest.mark.parametrize("id_publico", ["pncp~nao/existe", "sem-fonte", "sabesp~1", "pncp~"])
def test_triagem_de_edital_inexistente_404(
    cliente_escrita: TestClient, metodo: str, id_publico: str
) -> None:
    if metodo == "put":
        r = cliente_escrita.put(f"/api/triagem/{id_publico}", json={"estado": "avaliando"})
    else:
        r = cliente_escrita.delete(f"/api/triagem/{id_publico}")

    assert r.status_code == 404
    assert r.json() == {"detail": "edital não encontrado"}


@pytest.mark.usefixtures("_alvo")
@pytest.mark.parametrize(
    "corpo",
    [
        {"estado": "talvez"},
        {"estado": "nao_vamos", "motivo": "x" * 201},
        {"estado": "participar", "motivo": "caro"},
        {},
    ],
)
def test_triagem_invalida_422(
    cliente_escrita: TestClient, sessao: Session, corpo: dict[str, Any]
) -> None:
    assert cliente_escrita.put(f"/api/triagem/{ID_PUB}", json=corpo).status_code == 422
    assert _lista_triagem(sessao, ID_PUB) is None


@pytest.mark.usefixtures("_alvo")
def test_escrita_sem_identidade_401_e_leitura_continua(
    cliente: TestClient, sessao: Session
) -> None:
    r = cliente.put(f"/api/triagem/{ID_PUB}", json={"estado": "avaliando"})

    assert r.status_code == 401
    assert r.json() == {"detail": "identidade ausente"}
    assert cliente.delete(f"/api/triagem/{ID_PUB}").status_code == 401
    assert cliente.get("/api/painel").status_code == 200
    assert _lista_triagem(sessao, ID_PUB) is None


@pytest.mark.usefixtures("_alvo")
def test_exigir_identidade_ignora_a_identidade_fixa(
    sessao: Session, config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RADAR_EXIGIR_IDENTIDADE", "true")
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(
        criar_app(fabrica, config_filtro, relogio=lambda: AGORA, identidade_fixa=IDENTIDADE_LOCAL)
    )

    assert cliente.put(f"/api/triagem/{ID_PUB}", json={"estado": "avaliando"}).status_code == 401
    assert cliente.delete(f"/api/triagem/{ID_PUB}").status_code == 401
    assert cliente.get("/api/editais").status_code == 200


def _ids(cliente: TestClient, **params: Any) -> list[str]:
    corpo = cliente.get("/api/editais", params=params).json()
    return [e["id_publico"] for e in corpo["editais"]]


def test_lista_esconde_nao_vamos_e_filtra_por_triagem(
    cliente_escrita: TestClient, sessao: Session
) -> None:
    registrar(
        sessao,
        [
            _registro("n/2026", "Conserto de vazamento", encerramento="2026-12-01T10:00:00"),
            _registro("a/2026", "Conserto de vazamento", encerramento="2026-12-02T10:00:00"),
            _registro("s/2026", "Conserto de vazamento", encerramento="2026-12-03T10:00:00"),
        ],
    )
    cliente_escrita.put("/api/triagem/pncp~n/2026", json={"estado": "nao_vamos"})
    cliente_escrita.put("/api/triagem/pncp~a/2026", json={"estado": "avaliando"})

    assert _ids(cliente_escrita) == ["pncp~a/2026", "pncp~s/2026"]
    assert _ids(cliente_escrita, nao_vamos="true") == [
        "pncp~n/2026",
        "pncp~a/2026",
        "pncp~s/2026",
    ]
    assert _ids(cliente_escrita, triagem="sem") == ["pncp~s/2026"]
    assert _ids(cliente_escrita, triagem=["nao_vamos", "avaliando"]) == [
        "pncp~n/2026",
        "pncp~a/2026",
    ]
    primeiro = cliente_escrita.get("/api/editais").json()["editais"][0]
    assert primeiro["triagem"] == {
        "estado": "avaliando",
        "motivo": None,
        "alterado_por": "ana",
        "alterado_em": AGORA.isoformat(),
    }
    assert cliente_escrita.get("/api/editais", params={"triagem": "talvez"}).status_code == 422


def _base_triada(cliente: TestClient, sessao: Session) -> None:
    """1 participar em 3 dias, 1 avaliando em 15, 2 sem triagem em 10 (s1 novo), 1 não vamos."""
    registrar(
        sessao,
        [
            _registro("p/2026", "Conserto de vazamento", encerramento="2026-11-29T10:00:00"),
            _registro("av/2026", "Conserto de vazamento", encerramento="2026-12-11T10:00:00"),
            _registro("s1/2026", "Conserto de vazamento", encerramento="2026-12-06T10:00:00"),
            _registro("s2/2026", "Conserto de vazamento", encerramento="2026-12-06T11:00:00"),
            _registro("n/2026", "Conserto de vazamento", encerramento="2026-12-08T10:00:00"),
        ],
    )
    antigo = datetime(2026, 11, 1, tzinfo=UTC)
    for i in ("p/2026", "av/2026", "s2/2026", "n/2026"):
        _fixar_primeiro_visto(sessao, i, antigo)
    _fixar_primeiro_visto(sessao, "s1/2026", AGORA - timedelta(hours=2))
    for numero, estado in (("p", "participar"), ("av", "avaliando"), ("n", "nao_vamos")):
        r = cliente.put(f"/api/triagem/pncp~{numero}/2026", json={"estado": estado})
        assert r.status_code == 200


def test_painel_reta_final_e_contadores_batem_com_a_lista(
    cliente_escrita: TestClient, sessao: Session
) -> None:
    _base_triada(cliente_escrita, sessao)

    painel = cliente_escrita.get("/api/painel").json()

    contadores = painel["contadores"]
    assert contadores == {"reta_final": 1, "decidir": 2, "novos": 1, "abertos": 4}
    secoes = {s["chave"]: [e["id_publico"] for e in s["editais"]] for s in painel["secoes"]}
    assert secoes == {
        "reta_final": ["pncp~p/2026"],
        "decidir": ["pncp~s1/2026", "pncp~s2/2026"],
        "acompanhando": ["pncp~av/2026"],
        "mais_adiante": [],
        "nao_vamos": ["pncp~n/2026"],
    }
    reta = _ids(cliente_escrita, encerra_em_dias=7, triagem=["participar", "avaliando"])
    assert len(reta) == contadores["reta_final"]
    assert len(_ids(cliente_escrita, encerra_em_dias=20, triagem="sem")) == contadores["decidir"]
    assert len(_ids(cliente_escrita, novos="true", triagem="sem")) == contadores["novos"]
    assert len(_ids(cliente_escrita)) == contadores["abertos"]


def test_painel_nao_vamos_recentes_com_quem(cliente_escrita: TestClient, sessao: Session) -> None:
    _base_triada(cliente_escrita, sessao)

    secoes = {s["chave"]: s for s in cliente_escrita.get("/api/painel").json()["secoes"]}

    triagem = secoes["nao_vamos"]["editais"][0]["triagem"]
    assert secoes["nao_vamos"]["total"] == 1
    assert (triagem["estado"], triagem["alterado_por"]) == ("nao_vamos", "ana")


TODOS_CRITERIOS = ["prazo", "aderencia", "valor", "local"]


def test_preferencias_padrao_e_disponiveis(cliente_escrita: TestClient, sessao: Session) -> None:
    assert cliente_escrita.get("/api/preferencias").json() == {
        "prioridade": TODOS_CRITERIOS,
        "disponiveis": ["prazo", "valor"],
    }
    _perfil_real(sessao)
    assert cliente_escrita.get("/api/preferencias").json()["disponiveis"] == TODOS_CRITERIOS


def test_put_preferencias_grava_por_usuario(
    cliente_escrita: TestClient, outro_cliente: TestClient
) -> None:
    r = cliente_escrita.put(
        "/api/preferencias", json={"prioridade": ["local", "prazo", "aderencia", "valor"]}
    )

    assert r.status_code == 200 and r.json()["prioridade"][0] == "local"
    assert r.json()["disponiveis"] == ["prazo", "valor"]
    assert cliente_escrita.get("/api/preferencias").json()["prioridade"][0] == "local"
    assert outro_cliente.get("/api/preferencias").json()["prioridade"][0] == "prazo"


@pytest.mark.parametrize(
    "prioridade",
    [[], ["prazo"], ["prazo", "prazo", "valor", "local"], ["peso", "aderencia", "valor", "local"]],
)
def test_put_preferencias_invalida_422(cliente_escrita: TestClient, prioridade: list[str]) -> None:
    r = cliente_escrita.put("/api/preferencias", json={"prioridade": prioridade})

    assert r.status_code == 422
    assert cliente_escrita.get("/api/preferencias").json()["prioridade"] == TODOS_CRITERIOS


@pytest.mark.parametrize("metodo", ["get", "put"])
def test_preferencias_sem_identidade_401(cliente: TestClient, metodo: str) -> None:
    r = cliente.request(metodo.upper(), "/api/preferencias", json={"prioridade": TODOS_CRITERIOS})

    assert (r.status_code, r.json()) == (401, {"detail": "identidade ausente"})


def test_lista_com_ordem_local_primeiro(cliente_escrita: TestClient, sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("sp/2026", "Conserto de vazamento", uf="SP"),
            _registro(
                "pr/2026", "Conserto de vazamento", uf="PR", encerramento="2026-11-28T10:00:00"
            ),
        ],
    )
    _perfil_real(sessao, uf_sede="SP")

    r = cliente_escrita.get("/api/editais", params={"ordem": ["local", "prazo"], "limite": 1})
    padrao = cliente_escrita.get("/api/editais", params={"limite": 1})

    assert r.status_code == 200
    assert [e["uf"] for e in r.json()["editais"]] == ["SP"]
    assert [e["uf"] for e in padrao.json()["editais"]] == ["PR"]


@pytest.mark.parametrize("rota", ["/api/editais", "/api/painel"])
@pytest.mark.parametrize(
    ("ordem", "detalhe"),
    [
        (["prazo", "prazo"], "critério repetido: prazo"),
        (["aderencia"], "critério indisponível: aderencia"),  # sem perfil real
    ],
)
def test_ordem_invalida_422(
    cliente_escrita: TestClient, rota: str, ordem: list[str], detalhe: str
) -> None:
    r = cliente_escrita.get(rota, params={"ordem": ordem})

    assert (r.status_code, r.json()["detail"]) == (422, detalhe)


@pytest.mark.parametrize("rota", ["/api/editais", "/api/painel"])
def test_ordem_fora_do_enum_422(cliente_escrita: TestClient, rota: str) -> None:
    r = cliente_escrita.get(rota, params={"ordem": "peso"})

    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["query", "ordem", 0]


def test_painel_ordena_dentro_de_cada_secao(cliente_escrita: TestClient, sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro(
                "pr/2026", "Conserto de vazamento", uf="PR", encerramento="2026-11-29T10:00:00"
            ),
            _registro(
                "sp/2026", "Conserto de vazamento", uf="SP", encerramento="2026-12-08T10:00:00"
            ),
        ],
    )
    _perfil_real(sessao, uf_sede="SP")

    def decidir(**params: Any) -> tuple[list[str], dict[str, int]]:
        corpo = cliente_escrita.get("/api/painel", params=params).json()
        secoes = {s["chave"]: s for s in corpo["secoes"]}
        return [e["id_publico"] for e in secoes["decidir"]["editais"]], corpo["contadores"]

    por_local, contadores_local = decidir(ordem="local")
    por_prazo, contadores_prazo = decidir()

    assert por_local == ["pncp~sp/2026", "pncp~pr/2026"]
    assert por_prazo == ["pncp~pr/2026", "pncp~sp/2026"]
    assert contadores_local == contadores_prazo


def test_analise_leitura_vem_da_propria_analise(cliente: TestClient, sessao: Session) -> None:
    from radar.analise import DocumentoEdital

    _gravar_analise(sessao, "78200482000110-1-000298/2026", leitura=(1, 2))
    # Documento que virou `falha` depois da análise não muda o que ela leu.
    sessao.add(
        DocumentoEdital(
            fonte="pncp",
            id_na_fonte="78200482000110-1-000298/2026",
            sequencial=2,
            titulo="projeto.pdf",
            tipo_nome="Projeto",
            url="https://pncp.gov.br/pncp-api/v1/orgaos/1/compras/2026/298/arquivos/2",
            status="falha",
            baixado_em=datetime(2026, 11, 28, 12, tzinfo=UTC),
        )
    )
    _gravar_analise(sessao, "outra/2026", leitura=None)  # anterior à 0022

    corpo = cliente.get("/api/analises/pncp~78200482000110-1-000298/2026").json()
    antiga = cliente.get("/api/analises/pncp~outra/2026").json()

    assert (corpo["documentos_lidos"], corpo["documentos_disponiveis"]) == (1, 2)
    assert (antiga["documentos_lidos"], antiga["documentos_disponiveis"]) == (None, None)


def test_saude_ia_conta_a_analise_mais_nova(
    cliente: TestClient, cliente_escrita: TestClient, sessao: Session
) -> None:
    _gravar_analise(sessao, "78200482000110-1-000298/2026")

    assert cliente.get("/api/saude-ia").status_code == 401  # sem identidade
    resposta = cliente_escrita.get("/api/saude-ia")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert [j["dias"] for j in corpo["janelas"]] == [7, 30]
    [todas, pncp] = corpo["janelas"][0]["fontes"]
    assert (todas["fonte"], pncp["fonte"]) == ("todas", "pncp")
    assert todas["editais"] == 1 and todas["vereditos"]["apto"] == 1
    assert todas["documentos_lidos"] == 1 and todas["cobertura_leitura"] == 1.0
    assert todas["custo_registrado_usd"] == "0.000000"
    assert corpo["janelas"][0]["gasto"] == {"custo_usd": "0", "chamadas": 0, "invalidas": 0}
    # A versão gravada no teste não é a do prompt atual.
    assert corpo["editais_versao_antiga"] == 1


def test_saude_ia_com_arbitragem_quebrada_mantem_a_verificacao_na_versao(
    sessao: Session, config_filtro: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from radar.analise import (
        AnaliseEdital,
        carregar_config_ia,
        carregar_config_verificacao,
        versao_prompt_atual,
    )

    ia = (RAIZ / "config" / "ia.toml").read_text(encoding="utf-8")
    ia = ia.replace("[verificacao]\nativa = false", "[verificacao]\nativa = true")
    ia = ia.replace("[arbitragem_conflitos]\nativa = true", '[arbitragem_conflitos]\nativa = "sim"')
    arquivo = tmp_path / "ia.toml"
    arquivo.write_text(ia, encoding="utf-8")
    monkeypatch.setenv("RADAR_CONFIG_IA", str(arquivo))
    verificacao = carregar_config_verificacao(arquivo, carregar_config_ia(arquivo))
    assert verificacao.ativa
    _gravar_analise(sessao, "78200482000110-1-000298/2026")
    sessao.execute(
        text("UPDATE analise_edital SET versao_prompt = :v"),
        {"v": versao_prompt_atual(verificacao)},
    )
    assert sessao.query(AnaliseEdital).count() == 1
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(
        criar_app(fabrica, config_filtro, relogio=lambda: AGORA, identidade_fixa=IDENTIDADE_LOCAL)
    )

    corpo = cliente.get("/api/saude-ia").json()
    assert corpo["editais_versao_antiga"] == 0


def test_saude_ia_sem_config_ia_da_503(
    sessao: Session, config_filtro: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RADAR_CONFIG_IA", str(tmp_path / "nao-existe.toml"))
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(
        criar_app(fabrica, config_filtro, relogio=lambda: AGORA, identidade_fixa=IDENTIDADE_LOCAL)
    )

    assert cliente.get("/api/saude-ia").status_code == 503
