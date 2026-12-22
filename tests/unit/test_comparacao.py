# ruff: noqa: E501  (tabela de casos: uma linha por regra)
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from radar.analise import PerfilInvalido
from radar.analise.comparacao import Comparacao, comparar
from radar.analise.exigencias import Atestado, CategoriaEvidencia, Exigencias, ValorEvidencia
from radar.analise.perfil import AtestadoPerfil, Perfil, carregar_perfil

RAIZ = Path(__file__).resolve().parents[2]


def _perfil(**mudancas: Any) -> Perfil:
    base: dict[str, Any] = {
        "porte": "demais",
        "capital_social": Decimal("1000000"),
        "patrimonio_liquido": Decimal("1500000"),
        "garantia_maxima_percentual": Decimal("5"),
        "faz_visita_tecnica": True,
        "depende_de_consorcio": False,
        "documentos": ["certidao_fgts", "certidao_federal"],
        "atestados": [
            AtestadoPerfil(
                descricao="Pesquisa de vazamentos",
                termos=["vazamento", "vazamentos"],
                quantidade=Decimal("1500"),
                unidade="km",
            ),
            AtestadoPerfil(
                descricao="Rede de água",
                termos=["rede de agua"],
                quantidade=Decimal("30000"),
                unidade="m",
            ),
        ],
    }
    base.update(mudancas)
    return Perfil(**base)


def _valor(numero: str | None, conflito: bool = False) -> ValorEvidencia:
    return ValorEvidencia(
        numero=None if numero is None else Decimal(numero),
        trecho="trecho",
        pagina=3,
        conflito=conflito,
    )


def _cat(valor: str, conflito: bool = False) -> CategoriaEvidencia:
    return CategoriaEvidencia(valor=valor, trecho="trecho", pagina=4, conflito=conflito)


def _situacao(comparacao: Comparacao, campo: str) -> str:
    [item] = [i for i in comparacao.itens if i.campo == campo]
    return item.situacao


E = Exigencias
P = _perfil


@pytest.mark.parametrize(
    ("exigencias", "perfil", "campo", "esperado"),
    [
        (E(capital_social_minimo=_valor("900000")), P(), "capital_social_minimo", "atende"),
        (E(capital_social_minimo=_valor("1000000")), P(), "capital_social_minimo", "atende"),
        (E(capital_social_minimo=_valor("1200000")), P(), "capital_social_minimo", "nao_atende"),
        (E(capital_social_minimo=_valor(None)), P(), "capital_social_minimo", "verificar"),
        (E(capital_social_minimo=_valor("10")), P(capital_social=None), "capital_social_minimo", "verificar"),
        (E(patrimonio_liquido_minimo=_valor("2000000")), P(), "patrimonio_liquido_minimo", "nao_atende"),
        (E(patrimonio_liquido_minimo=_valor("1500000")), P(), "patrimonio_liquido_minimo", "atende"),
        (E(garantia_proposta_percentual=_valor("1")), P(), "garantia_proposta_percentual", "atende"),
        (E(garantia_contratual_percentual=_valor("5")), P(), "garantia_contratual_percentual", "atende"),
        (E(garantia_contratual_percentual=_valor("10")), P(), "garantia_contratual_percentual", "verificar"),
        (E(garantia_contratual_percentual=_valor(None)), P(), "garantia_contratual_percentual", "informativo"),
        (E(visita_tecnica=_cat("obrigatoria")), P(), "visita_tecnica", "atende"),
        (E(visita_tecnica=_cat("obrigatoria")), P(faz_visita_tecnica=False), "visita_tecnica", "nao_atende"),
        (E(visita_tecnica=_cat("facultativa")), P(faz_visita_tecnica=False), "visita_tecnica", "atende"),
        (E(consorcio=_cat("vedado")), P(depende_de_consorcio=True), "consorcio", "nao_atende"),
        (E(consorcio=_cat("vedado")), P(), "consorcio", "atende"),
        (E(consorcio=_cat("permitido")), P(depende_de_consorcio=True), "consorcio", "atende"),
        (E(me_epp=_cat("exclusiva")), P(), "me_epp", "nao_atende"),
        (E(me_epp=_cat("exclusiva")), P(porte="epp"), "me_epp", "atende"),
        (E(me_epp=_cat("cota")), P(), "me_epp", "atende"),
        (E(me_epp=_cat("ampla")), P(), "me_epp", "atende"),
        (E(prazo_execucao_dias=_valor("360")), P(), "prazo_execucao_dias", "informativo"),
        (E(documentos=[_cat("certidao_fgts")]), P(), "documentos", "atende"),
        (E(documentos=[_cat("certidao_fgts"), _cat("registro_conselho")]), P(), "documentos", "verificar"),
    ],
)  # fmt: skip
def test_regras(exigencias: Exigencias, perfil: Perfil, campo: str, esperado: str) -> None:
    assert _situacao(comparar(exigencias, perfil, incompleta=False), campo) == esperado


