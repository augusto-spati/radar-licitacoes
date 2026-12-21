"""O perfil nas tarefas: o do banco tem precedência, a carga inicial vem da origem configurada e
o `radar analisar` recompara quando o perfil mudou."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker
from test_cli_analisar import (
    AGORA,
    RAIZ,
    Rede,
    _analisar,
    _popular,
    config_filtro,  # noqa: F401 (fixture)
    rede,  # noqa: F401 (fixture)
    runner,
)

from radar import cli
from radar.analise import (
    AUTOR_IMPORTACAO,
    AnaliseEdital,
    DadosPerfil,
    PerfilEmpresa,
    PerfilEmpresaHistorico,
    carregar_config_ia,
    carregar_perfil,
    dados_do_perfil,
    gravar_perfil,
    ler_perfil_gravado,
    ler_perfil_resumo,
)

MODELO = carregar_config_ia(RAIZ / "config" / "ia.toml").modelo_padrao
EXEMPLO = carregar_perfil(RAIZ / "config" / "perfil.toml")
SEMEADA = "semeada/2026"

type Fabrica = sessionmaker[Session]


def _arquivo_real(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capital: int = 1000000) -> Path:
    """Um perfil que não é de exemplo, na origem configurada (`RADAR_CONFIG_PERFIL`)."""
    caminho = tmp_path / "perfil.toml"
    texto = (RAIZ / "config" / "perfil.toml").read_text(encoding="utf-8")
    texto = texto.replace("exemplo = true", 'exemplo = false\nuf_sede = "SP"')
    texto = texto.replace("capital_social = 1000000", f"capital_social = {capital}")
    caminho.write_text(texto, encoding="utf-8")
    monkeypatch.setenv("RADAR_CONFIG_PERFIL", str(caminho))
    return caminho


def _dados(**mudancas: Any) -> DadosPerfil:
    return dados_do_perfil(EXEMPLO.model_copy(update=mudancas))


def _gravar_no_banco(fabrica: Fabrica, dados: DadosPerfil, quando: datetime = AGORA) -> None:
    with fabrica() as sessao:
        gravar_perfil(sessao, dados, "ana@exemplo.com", "sub-ana", quando)
        sessao.commit()


def _semear_analise(fabrica: Fabrica) -> None:
    """Análise de um edital que não está na fila, com capital mínimo de R$ 250 mil: `apto`
    com o capital de 1 milhão do perfil de exemplo."""
    with fabrica() as sessao:
        sessao.add(
            AnaliseEdital(
                fonte="pncp",
                id_na_fonte=SEMEADA,
                modelo=MODELO,
                versao_prompt="abc123def456",
                hash_documentos="h",
                veredito="apto",
                incompleta=False,
                exigencias={
                    "capital_social_minimo": {
                        "numero": "250000",
                        "trecho": "capital social mínimo de R$ 250.000,00",
                        "pagina": 1,
                    }
                },
                comparacao={"veredito": "apto", "itens": []},
                trechos=1,
                trechos_invalidos=0,
                achados_descartados=0,
                truncado=False,
                tokens_entrada=1,
                tokens_saida=1,
                custo_usd=0,
                criada_em=datetime(2026, 11, 20, 12, tzinfo=UTC),
            )
        )
        sessao.commit()


def _semeada(fabrica: Fabrica) -> AnaliseEdital:
    with fabrica() as sessao:
        return sessao.scalars(
            select(AnaliseEdital).where(AnaliseEdital.id_na_fonte == SEMEADA)
        ).one()


def _capital(analise: AnaliseEdital) -> dict[str, Any]:
    [item] = [i for i in analise.comparacao["itens"] if i["campo"] == "capital_social_minimo"]
    return dict(item)


def _linha(fabrica: Fabrica) -> PerfilEmpresa | None:
    with fabrica() as sessao:
        return sessao.scalars(select(PerfilEmpresa)).one_or_none()


def _historico(fabrica: Fabrica) -> int:
    with fabrica() as sessao:
        return sessao.scalar(select(func.count()).select_from(PerfilEmpresaHistorico)) or 0


# ---------- carga inicial ----------


def test_analisar_com_a_tabela_vazia_importa_o_perfil_do_arquivo_uma_vez(
    rede: tuple[Fabrica, Rede],  # noqa: F811
    config_filtro: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    caminho = _arquivo_real(tmp_path, monkeypatch)

    primeira = _analisar(config_filtro)

    assert primeira.exit_code == 0, primeira.output
    linha = _linha(fabrica)
    assert linha is not None
    assert (linha.alterado_por, linha.alterado_por_sub) == (AUTOR_IMPORTACAO, "importacao")
    assert linha.alterado_por == "importado do arquivo"
    assert linha.alterado_em == AGORA
    assert linha.dados["exemplo"] is False
    assert (linha.dados["capital_social"], linha.dados["uf_sede"]) == ("1000000", "SP")
    assert len(linha.dados["atestados"]) == 4
    # A importação também recompara (sem IA) e fecha a pendência na mesma rodada.
    assert linha.recomparado_em == AGORA

    # Rodada seguinte, com o arquivo já diferente: o banco manda e nada é importado de novo.
    caminho.write_text(
        caminho.read_text(encoding="utf-8").replace(
            "capital_social = 1000000", "capital_social = 7"
        ),
        encoding="utf-8",
    )
    segunda = _analisar(config_filtro)

    assert segunda.exit_code == 0, segunda.output
    depois = _linha(fabrica)
    assert depois is not None
    assert depois.dados == linha.dados
    assert (depois.alterado_por, depois.alterado_em) == (AUTOR_IMPORTACAO, AGORA)
    assert _historico(fabrica) == 0


def test_analisar_nao_importa_o_perfil_de_exemplo(
    rede: tuple[Fabrica, Rede],  # noqa: F811
    config_filtro: Path,  # noqa: F811
) -> None:
    fabrica, _ = rede
    _popular(fabrica)

    resultado = _analisar(config_filtro)  # config/perfil.toml do repositório: exemplo = true

    assert resultado.exit_code == 0, resultado.output
    assert _linha(fabrica) is None
    with fabrica() as sessao:
        resumo = ler_perfil_resumo(sessao)
    assert resumo is not None and resumo.exemplo is True


def test_importacao_nunca_passa_por_cima_do_perfil_que_ja_esta_no_banco(
    rede: tuple[Fabrica, Rede],  # noqa: F811
    config_filtro: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    _gravar_no_banco(fabrica, _dados(capital_social=Decimal("123"), uf_sede="PR"))
    _arquivo_real(tmp_path, monkeypatch, capital=999)

    resultado = _analisar(config_filtro)

    assert resultado.exit_code == 0, resultado.output
    linha = _linha(fabrica)
    assert linha is not None
    assert (linha.alterado_por, linha.dados["capital_social"]) == ("ana@exemplo.com", "123")
    assert _historico(fabrica) == 0
    with fabrica() as sessao:
        resumo = ler_perfil_resumo(sessao)
    assert resumo is not None and (resumo.exemplo, resumo.uf_sede) == (False, "PR")


def test_com_perfil_no_banco_a_origem_configurada_nem_e_lida(
    rede: tuple[Fabrica, Rede],  # noqa: F811
    config_filtro: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    _gravar_no_banco(fabrica, _dados(uf_sede="PR"))
    monkeypatch.setenv("RADAR_CONFIG_PERFIL", str(tmp_path / "sumiu.toml"))

    resultado = _analisar(config_filtro)

    assert resultado.exit_code == 0, resultado.output


# ---------- recomparação ----------


def test_depois_de_gravar_o_perfil_o_analisar_recompara_e_fecha_a_pendencia(
    rede: tuple[Fabrica, Rede],  # noqa: F811
    config_filtro: Path,  # noqa: F811
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    _semear_analise(fabrica)
    _gravar_no_banco(fabrica, _dados(capital_social=Decimal("100000"), uf_sede="PR"))
    with fabrica() as sessao:
        gravado = ler_perfil_gravado(sessao)
    assert gravado is not None and gravado.recalculo_pendente is True

    resultado = _analisar(config_filtro)

    assert resultado.exit_code == 0, resultado.output
    with fabrica() as sessao:
        gravado = ler_perfil_gravado(sessao)
        resumo = ler_perfil_resumo(sessao)
    assert gravado is not None and gravado.recalculo_pendente is False
    assert resumo is not None and (resumo.exemplo, resumo.uf_sede) == (False, "PR")
    # A análise antiga foi refeita com o capital de R$ 100 mil do perfil do banco.
    analise = _semeada(fabrica)
    assert analise.veredito != "apto"
    assert _capital(analise)["situacao"] != "atende"
    # As análises novas da rodada também saem com o perfil do banco, não com o do arquivo.
    linha = _linha(fabrica)
    assert linha is not None and linha.recomparado_em == AGORA


def test_sem_mudanca_no_perfil_o_analisar_nao_recompara(
    rede: tuple[Fabrica, Rede],  # noqa: F811
    config_filtro: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    _gravar_no_banco(fabrica, _dados(capital_social=Decimal("100000")))
    assert _analisar(config_filtro).exit_code == 0
    # Semeada depois da recomparação: só uma nova recomparação mexeria nela.
    _semear_analise(fabrica)
    monkeypatch.setattr(cli, "_agora", lambda: AGORA + timedelta(days=1))

    resultado = _analisar(config_filtro)

    assert resultado.exit_code == 0, resultado.output
    assert _semeada(fabrica).comparacao == {"veredito": "apto", "itens": []}
    linha = _linha(fabrica)
    assert linha is not None and linha.recomparado_em == AGORA


def test_outra_rodada_com_a_trava_nao_importa_nem_recompara(
    rede: tuple[Fabrica, Rede],  # noqa: F811
    config_filtro: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from uuid import uuid4

    from radar.coleta.trava import obter_trava

    fabrica, _ = rede
    _popular(fabrica)
    _arquivo_real(tmp_path, monkeypatch)
    with fabrica() as sessao:
        assert obter_trava(sessao, cli.TRAVA_ANALISE, uuid4(), cli.DURACAO_TRAVA_ANALISE)
        sessao.commit()

    resultado = _analisar(config_filtro)

    assert resultado.exit_code == 0, resultado.output
    assert "outra rodada" in resultado.output
    assert _linha(fabrica) is None


# ---------- radar recomparar e radar evals relatorio ----------


def test_recomparar_usa_o_perfil_do_banco_e_fecha_a_pendencia(
    rede: tuple[Fabrica, Rede],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fabrica, _ = rede
    _semear_analise(fabrica)
    _gravar_no_banco(fabrica, _dados(capital_social=Decimal("100000"), uf_sede="PR"))
    _arquivo_real(tmp_path, monkeypatch, capital=5000000)

    resultado = runner.invoke(cli.app, ["recomparar"])

    assert resultado.exit_code == 0, resultado.output
    assert "1 análises, 1 mudaram de veredito" in resultado.output
    assert _capital(_semeada(fabrica))["situacao"] != "atende"
    with fabrica() as sessao:
        gravado = ler_perfil_gravado(sessao)
        resumo = ler_perfil_resumo(sessao)
    assert gravado is not None and gravado.recalculo_pendente is False
    assert resumo is not None and resumo.uf_sede == "PR"


def test_recomparar_sem_perfil_no_banco_usa_a_origem_e_nao_importa(
    rede: tuple[Fabrica, Rede],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fabrica, _ = rede
    _semear_analise(fabrica)
    _arquivo_real(tmp_path, monkeypatch, capital=100000)

    resultado = runner.invoke(cli.app, ["recomparar"])

    assert resultado.exit_code == 0, resultado.output
    assert _capital(_semeada(fabrica))["situacao"] != "atende"
    # A carga inicial é só do `radar analisar`.
    assert _linha(fabrica) is None


def test_evals_relatorio_usa_o_perfil_do_banco(
    rede: tuple[Fabrica, Rede],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import date

    from radar.analise import Exigencias, Gabarito, TextoEval

    fabrica, _ = rede
    edital = "pncp~1-1-000001/2026"
    raiz = tmp_path / "evals"
    gabarito = Gabarito(
        edital=edital,
        documentos=[],
        conjunto="ajuste",
        conferido=True,
        conferido_por="teste",
        conferido_em=date(2026, 11, 29),
        observacoes="",
        exigencias=Exigencias(),
    )
    texto = TextoEval(edital=edital, documentos=[], paginas=["Sem exigência nenhuma."])
    for pasta, corpo in (
        ("gabarito", gabarito.model_dump_json()),
        ("textos", texto.model_dump_json()),
    ):
        (raiz / pasta).mkdir(parents=True)
        (raiz / pasta / "pncp_1-1-000001_2026.json").write_text(corpo, "utf-8")
    _gravar_no_banco(fabrica, _dados(uf_sede="PR"))
    # Se a origem configurada fosse lida, o comando cairia: o arquivo não existe.
    monkeypatch.setenv("RADAR_CONFIG_PERFIL", str(tmp_path / "sumiu.toml"))

    resultado = runner.invoke(cli.app, ["evals", "relatorio", "--raiz", str(raiz)])

    assert resultado.exit_code == 0, resultado.output
