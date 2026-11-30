"""Regressões da re-revisão da frente querido-diario: nenhum nome de pessoa nem documento.

Desenho novo (decisão do coordenador, 30/11/2026): do diário só ficam campos estruturados e
o objeto recortado e conferido; ato com pessoa física contratada não é gravado. Textos
sintéticos no formato dos casos que a re-revisão reproduziu; nomes e números inventados.
"""

import pytest

from radar.coleta.diario_texto import Trecho, analisar_trecho
from radar.comum.dados_pessoais import (
    CPF_MASCARADO,
    mascarar_documentos,
    tem_documento,
    tem_nome_de_pessoa,
)

NOMES = ("JOSÉ", "MARIA", "JOÃO", "PEDRO", "Fulano", "SILVA", "ALVES", "SOUZA")


def _sem_pessoa(trecho: Trecho | None) -> None:
    """Nenhum campo do trecho mostra nome ou documento."""
    if trecho is None:
        return
    for campo in (trecho.objeto, trecho.processo, trecho.numero_modalidade, trecho.orgao):
        if campo is None:
            continue
        assert not any(nome.lower() in campo.lower() for nome in NOMES), campo
        assert not tem_documento(campo), campo


# ---------- C1.1: ato de pessoal ----------

PORTARIA_CAIXA_MISTA = (
    "Aviso de licitação\n"
    "Pregão nº 4/2026 SAAE, objeto: rede de esgoto no Centro.\n"
    "Portaria nº 12/2026 - O Diretor resolve conceder gratificação a JOSÉ ALVES, "
    "RG 12.345.678-9, encarregado de rede de esgoto.\n"
)


def test_portaria_em_caixa_mista_no_comeco_da_linha_e_ruido() -> None:
    # O termo dentro da portaria: o título no começo da linha descarta o ato.
    excerto = "gratificação a JOSÉ ALVES, RG 12.345.678-9, encarregado de rede de esgoto"
    assert analisar_trecho("rede de esgoto", excerto, PORTARIA_CAIXA_MISTA) is None
    # O termo do aviso: vira aviso, e nada da portaria entra nos campos.
    aviso = analisar_trecho(
        "rede de esgoto", "objeto: rede de esgoto no Centro", PORTARIA_CAIXA_MISTA
    )
    assert aviso is not None and aviso.tipo == "aviso_licitacao"
    _sem_pessoa(aviso)


@pytest.mark.parametrize(
    "frase",
    [
        "concede gratificação a JOSÉ ALVES, encarregado",
        "dá posse a JOSÉ ALVES, encarregado",
        "convoca JOSÉ ALVES, encarregado",
        "JOSÉ ALVES, lotado na Divisão, encarregado",
        "admite JOSÉ ALVES em cargo em comissão de encarregado",
        "readaptação do funcionário JOSÉ ALVES, encarregado",
        "JOSÉ ALVES, matrícula 1234, encarregado",
    ],
)
def test_vocabulario_de_pessoal_e_ruido(frase: str) -> None:
    texto = f"EXTRATO DO CONTRATO Nº 3/2026 do SAAE. Fica registrado: {frase} de rede de esgoto."
    assert analisar_trecho("rede de esgoto", texto) is None


def test_contratacao_temporaria_com_cpf_e_ruido() -> None:
    texto = (
        "EXTRATO DE CONTRATO Nº 5/2026 SAAE. Contratado: MARIA DA SILVA, CPF 123.456.789-01, "
        "função de agente de leitura de hidrômetro, por prazo determinado."
    )
    assert analisar_trecho("leitura de hidrometro", texto) is None


# ---------- C1.2: pessoa física contratada ----------


@pytest.mark.parametrize(
    "texto",
    [
        "EXTRATO DO CONTRATO Nº 6/2026 SAAE. Contratada: JOÃO DA SILVA PEREIRA, "
        "CPF ***.***.***-**. Objeto: ligação de água no bairro Jardim.",
        "TERMO DE RATIFICAÇÃO RATIFICO a dispensa de licitação nº 3/2026 do SAAE em favor de "
        "JOÃO DA SILVA, CPF 12345678901, para ligação de água.",
        "TERMO DE RATIFICAÇÃO RATIFICO a dispensa de licitação nº 3/2026 do SAAE em favor de "
        "JOÃO DA SILVA, para ligação de água.",
        "EXTRATO DO CONTRATO Nº 7/2026 SAAE. Contratada pessoa física para ligação de água.",
    ],
)
def test_ato_com_pessoa_fisica_contratada_nao_e_gravado(texto: str) -> None:
    assert analisar_trecho("ligacao de agua", texto) is None