def test_cota_explica_cota_ampla() -> None:
    comparacao = comparar(Exigencias(me_epp=_cat("cota")), _perfil(), incompleta=False)
    assert "cota ampla" in comparacao.itens[0].motivo


def test_documentos_faltantes_listados() -> None:
    comparacao = comparar(
        Exigencias(documentos=[_cat("registro_conselho")]), _perfil(), incompleta=False
    )
    assert "registro_conselho" in comparacao.itens[0].motivo


def test_campo_ausente_nao_vira_item() -> None:
    comparacao = comparar(Exigencias(), _perfil(), incompleta=False)
    assert comparacao.itens == []
    assert comparacao.veredito == "apto"


def test_conflito_vira_verificar() -> None:
    comparacao = comparar(
        Exigencias(capital_social_minimo=_valor("100", conflito=True)), _perfil(), incompleta=False
    )
    assert _situacao(comparacao, "capital_social_minimo") == "verificar"
    assert "conflito" in comparacao.itens[0].motivo


def test_conflito_de_categoria_vira_verificar() -> None:
    comparacao = comparar(
        Exigencias(visita_tecnica=_cat("obrigatoria", conflito=True)), _perfil(), incompleta=False
    )
    assert _situacao(comparacao, "visita_tecnica") == "verificar"


def _atestado(descricao: str, quantidade: str | None, unidade: str | None) -> Atestado:
    return Atestado(
        descricao=descricao,
        quantidade=None if quantidade is None else Decimal(quantidade),
        unidade=unidade,
        trecho="trecho",
        pagina=8,
    )


def test_atestado_casa_por_termo_sem_acento() -> None:
    comparacao = comparar(
        Exigencias(atestados=[_atestado("pesquisa de VAZAMENTOS não visíveis", "1000", "km")]),
        _perfil(),
        incompleta=False,
    )
    assert _situacao(comparacao, "atestados") == "atende"


def test_atestado_quantidade_maior_verificar() -> None:
    comparacao = comparar(
        Exigencias(atestados=[_atestado("pesquisa de vazamentos", "2000", "km")]),
        _perfil(),
        incompleta=False,
    )
    assert _situacao(comparacao, "atestados") == "verificar"


def test_atestado_nunca_nao_atende() -> None:
    comparacao = comparar(
        Exigencias(atestados=[_atestado("pesquisa de vazamentos", "10", "un")]),
        _perfil(),
        incompleta=False,
    )
    assert _situacao(comparacao, "atestados") == "verificar"


def test_atestado_perfil_em_metros_casa_com_km() -> None:
    # Perfil com 30.000 m de rede; exigido 20 km.
    comparacao = comparar(
        Exigencias(atestados=[_atestado("Execução de rede de água", "20", "km")]),
        _perfil(),
        incompleta=False,
    )
    assert _situacao(comparacao, "atestados") == "atende"


def test_atestado_sem_quantidade_casa_por_termo() -> None:
    comparacao = comparar(
        Exigencias(atestados=[_atestado("pesquisa de vazamentos", None, None)]),
        _perfil(),
        incompleta=False,
    )
    assert _situacao(comparacao, "atestados") == "atende"


def test_veredito_inapto_vence_verificar() -> None:
    comparacao = comparar(
        Exigencias(
            capital_social_minimo=_valor("5000000"),
            garantia_contratual_percentual=_valor("10"),
        ),
        _perfil(),
        incompleta=True,
    )
    assert comparacao.veredito == "inapto"


