"""Achados da revisão adversária da frente ia-campos (29/11/2026): C1 a C3, I1 a I8 e os
menores baratos. A regra de fundo é a mesma da auditoria: na dúvida, `verificar`; `inapto` só
quando o edital elimina de fato."""

import json
from decimal import Decimal
from functools import partial
from typing import Any

import pytest

from radar.analise.comparacao import Comparacao, ItemComparacao
from radar.analise.comparacao import comparar as _comparar
from radar.analise.exigencias import (
    Achado,
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    ValorEvidencia,
)
from radar.analise.extrator import extrair_exigencias
from radar.analise.ficha import ler_ficha
from radar.analise.medicao import TODOS
from radar.analise.normalizacao import ancorar, juntar, sinais_do_texto
from radar.analise.pacotes import escolher_no_pacote
from radar.analise.perfil import IndicesPerfil, Perfil
from radar.analise.provedor import ConfigIA, ErroProvedor, Pedido, PrecoModelo, Resposta

# Estes testes medem a regra de cada campo; a contenção dos campos sem acerto medido tem
# teste próprio (test_contencao_campos_ia.py).
comparar = partial(_comparar, medidos=TODOS)

MODELO = "amazon.nova-lite-v1:0"


def _config(caracteres: int = 30000, max_trechos: int = 34) -> ConfigIA:
    return ConfigIA(
        regiao="us-east-2",
        modelo_padrao=MODELO,
        teto_mensal_usd=Decimal("2"),
        max_editais_por_rodada=10,
        caracteres_por_trecho=caracteres,
        max_trechos=max_trechos,
        max_tokens=4096,
        modelos={
            MODELO: PrecoModelo(
                modo_saida="ferramenta",
                entrada_usd_mtok=Decimal("0.06"),
                saida_usd_mtok=Decimal("0.24"),
            )
        },
    )


def _achado(
    campo: str, valor: str = "", numero: float | None = None, unidade: str = "", trecho: str = ""
) -> Achado:
    return Achado(campo=campo, valor=valor, numero=numero, unidade=unidade, trecho=trecho)


def _perfil(**mudancas: Any) -> Perfil:
    base: dict[str, Any] = {
        "porte": "demais",
        "capital_social": Decimal("1000000"),
        "patrimonio_liquido": Decimal("1500000"),
        "garantia_maxima_percentual": Decimal("5"),
        "faz_visita_tecnica": True,
        "depende_de_consorcio": False,
        "documentos": [],
    }
    base.update(mudancas)
    return Perfil(**base)


def _item(comparacao: Comparacao, campo: str) -> ItemComparacao:
    [item] = [i for i in comparacao.itens if i.campo == campo]
    return item


def _extrair(
    texto: str, achados: list[Achado], valor_estimado: Decimal | None = None
) -> Exigencias:
    pagina = f"[[pagina 7]]\n{texto}"
    ancorados, _ = ancorar(achados, pagina, 7)
    exigencias, _ = juntar(ancorados, valor_estimado, sinais_do_texto(pagina, 7))
    return exigencias


# --- C1: índice com alternativa por patrimônio líquido -------------------------------------
ALTERNATIVA = (
    "10.4. As licitantes que apresentarem Liquidez Geral (LG) inferior a 1,00 deverão comprovar"
    " patrimônio líquido mínimo de 10% (dez por cento) do valor estimado da contratação."
)
INDICE_SECO = "10.3. Será exigido índice de Liquidez Geral (LG) igual ou superior a 1,00."


def test_indice_abaixo_com_alternativa_por_pl_no_mesmo_trecho_nao_e_inapto() -> None:
    exigencias = _extrair(
        ALTERNATIVA,
        [
            _achado("indice_contabil", "lg", 1, ">=", ALTERNATIVA),
            _achado("patrimonio_liquido_minimo", "percentual", 10, "%", ALTERNATIVA),
        ],
        Decimal("10000000"),
    )
    perfil = _perfil(indices_contabeis=IndicesPerfil(lg=Decimal("0.9")))
    comparacao = comparar(exigencias, perfil, False)
    item = _item(comparacao, "indice_lg")
    assert item.situacao == "verificar"
    assert "alternativa" in item.motivo
    assert _item(comparacao, "patrimonio_liquido_minimo").situacao == "atende"
    assert comparacao.veredito == "verificar"