def test_empresa_em_favor_de_passa() -> None:
    texto = (
        "TERMO DE RATIFICAÇÃO RATIFICO a dispensa de licitação nº 3/2026 do SAAE em favor da "
        "empresa HIDRO SANEAMENTO LTDA, CNPJ 12.345.678/0001-90, para ligação de água."
    )
    trecho = analisar_trecho("ligacao de agua", texto)
    assert trecho is not None and trecho.tipo == "ratificacao"
    _sem_pessoa(trecho)


def test_aviso_de_licitacao_que_cita_pessoa_fisica_sem_documento_passa() -> None:
    texto = (
        "AVISO DE LICITAÇÃO Pregão nº 8/2026 do SAAE. Objeto: ligação de água no bairro Jardim. "
        "Vedada a participação de pessoa física."
    )
    trecho = analisar_trecho("ligacao de agua", texto)
    assert trecho is not None and trecho.objeto == "ligação de água no bairro Jardim"


def test_objeto_com_nome_de_pessoa_vira_ver_no_diario() -> None:
    texto = (
        "AVISO DE LICITAÇÃO Pregão nº 8/2026 do SAAE. Objeto: serviços de leitura de hidrômetro "
        "acompanhados por Carlos Eduardo Ramos. Sessão em 15/12/2026."
    )
    trecho = analisar_trecho("leitura de hidrometro", texto)
    assert trecho is not None and trecho.objeto is None
    assert trecho.numero_modalidade == "8/2026"


# ---------- C1.3: grafias de CPF e RG ----------


@pytest.mark.parametrize(
    "texto",
    [
        "CPF 123.456.789 - 01",
        "CPF 123.456.789–01",
        "CPF 123 . 456 . 789 - 01",
        "CPF 123.456.\n789-01",
        "CPF 123.456. 789-01",
        "inscrito no CPF sob o nº 12345678901",
        "C.P.F. 123-456-789-01",
    ],
)
def test_cpf_em_grafia_de_pdf_e_ocr(texto: str) -> None:
    mascarado = mascarar_documentos(texto)
    assert CPF_MASCARADO in mascarado
    assert "789" not in mascarado


@pytest.mark.parametrize(
    "texto",
    [
        "Carteira de Identidade nº 12345678",
        "identidade nº 1234567 SSP/SP",
        "RG n.º 12.345.678 - 9",
    ],
)
def test_rg_rotulado_de_outro_jeito(texto: str) -> None:
    mascarado = mascarar_documentos(texto)
    assert "345" not in mascarado and "- 9" not in mascarado


def test_mascara_preserva_cnpj_processo_valor_e_telefone() -> None:
    texto = "CNPJ 46.481.156/0001-32, processo 1.310/2026, R$ 1.677.542,72, fone (019) 2122-4410"
    assert mascarar_documentos(texto) == texto


def test_nome_de_pessoa_e_vocabulario() -> None:
    assert tem_nome_de_pessoa("contratação de JOÃO DA SILVA para leitura")
    assert tem_nome_de_pessoa("acompanhado por Maria Souza")
    assert not tem_nome_de_pessoa("Execução de adutora de água tratada e rede de esgotos")
    assert not tem_nome_de_pessoa("SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO DE SALTO")
    assert not tem_nome_de_pessoa("HIDRO SANEAMENTO LTDA")


# ---------- I1 e I3 ----------


def test_fraude_sem_contexto_de_agua_e_ruido() -> None:
    clausula = (
        "EXTRATO DO CONTRATO Nº 4/2026 SAAE. Objeto: material de escritório. A contratada "
        "não poderá praticar fraude no procedimento."
    )
    assert analisar_trecho("fraude", clausula) is None
    legitimo = (
        "AVISO DE LICITAÇÃO Pregão nº 11/2026 do SAAE. Objeto: combate a fraude em "
        "hidrômetros e ligações clandestinas de água."
    )
    trecho = analisar_trecho("fraude", legitimo)
    assert trecho is not None and trecho.tipo == "aviso_licitacao"


def test_homologacao_no_comeco_da_linha_em_caixa_mista_nao_troca_o_tipo() -> None:
    texto = (
        "AVISO DE LICITAÇÃO\nPregão nº 9/2026 do SAAE. Abertura da sessão em 15/12/2026.\n"
        "Homologação: após a disputa.\nObjeto: assentamento de tubulação de rede de água."
    )
    trecho = analisar_trecho("assentamento de tubulacao", texto)
    assert trecho is not None and trecho.tipo == "aviso_licitacao"
    assert trecho.data_sessao is not None