def test_incompleta_sem_nao_atende_vira_verificar() -> None:
    comparacao = comparar(Exigencias(capital_social_minimo=_valor("10")), _perfil(), True)
    assert comparacao.veredito == "verificar"


def test_verificar_sem_nao_atende_vira_verificar() -> None:
    comparacao = comparar(
        Exigencias(garantia_contratual_percentual=_valor("10")), _perfil(), incompleta=False
    )
    assert comparacao.veredito == "verificar"


def test_tudo_atende_vira_apto() -> None:
    comparacao = comparar(
        Exigencias(
            capital_social_minimo=_valor("10"),
            visita_tecnica=_cat("obrigatoria"),
            prazo_execucao_dias=_valor("90"),
        ),
        _perfil(),
        incompleta=False,
    )
    assert comparacao.veredito == "apto"


def test_item_leva_trecho_e_pagina() -> None:
    comparacao = comparar(Exigencias(capital_social_minimo=_valor("10")), _perfil(), False)
    assert (comparacao.itens[0].trecho, comparacao.itens[0].pagina) == ("trecho", 3)


def test_perfil_de_exemplo_carrega() -> None:
    caminho = RAIZ / "config" / "perfil.toml"
    assert caminho.read_text(encoding="utf-8").startswith("# PERFIL DE EXEMPLO")
    perfil = carregar_perfil(caminho)
    assert perfil.porte == "demais"
    assert perfil.capital_social == Decimal("1000000")
    assert len(perfil.documentos) == 8
    assert len(perfil.atestados) == 4
    assert perfil.exemplo is True and perfil.uf_sede is None and perfil.valor_maximo_obra is None