def test_alternativa_em_outra_frase_do_edital_tambem_vale() -> None:
    # O modelo cita só a frase do índice; a alternativa está na frase seguinte do edital.
    texto = f"{INDICE_SECO}\n{ALTERNATIVA}"
    exigencias = _extrair(texto, [_achado("indice_contabil", "lg", 1, ">=", INDICE_SECO)])
    assert exigencias.alternativa_aos_indices is not None
    assert exigencias.alternativa_aos_indices.trecho.startswith("As licitantes que apresentarem")
    perfil = _perfil(indices_contabeis=IndicesPerfil(lg=Decimal("0.9")))
    assert _item(comparar(exigencias, perfil, False), "indice_lg").situacao == "verificar"


def test_indice_abaixo_sem_alternativa_continua_inapto() -> None:
    # OE-306/26: índices (22.3.2) e patrimônio (22.3.3) são exigências separadas, sem alternativa.
    texto = (
        f"{INDICE_SECO}\n22.3.3. Estarão inabilitadas as Proponentes que possuírem Patrimônio"
        " Líquido inferior a 20% (vinte por cento) do valor da sua proposta."
    )
    exigencias = _extrair(texto, [_achado("indice_contabil", "lg", 1, ">=", INDICE_SECO)])
    assert exigencias.alternativa_aos_indices is None
    perfil = _perfil(indices_contabeis=IndicesPerfil(lg=Decimal("0.9")))
    comparacao = comparar(exigencias, perfil, False)
    assert _item(comparacao, "indice_lg").situacao == "nao_atende"
    assert comparacao.veredito == "inapto"


# --- C2: percentual sobre o lote ou a proposta ---------------------------------------------
@pytest.mark.parametrize(
    ("trecho", "base"),
    [
        (
            "Patrimônio líquido mínimo de 10% (dez por cento) do valor estimado do lote para o"
            " qual a licitante apresentar proposta.",
            "lote",
        ),
        (
            "Patrimônio líquido mínimo de 10% (dez por cento) do valor total estimado de cada"
            " item cotado.",
            "lote",
        ),
        (
            "Patrimônio líquido mínimo de 10% (dez por cento) do valor da proposta apresentada.",
            "proposta",
        ),
    ],
)
def test_percentual_sobre_lote_ou_proposta_nunca_e_inapto(trecho: str, base: str) -> None:
    exigencias = _extrair(
        trecho,
        [_achado("patrimonio_liquido_minimo", "percentual", 10, "%", trecho)],
        Decimal("20000000"),
    )
    pl = exigencias.patrimonio_liquido_minimo
    assert pl is not None and pl.base_percentual == base
    assert pl.numero == Decimal("2000000")  # o teto: 10% do total
    comparacao = comparar(exigencias, _perfil(patrimonio_liquido=Decimal("900000")), False)
    item = _item(comparacao, "patrimonio_liquido_minimo")
    assert item.situacao == "verificar"
    assert comparacao.veredito == "verificar"
    assert item.exigido.startswith("até R$ 2.000.000,00")


def test_percentual_do_lote_com_perfil_acima_do_teto_atende() -> None:
    trecho = "Capital social mínimo de 10% (dez por cento) do valor estimado do lote."
    exigencias = _extrair(
        trecho,
        [_achado("capital_social_minimo", "percentual", 10, "%", trecho)],
        Decimal("5000000"),
    )
    assert _item(comparar(exigencias, _perfil(), False), "capital_social_minimo").situacao == (
        "atende"
    )


def test_percentual_do_valor_estimado_da_contratacao_citando_item_do_edital_converte() -> None:
    # "nos termos do item 9.3" é referência a cláusula, não base de cálculo.
    trecho = (
        "Patrimônio líquido mínimo de 10% (dez por cento) do valor estimado da contratação, nos"
        " termos do item 9.3."
    )
    exigencias = _extrair(
        trecho,
        [_achado("patrimonio_liquido_minimo", "percentual", 10, "%", trecho)],
        Decimal("20000000"),
    )
    pl = exigencias.patrimonio_liquido_minimo
    assert pl is not None and pl.base_percentual == ""
    comparacao = comparar(exigencias, _perfil(patrimonio_liquido=Decimal("900000")), False)
    assert _item(comparacao, "patrimonio_liquido_minimo").situacao == "nao_atende"


