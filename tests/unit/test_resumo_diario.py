"""Montagem do resumo diário: blocos, ordem, assunto, casos vazios e sem e-mail no corpo."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from test_agenda import edital

from radar.editais import EditalResumo, Mudanca, montar_resumo
from radar.editais.resumo_diario import descrever_mudanca, veredito_curto

FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 11, 30, 9, 40, tzinfo=FUSO)
DESDE = AGORA - timedelta(days=1)
PAINEL = "https://painel.exemplo"


def novo(id_na_fonte: str, veredito: str | None, **kw: object) -> EditalResumo:
    # Encerra longe: fora dos prazos críticos (o apto sem triagem cairia lá).
    kw.setdefault("encerramento", datetime(2026, 12, 20, 10, 0))
    base = edital(id_na_fonte, triagem=None, veredito=veredito, **kw)  # type: ignore[arg-type]
    return type(base)(**{**base.__dict__, "primeiro_visto_em": AGORA - timedelta(hours=3)})


def test_dia_vazio_diz_que_nao_ha_nada() -> None:
    resumo = montar_resumo([], AGORA, desde=DESDE, considerar_veredito=True, url_painel=PAINEL)
    assert resumo.vazio
    assert resumo.assunto == "Radar 30/11: nada novo"
    assert "Nada novo desde o último resumo; coleta em dia." in resumo.texto
    assert f"Painel: {PAINEL}/#/" in resumo.texto
    assert "<html" in resumo.html and "Nada novo" in resumo.html


def test_so_prazos_dos_triados_por_faixa() -> None:
    editais = [
        edital("d1", encerramento=datetime(2026, 12, 1, 10, 0)),  # amanhã: D-1
        edital("d3", encerramento=datetime(2026, 12, 3, 14, 0), triagem="avaliando"),  # D-3
        edital("d7", encerramento=datetime(2026, 12, 6, 9, 0)),  # D-7
        edital("longe", encerramento=datetime(2026, 12, 20, 9, 0)),  # fora
        edital("sem_triagem", encerramento=datetime(2026, 12, 1, 9, 0), triagem=None),
        edital("confirmar", encerramento=None, prazo_a_confirmar=True),
    ]
    resumo = montar_resumo(editais, AGORA, desde=DESDE, considerar_veredito=True)
    # "Data a confirmar" é listado, mas não conta como prazo crítico.
    assert (resumo.prazos, resumo.novos, resumo.alterados) == (3, 0, 0)
    assert resumo.assunto == "Radar 30/11: 3 prazos críticos"
    texto = resumo.texto
    assert texto.index("D-1:") < texto.index("D-3:") < texto.index("D-7:")
    assert texto.index("Data a confirmar:") > texto.index("D-7:")
    assert "[Vamos participar] SAAE Exemplo (SP): encerra 01/12 às 10:00 (amanhã)" in texto
    assert "[Avaliando]" in texto and "(em 3 dias)" in texto
    assert "triados como Avaliando ou Vamos participar" in texto
    assert "20/12" not in texto


def test_sem_triagem_os_prazos_sao_dos_aptos_e_verificar() -> None:
    editais = [
        edital("a", encerramento=datetime(2026, 12, 2, 10, 0), triagem=None, veredito="apto"),
        edital("i", encerramento=datetime(2026, 12, 2, 10, 0), triagem=None, veredito="inapto"),
    ]
    resumo = montar_resumo(editais, AGORA, desde=DESDE, considerar_veredito=True)
    assert resumo.prazos == 1
    assert "nenhum edital triado ainda" in resumo.texto


def test_so_novos_com_veredito_e_motivo() -> None:
    editais = [
        novo("p", None),
        novo("i", "inapto"),
        novo("a", "apto"),
        type(novo("v", "verificar"))(
            **{**novo("v", "verificar").__dict__, "motivo_verificar": "atestado_tecnico"}
        ),
        # Visto antes do último resumo: não é novo.
        edital("velho", triagem=None, encerramento=datetime(2026, 12, 20, 10, 0)),
    ]
    resumo = montar_resumo(editais, AGORA, desde=DESDE, considerar_veredito=True)
    assert (resumo.prazos, resumo.novos) == (0, 4)
    assert resumo.assunto == "Radar 30/11: 4 novos"
    texto = resumo.texto
    # Ordem: apto, verificar, pendente, inapto.
    assert (
        texto.index("- apto ·")
        < texto.index("- verificar: atestado tecnico ·")
        < texto.index("- análise pendente ·")
        < texto.index("- inapto pelo perfil ·")
    )


def test_novo_triado_nao_conta_como_novo() -> None:
    triado = type(novo("t", "apto"))(**{**novo("t", "apto").__dict__, "triagem": edital().triagem})
    assert montar_resumo([triado], AGORA, desde=DESDE, considerar_veredito=True).novos == 0


def test_sem_envio_anterior_usa_a_janela_de_novos_do_painel() -> None:
    resumo = montar_resumo([novo("n", "apto")], AGORA, desde=None, considerar_veredito=True)
    assert resumo.novos == 1


def test_perfil_de_exemplo_nao_mostra_veredito() -> None:
    resumo = montar_resumo([novo("n", "inapto")], AGORA, desde=DESDE, considerar_veredito=False)
    assert "sem veredito (perfil de exemplo)" in resumo.texto
    assert "Aderência indisponível" in resumo.texto
    assert veredito_curto(novo("n", None), True) == "análise pendente"


def test_alterados_so_quando_ha_registro_de_mudanca() -> None:
    alvo = edital("m", encerramento=datetime(2026, 12, 20, 10, 0))
    mudanca = Mudanca(
        "pncp",
        "m",
        AGORA - timedelta(hours=2),
        "data_encerramento_proposta",
        "2026-12-10T10:00:00",
        "2026-12-20T10:00:00",
    )
    fora = Mudanca("pncp", "outro", AGORA, "objeto", "a", "b")
    resumo = montar_resumo(
        [alvo], AGORA, desde=DESDE, considerar_veredito=True, mudancas=[mudanca, fora]
    )
    assert resumo.alterados == 1
    assert "ALTERADOS (1)" in resumo.texto
    assert "encerramento: 10/12/2026 10:00 → 20/12/2026 10:00" in resumo.texto
    # Sem a tabela (None) ou sem linhas: o bloco some sem aviso.
    for mudancas in (None, []):
        sem = montar_resumo([alvo], AGORA, desde=DESDE, considerar_veredito=True, mudancas=mudancas)
        assert "ALTERADOS" not in sem.texto and sem.alterados == 0


def test_documento_novo() -> None:
    texto = descrever_mudanca(Mudanca("pncp", "x", AGORA, "documento_novo", None, "Errata 1.pdf"))
    assert texto == "documento novo: Errata 1.pdf"


def test_falha_de_coleta_entra_no_assunto() -> None:
    resumo = montar_resumo(
        [], AGORA, desde=DESDE, considerar_veredito=True, falhas=[("sanepar", "falha")]
    )
    assert resumo.assunto == "Radar 30/11: coleta com problema"
    assert "sanepar: a última leitura falhou" in resumo.texto
    assert "Nada novo" not in resumo.texto


def test_links_e_escape_no_html() -> None:
    perigoso = novo("x", "apto", objeto="Rede <script>alert(1)</script> & cia")
    resumo = montar_resumo(
        [perigoso], AGORA, desde=DESDE, considerar_veredito=True, url_painel=PAINEL
    )
    assert f"{PAINEL}/#/edital/pncp~x" in resumo.texto
    assert "<script>" not in resumo.html and "&lt;script&gt;" in resumo.html
    assert f'href="{PAINEL}/#/edital/pncp~x"' in resumo.html


def test_nao_vamos_fica_fora_de_tudo() -> None:
    descartado = edital("n", encerramento=datetime(2026, 12, 1, 10, 0), triagem="nao_vamos")
    resumo = montar_resumo([descartado], AGORA, desde=DESDE, considerar_veredito=True)
    assert resumo.vazio


def test_corpo_sem_email_de_usuario() -> None:
    editais = [edital("d1", encerramento=datetime(2026, 12, 1, 10, 0)), novo("n", "apto")]
    resumo = montar_resumo(editais, AGORA, desde=DESDE, considerar_veredito=True, url_painel=PAINEL)
    # A triagem guarda quem marcou (`alterado_por`); o e-mail não o repete.
    assert "@" not in resumo.texto and "@" not in resumo.html


def test_lista_de_novos_corta_em_30() -> None:
    editais = [novo(f"n{i}", "apto") for i in range(35)]
    resumo = montar_resumo(editais, AGORA, desde=DESDE, considerar_veredito=True)
    assert resumo.novos == 35
    assert "e mais 5 no painel" in resumo.texto


def test_data_a_confirmar_nao_conta_no_assunto() -> None:
    adiado = edital("c", encerramento=None, prazo_a_confirmar=True)
    resumo = montar_resumo([adiado], AGORA, desde=DESDE, considerar_veredito=True)
    assert resumo.prazos == 0 and resumo.assunto == "Radar 30/11: nada novo"
    assert "Data a confirmar:" in resumo.texto


def test_so_mudancas_relevantes_entram() -> None:
    from radar.editais.resumo_diario import mudanca_relevante

    def m(campo: str, novo: str) -> Mudanca:
        return Mudanca("pncp", "m", AGORA, campo, "a", novo)

    assert mudanca_relevante(m("situacao", "Suspensa"))
    assert not mudanca_relevante(m("situacao", "Encerrada"))
    assert mudanca_relevante(m("valor_estimado", "1"))


def test_alterados_corta_em_30() -> None:
    editais = [edital(f"a{i}", encerramento=datetime(2026, 12, 20, 10, 0)) for i in range(35)]
    mudancas = [Mudanca("pncp", f"a{i}", AGORA, "objeto", "x", f"y{i}") for i in range(35)]
    resumo = montar_resumo(editais, AGORA, desde=DESDE, considerar_veredito=True, mudancas=mudancas)
    assert resumo.alterados == 35
    assert "ALTERADOS (35)" in resumo.texto and "e mais 5 no painel" in resumo.texto
    assert resumo.texto.count("objeto: x →") == 30


def test_valor_formatado_pelo_campo() -> None:
    valor = Mudanca("pncp", "x", AGORA, "valor_estimado", "20261231", "1369661.52")
    assert descrever_mudanca(valor) == "valor estimado: R$ 20.261.231,00 → R$ 1.369.661,52"
    objeto = Mudanca("pncp", "x", AGORA, "objeto", "2026-12-31", "Rede")
    assert descrever_mudanca(objeto) == "objeto: 2026-12-31 → Rede"


def test_triado_fora_dos_abertos_entra_em_alterados() -> None:
    from radar.editais import EditalDetalhe

    base = edital("s", encerramento=datetime(2026, 12, 3, 10, 0))
    suspenso = EditalDetalhe(
        **base.__dict__,
        orgao_cnpj=None,
        situacao_nome="Suspensa",
        situacao_normalizada="outra",
        data_publicacao=None,
        data_abertura_proposta=None,
    )
    # Sem registro de mudanças: entra pela situação atual.
    sem_registro = montar_resumo(
        [], AGORA, desde=DESDE, considerar_veredito=True, editais_fora=[suspenso]
    )
    assert sem_registro.alterados == 1 and not sem_registro.vazio
    assert "[Vamos participar] SAAE Exemplo (SP)" in sem_registro.texto
    assert "saiu dos abertos: Suspensa" in sem_registro.texto
    # Com registro e sem mudança desde o último resumo: não repete.
    assert (
        montar_resumo(
            [], AGORA, desde=DESDE, considerar_veredito=True, mudancas=[], editais_fora=[suspenso]
        ).alterados
        == 0
    )
    mudanca = Mudanca("pncp", "s", AGORA, "situacao", "Divulgada no PNCP", "Suspensa")
    com_registro = montar_resumo(
        [],
        AGORA,
        desde=DESDE,
        considerar_veredito=True,
        mudancas=[mudanca],
        editais_fora=[suspenso],
    )
    assert "situação: Divulgada no PNCP → Suspensa" in com_registro.texto