def test_documento_invalido_no_perfil(tmp_path: Path) -> None:
    arquivo = tmp_path / "perfil.toml"
    arquivo.write_text(
        '[empresa]\nporte = "me"\ncapital_social = 1\npatrimonio_liquido = 1\n'
        "garantia_maxima_percentual = 5\nfaz_visita_tecnica = true\n"
        'depende_de_consorcio = false\ndocumentos = ["alvara"]\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=r"documentos \(value_error\)"):
        carregar_perfil(arquivo)


def test_perfil_do_s3_e_ausente(monkeypatch: pytest.MonkeyPatch) -> None:
    from radar.analise import armazem, carregar_perfil_de

    conteudo = (Path(__file__).resolve().parents[2] / "config" / "perfil.toml").read_bytes()
    lidos: list[tuple[str, str]] = []

    def ler(self: armazem.ArmazemS3, chave: str) -> bytes | None:
        lidos.append((self.bucket, chave))
        return conteudo if chave == "perfil/perfil.toml" else None

    monkeypatch.setattr(armazem.ArmazemS3, "ler", ler)
    perfil = carregar_perfil_de("s3://radar-documentos/perfil/perfil.toml")
    assert perfil.porte == "demais"
    assert lidos == [("radar-documentos", "perfil/perfil.toml")]
    with pytest.raises(FileNotFoundError, match="perfil ausente"):
        carregar_perfil_de("s3://radar-documentos/perfil/outro.toml")


_EMPRESA_BASE = (
    'porte = "me"\ncapital_social = 1\npatrimonio_liquido = 1\ngarantia_maxima_percentual = 5\n'
    "faz_visita_tecnica = true\ndepende_de_consorcio = false\ndocumentos = []\n"
)


def _perfil_toml(tmp_path: Path, extra: str) -> Perfil:
    arquivo = tmp_path / "perfil.toml"
    arquivo.write_text("[empresa]\n" + _EMPRESA_BASE + extra, encoding="utf-8")
    return carregar_perfil(arquivo)


def test_perfil_campos_da_sede_e_capacidade(tmp_path: Path) -> None:
    perfil = _perfil_toml(
        tmp_path, 'exemplo = false\nuf_sede = "SP"\nvalor_maximo_obra = 2500000.5\n'
    )
    assert (perfil.exemplo, perfil.uf_sede, perfil.valor_maximo_obra) == (
        False,
        "SP",
        Decimal("2500000.5"),
    )


def test_uf_sede_invalida_e_erro(tmp_path: Path) -> None:
    with pytest.raises(PerfilInvalido, match="uf_sede"):
        _perfil_toml(tmp_path, 'uf_sede = "Paraná"\n')


def test_campo_desconhecido_no_perfil_avisa(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("WARNING"):
        _perfil_toml(tmp_path, "campo_novo = 123\n")
    avisos = [r for r in caplog.records if r.message == "perfil_campo_desconhecido"]
    assert len(avisos) == 1
    assert avisos[0].__dict__["campos"] == ["campo_novo"]
    assert "123" not in caplog.text


@pytest.mark.parametrize(
    ("porte", "esperado"),
    [("demais", "verificar"), ("me", "verificar"), ("epp", "verificar")],
)
def test_me_epp_cota_com_conflito(porte: str, esperado: str) -> None:
    # Edital misto: a junção deu `cota` com conflito (exclusiva + cota). Ninguém fica inapto.
    cota = _cat("cota", conflito=True)
    comparacao = comparar(Exigencias(me_epp=cota), _perfil(porte=porte), incompleta=False)
    [item] = comparacao.itens
    assert item.situacao == esperado
    assert comparacao.veredito == "verificar"
    assert "ficou cota" in item.motivo
    assert "mais restritivo" not in item.motivo


def test_conflito_de_valor_fica_o_mais_restritivo() -> None:
    visita = _cat("obrigatoria", conflito=True)
    comparacao = comparar(Exigencias(visita_tecnica=visita), _perfil(), incompleta=False)
    assert "ficou o mais restritivo" in comparacao.itens[0].motivo


# Documentos de rotina e garantia sem percentual não travam o veredito (01/12/2026): qualquer
# empresa regular tira certidão, contrato social e balanço; a garantia é decisão financeira.


def test_so_documentos_de_rotina_faltando_e_informativo() -> None:
    exigencias = Exigencias(
        documentos=[
            _cat("certidao_trabalhista"),
            _cat("contrato_social"),
            _cat("balanco_patrimonial"),
        ]
    )
    comparacao = comparar(exigencias, _perfil(documentos=[]), incompleta=False)
    [item] = comparacao.itens
    assert item.situacao == "informativo"
    assert "certidao_trabalhista" in item.motivo and "rotina" in item.motivo
    assert comparacao.veredito == "apto"


def test_documento_fora_da_rotina_faltando_continua_verificar() -> None:
    exigencias = Exigencias(documentos=[_cat("certidao_federal"), _cat("registro_conselho")])
    comparacao = comparar(exigencias, _perfil(documentos=[]), incompleta=False)
    [item] = comparacao.itens
    assert item.situacao == "verificar"
    assert "registro_conselho" in item.motivo
    assert comparacao.veredito == "verificar"


def test_documento_outro_continua_verificar() -> None:
    comparacao = comparar(Exigencias(documentos=[_cat("outro")]), _perfil(), incompleta=False)
    assert _situacao(comparacao, "documentos") == "verificar"


def test_documento_de_rotina_em_duvida_continua_verificar() -> None:
    duvida = CategoriaEvidencia(valor="certidao_estadual", trecho="t", pagina=2, duvida=True)
    comparacao = comparar(Exigencias(documentos=[duvida]), _perfil(documentos=[]), incompleta=False)
    assert _situacao(comparacao, "documentos") == "verificar"


def test_documento_de_rotina_em_conflito_continua_verificar() -> None:
    comparacao = comparar(
        Exigencias(documentos=[_cat("certidao_estadual", conflito=True)]),
        _perfil(documentos=[]),
        incompleta=False,
    )
    assert _situacao(comparacao, "documentos") == "verificar"


@pytest.mark.parametrize(
    "campo", ["garantia_proposta_percentual", "garantia_contratual_percentual"]
)
def test_garantia_sem_percentual_e_informativa(campo: str) -> None:
    comparacao = comparar(Exigencias(**{campo: _valor(None)}), _perfil(), incompleta=False)
    [item] = comparacao.itens
    assert item.situacao == "informativo"
    assert "sem percentual" in item.motivo
    assert comparacao.veredito == "apto"


def test_garantia_acima_do_maximo_continua_verificar() -> None:
    comparacao = comparar(
        Exigencias(garantia_contratual_percentual=_valor("10")), _perfil(), incompleta=False
    )
    assert _situacao(comparacao, "garantia_contratual_percentual") == "verificar"