# --- C3: consórcio permitido e perfil que depende de consórcio ------------------------------
def _valor(numero: str) -> ValorEvidencia:
    return ValorEvidencia(numero=Decimal(numero), trecho="capital de 10%", pagina=9)


def _cat(valor: str, **extras: Any) -> CategoriaEvidencia:
    return CategoriaEvidencia(valor=valor, trecho="consórcio", pagina=5, **extras)


@pytest.mark.parametrize(
    "consorcio",
    [_cat("permitido"), None, _cat("vedado", conflito=True), _cat("vedado", duvida=True)],
)
def test_capital_e_pl_abaixo_com_perfil_em_consorcio_e_verificar(
    consorcio: CategoriaEvidencia | None,
) -> None:
    exigencias = Exigencias(
        capital_social_minimo=_valor("8500000"),
        patrimonio_liquido_minimo=_valor("8500000"),
        consorcio=consorcio,
    )
    comparacao = comparar(exigencias, _perfil(depende_de_consorcio=True), False)
    for campo in ("capital_social_minimo", "patrimonio_liquido_minimo"):
        item = _item(comparacao, campo)
        assert item.situacao == "verificar"
        assert "possível via consórcio" in item.motivo
    assert comparacao.veredito == "verificar"


def test_consorcio_vedado_sem_duvida_continua_inapto() -> None:
    exigencias = Exigencias(capital_social_minimo=_valor("8500000"), consorcio=_cat("vedado"))
    comparacao = comparar(exigencias, _perfil(depende_de_consorcio=True), False)
    assert _item(comparacao, "capital_social_minimo").situacao == "nao_atende"
    assert comparacao.veredito == "inapto"


def test_perfil_que_disputa_sozinho_continua_inapto_no_capital() -> None:
    exigencias = Exigencias(capital_social_minimo=_valor("8500000"), consorcio=_cat("permitido"))
    comparacao = comparar(exigencias, _perfil(), False)
    assert _item(comparacao, "capital_social_minimo").situacao == "nao_atende"


def test_indice_nao_se_soma_em_consorcio() -> None:
    indice = IndiceContabil(indice="lg", operador=">=", numero=Decimal("1"), trecho="LG", pagina=3)
    exigencias = Exigencias(indices_contabeis=[indice], consorcio=_cat("permitido"))
    perfil = _perfil(depende_de_consorcio=True, indices_contabeis=IndicesPerfil(lg=Decimal("0.5")))
    assert _item(comparar(exigencias, perfil, False), "indice_lg").situacao == "nao_atende"


# --- I1: vedada a subcontratação total ou da parcela de maior relevância ----------------------
@pytest.mark.parametrize(
    "trecho",
    [
        "É vedada a subcontratação total do objeto contratado.",
        "Fica vedada a subcontratação da parcela de maior relevância técnica do objeto.",
        "Não será permitida a subcontratação integral dos serviços.",
    ],
)
def test_vedacao_so_da_subcontratacao_total_e_parcial(trecho: str) -> None:
    exigencias = _extrair(trecho, [_achado("subcontratacao", "vedada", None, "", trecho)])
    sub = exigencias.subcontratacao
    assert sub is not None and (sub.valor, sub.percentual_maximo) == ("parcial", None)
    perfil = _perfil(subcontratacao_percentual=Decimal("20"))
    comparacao = comparar(exigencias, perfil, False)
    assert _item(comparacao, "subcontratacao").situacao == "verificar"
    assert comparacao.veredito == "verificar"


@pytest.mark.parametrize(
    "trecho",
    [
        "É vedada a subcontratação total ou parcial do objeto.",
        "A subcontratação não será permitida.",
    ],
)
def test_vedacao_de_toda_subcontratacao_continua_vedada(trecho: str) -> None:
    exigencias = _extrair(trecho, [_achado("subcontratacao", "vedada", None, "", trecho)])
    assert exigencias.subcontratacao is not None and exigencias.subcontratacao.valor == "vedada"
    perfil = _perfil(subcontratacao_percentual=Decimal("20"))
    assert _item(comparar(exigencias, perfil, False), "subcontratacao").situacao == "nao_atende"


def test_subcontratacao_vedada_num_trecho_e_permitida_em_outro_e_conflito() -> None:
    # M5: o teste antigo com esse nome usava `parcial`.
    vedada, permitida = "A subcontratação não será permitida.", "É permitida a subcontratação."
    exigencias = _extrair(
        f"{vedada}\n{permitida}",
        [
            _achado("subcontratacao", "vedada", None, "", vedada),
            _achado("subcontratacao", "permitida", None, "", permitida),
        ],
    )
    sub = exigencias.subcontratacao
    assert sub is not None and sub.valor == "vedada" and sub.conflito
    perfil = _perfil(subcontratacao_percentual=Decimal("20"))
    assert _item(comparar(exigencias, perfil, False), "subcontratacao").situacao == "verificar"


# --- I2 e M6: siglas ILG, ILC, ISG; "LC 123/2006" --------------------------------------------
def test_siglas_com_i_na_frente_ancoram() -> None:
    trecho = "Índice ILG igual ou superior a 1,00 e ILC igual ou superior a 1,20."
    exigencias = _extrair(
        trecho,
        [
            _achado("indice_contabil", "ilg", 1, ">=", trecho),
            _achado("indice_contabil", "lc", 1.2, ">=", trecho),
        ],
    )
    indices = {i.indice: i.numero for i in exigencias.indices_contabeis}
    assert indices == {"lg": Decimal("1.0"), "lc": Decimal("1.2")}


def test_grau_de_endividamento_e_isg() -> None:
    trecho = "ISG igual ou superior a 1,00 e grau de endividamento (IEG) igual ou inferior a 0,60."
    exigencias = _extrair(
        trecho,
        [
            _achado("indice_contabil", "sg", 1, ">=", trecho),
            _achado("indice_contabil", "ieg", 0.6, "<=", trecho),
        ],
    )
    indices = {i.indice: i.numero for i in exigencias.indices_contabeis}
    assert indices == {"sg": Decimal("1.0"), "eg": Decimal("0.6")}


def test_lei_complementar_123_nao_e_liquidez_corrente() -> None:
    trecho = (
        "Observada a LC 123/2006, será exigido índice de Liquidez Corrente igual ou superior a"
        " 1,50."
    )
    exigencias = _extrair(trecho, [_achado("indice_contabil", "lc", 1.5, ">=", trecho)])
    [lc] = exigencias.indices_contabeis
    assert (lc.numero, lc.numero_sem_lastro) == (Decimal("1.5"), False)


# --- M1: operador estrito pelo trecho -------------------------------------------------------
@pytest.mark.parametrize(
    ("trecho", "do_modelo", "esperado"),
    [
        ("Liquidez Geral (LG) superior a 1,00.", ">=", ">"),
        ("Liquidez Geral (LG) igual ou superior a 1,00.", ">=", ">="),
        ("Liquidez Geral (LG) ≥ 1,00.", ">=", ">="),
        ("Liquidez Geral (LG) de no mínimo 1,00.", ">=", ">="),
        ("Endividamento Geral (EG) inferior a 0,50.", "<=", "<"),
        ("Endividamento Geral (EG) menor ou igual a 0,50.", "<=", "<="),
    ],
)
def test_operador_estrito_sai_do_trecho(trecho: str, do_modelo: str, esperado: str) -> None:
    nome = "lg" if "LG" in trecho else "eg"
    numero = 1.0 if nome == "lg" else 0.5
    exigencias = _extrair(trecho, [_achado("indice_contabil", nome, numero, do_modelo, trecho)])
    [indice] = exigencias.indices_contabeis
    assert indice.operador == esperado


def test_perfil_igual_ao_limite_com_superior_a_e_verificar() -> None:
    trecho = "Liquidez Geral (LG) superior a 1,00."
    exigencias = _extrair(trecho, [_achado("indice_contabil", "lg", 1, ">=", trecho)])
    perfil = _perfil(indices_contabeis=IndicesPerfil(lg=Decimal("1.00")))
    assert _item(comparar(exigencias, perfil, False), "indice_lg").situacao == "verificar"


# --- I3: a minuta, que é informativa, não tira o "apto" --------------------------------------
class _Provedor:
    def __init__(self, falha_se: str = "", cortada_se: str = "") -> None:
        self.falha_se, self.cortada_se = falha_se, cortada_se
        self.pedidos: list[Pedido] = []

    def gerar(self, pedido: Pedido) -> Resposta:
        self.pedidos.append(pedido)
        usada = Resposta(texto="", tokens_entrada=100, tokens_saida=50, latencia_ms=1)
        if self.cortada_se and self.cortada_se in pedido.texto:
            assert pedido.recusar_truncada
            raise ErroProvedor("resposta cortada em max_tokens", resposta=usada)
        if self.falha_se and self.falha_se in pedido.texto:
            return Resposta(
                texto="isto não é JSON", tokens_entrada=1, tokens_saida=1, latencia_ms=1
            )
        return Resposta(
            texto=json.dumps({"achados": []}), tokens_entrada=100, tokens_saida=5, latencia_ms=1
        )


EDITAL = ["edital " + "e" * 500, "edital fim " + "f" * 500]
MINUTA = ["MINUTA clausula " + "m" * 500, "MINUTA penalidades " + "p" * 500]


def test_trecho_invalido_so_da_minuta_nao_deixa_a_analise_incompleta() -> None:
    extracao = extrair_exigencias(
        EDITAL + MINUTA,
        _Provedor(falha_se="MINUTA penalidades"),
        MODELO,
        _config(caracteres=1200),
        None,
        paginas_informativas=frozenset({3, 4}),
    )
    assert extracao.trechos_invalidos >= 1
    assert not extracao.incompleta
    assert extracao.ficha_incompleta
    assert comparar(extracao.exigencias, _perfil(), extracao.incompleta).veredito == "apto"


def test_trecho_invalido_do_edital_continua_incompleta() -> None:
    extracao = extrair_exigencias(
        EDITAL + MINUTA,
        _Provedor(falha_se="edital fim"),
        MODELO,
        _config(caracteres=1200),
        None,
        paginas_informativas=frozenset({3, 4}),
    )
    assert extracao.incompleta


def test_corte_em_max_trechos_que_so_tira_a_minuta_nao_e_incompleta() -> None:
    config = _config(caracteres=600, max_trechos=2)
    extracao = extrair_exigencias(
        EDITAL + MINUTA, _Provedor(), MODELO, config, None, paginas_informativas=frozenset({3, 4})
    )
    assert extracao.truncado and not extracao.incompleta and extracao.ficha_incompleta
    sem_marca = extrair_exigencias(EDITAL + MINUTA, _Provedor(), MODELO, config, None)
    assert sem_marca.truncado and sem_marca.incompleta


def test_corte_que_tira_pagina_do_edital_e_incompleta() -> None:
    config = _config(caracteres=600, max_trechos=1)
    extracao = extrair_exigencias(
        EDITAL + MINUTA, _Provedor(), MODELO, config, None, paginas_informativas=frozenset({3, 4})
    )
    assert extracao.incompleta


# --- I7: resposta cortada em max_tokens é recusada --------------------------------------------
def test_extracao_pede_para_recusar_resposta_cortada() -> None:
    provedor = _Provedor()
    extrair_exigencias(EDITAL, provedor, MODELO, _config(), None)
    assert provedor.pedidos and all(p.recusar_truncada for p in provedor.pedidos)


def test_resposta_cortada_vira_trecho_invalido_e_conta_os_tokens() -> None:
    extracao = extrair_exigencias(
        EDITAL, _Provedor(cortada_se="edital fim"), MODELO, _config(caracteres=600), None
    )
    assert extracao.trechos_invalidos == 1 and extracao.incompleta
    assert extracao.tokens_saida >= 50  # a chamada cortada foi cobrada


# --- I5: pacote só com a minuta; "Edital e Minuta" --------------------------------------------
def test_zip_so_com_a_minuta_nao_tem_documento_de_edital() -> None:
    nomes = ["Anexo VII - Minuta do Contrato.pdf", "Planilha.xlsx"]
    assert escolher_no_pacote(nomes, limite=1) == []
    assert escolher_no_pacote(nomes) == []
    # O documento pedido é a própria minuta (tipo "Minuta do Contrato" do PNCP): aí serve.
    [minuta] = escolher_no_pacote(nomes, limite=1, minuta_sozinha=True)
    assert minuta.tipo == "Minuta do contrato"


def test_edital_e_minuta_no_mesmo_arquivo_e_o_edital() -> None:
    nomes = ["Anexo VII - Minuta do Contrato.pdf", "Edital e Minuta do Contrato.pdf", "TR.pdf"]
    escolhidos = escolher_no_pacote(nomes)
    assert [(e.nome, e.tipo) for e in escolhidos] == [
        ("Edital e Minuta do Contrato.pdf", "Edital"),
        ("TR.pdf", "Termo de referência"),
        ("Anexo VII - Minuta do Contrato.pdf", "Minuta do contrato"),
    ]


def test_minuta_do_contrato_do_edital_continua_minuta() -> None:
    nomes = ["Edital 05-2026.pdf", "Minuta do Contrato - Edital 05-2026.pdf"]
    assert [e.tipo for e in escolher_no_pacote(nomes)] == ["Edital", "Minuta do contrato"]


# --- I6: prazo relativo não recebe a data da sessão -------------------------------------------
def test_impugnacao_relativa_nao_fica_com_a_data_da_abertura() -> None:
    trecho = (
        "Impugnações poderão ser apresentadas até 3 (três) dias úteis antes da data de abertura"
        " da sessão pública, marcada para 10/12/2026 às 09h00."
    )
    exigencias = _extrair(
        trecho, [_achado("prazo_processo", "impugnacao", 3, "dias uteis", trecho)]
    )
    [prazo] = exigencias.prazos_processo
    assert (prazo.tipo, prazo.dias_antes, prazo.dias_uteis) == ("impugnacao", 3, True)
    assert prazo.data is None and prazo.hora is None and prazo.data_fim is None


def test_sessao_com_data_continua_com_data_e_hora() -> None:
    trecho = "A sessão pública será aberta em 10/12/2026 às 09h00, no portal de licitações."
    exigencias = _extrair(trecho, [_achado("prazo_processo", "sessao", None, "", trecho)])
    [prazo] = exigencias.prazos_processo
    assert prazo.data is not None and prazo.data.isoformat() == "2026-12-10"
    assert prazo.hora == "09:00"


# --- I8: categorias largas de qualificação nunca passam de verificar ---------------------------
@pytest.mark.parametrize("generica", ["outra_certificacao", "vinculo_profissional"])
def test_qualificacao_generica_no_perfil_nao_da_atende(generica: str) -> None:
    exigidas = [
        CategoriaEvidencia(valor="registro_crea", trecho="registro no CREA", pagina=8),
        CategoriaEvidencia(valor=generica, trecho="certificação NR-10 e CTPS", pagina=9),
    ]
    perfil = _perfil(qualificacoes=["registro_crea", generica])
    item = _item(comparar(Exigencias(qualificacao_pessoal=exigidas), perfil, False),
                 "qualificacao_pessoal")  # fmt: skip
    assert item.situacao == "verificar"
    assert generica in item.motivo
    assert item.pagina == 9  # o trecho a conferir é o da exigência larga


def test_qualificacoes_especificas_continuam_atendendo() -> None:
    exigidas = [
        CategoriaEvidencia(valor="registro_crea", trecho="registro no CREA", pagina=8),
        CategoriaEvidencia(valor="responsavel_tecnico", trecho="responsável técnico", pagina=8),
    ]
    perfil = _perfil(qualificacoes=["registro_crea", "responsavel_tecnico"])
    comparacao = comparar(Exigencias(qualificacao_pessoal=exigidas), perfil, False)
    assert _item(comparacao, "qualificacao_pessoal").situacao == "atende"


# --- M2: um item inválido não zera a ficha ----------------------------------------------------
def test_ficha_pula_so_o_item_que_nao_valida() -> None:
    bom = {"campo": "pagamento", "descricao": "medição mensal", "trecho": "t", "pagina": 3}
    futuro = {"campo": "campo_do_futuro", "trecho": "t", "pagina": 3}
    prazo = {"tipo": "sessao", "data": "2026-12-10", "trecho": "t", "pagina": 2}
    prazo_ruim = {"tipo": "tipo_do_futuro", "trecho": "t", "pagina": 2}
    riscos, prazos = ler_ficha(
        {"riscos": [futuro, bom, "lixo"], "prazos_processo": [prazo_ruim, prazo]}
    )
    assert [r.item.campo for r in riscos] == ["pagamento"]
    assert [p.tipo for p in prazos] == ["sessao"]
    assert ler_ficha({}) == ([], [])
    assert ler_ficha({"riscos": None, "prazos_processo": "x"}) == ([], [])
