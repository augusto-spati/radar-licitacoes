"""Agenda .ics (RFC 5545): CRLF, dobra em 75 octetos, escape, UID estável e SEQUENCE."""

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from radar.editais import EditalResumo, eventos_da_agenda, gerar_ics, selecionar_acompanhados
from radar.editais.agenda import Evento, dobrar_linha, escapar_texto, eventos_do_edital
from radar.editais.triagem import TriagemResumo

FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 11, 30, 9, 40, tzinfo=FUSO)


def edital(
    id_na_fonte: str = "123/2026",
    encerramento: datetime | None = datetime(2026, 12, 3, 10, 0),
    triagem: str | None = "participar",
    veredito: str | None = "apto",
    objeto: str = "Pesquisa de vazamentos, com geofone; rede de água",
    prazo_a_confirmar: bool = False,
) -> EditalResumo:
    return EditalResumo(
        fonte="pncp",
        id_na_fonte=id_na_fonte,
        objeto=objeto,
        orgao_nome="SAAE Exemplo",
        uf="SP",
        municipio="Exemplo",
        modalidade_id=6,
        modalidade_nome="Pregão",
        valor_estimado=None,
        data_encerramento_proposta=encerramento,
        link_origem=None,
        linhas=["perdas"],
        veredito=veredito,
        motivo_verificar=None,
        primeiro_visto_em=AGORA - timedelta(days=10),
        triagem=None if triagem is None else TriagemResumo(triagem, None, "local", AGORA),
        prazo_a_confirmar=prazo_a_confirmar,
    )


def _linhas_logicas(ics: str) -> list[str]:
    """Desdobra (RFC 5545 3.1): CRLF seguido de espaço continua a linha anterior."""
    return ics.replace("\r\n ", "").split("\r\n")


def test_arquivo_usa_crlf_e_linhas_de_ate_75_octetos() -> None:
    longo = edital(objeto="Serviço contínuo de pesquisa e detecção de vazamentos não visíveis " * 4)
    ics = gerar_ics(eventos_do_edital(longo, url_painel="https://painel.exemplo"), AGORA)

    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert "\n" not in ics.replace("\r\n", "")
    fisicas = ics.split("\r\n")[:-1]
    assert all(len(linha.encode("utf-8")) <= 75 for linha in fisicas)
    assert any(linha.startswith(" ") for linha in fisicas), "nenhuma linha foi dobrada"
    # Desdobrar devolve o texto inteiro (nada perdido na dobra, nenhum caractere partido).
    resumo = next(lin for lin in _linhas_logicas(ics) if lin.startswith("SUMMARY:"))
    assert "detecção de vazamentos não visíveis" in resumo


def test_dobra_nao_parte_caractere_multibyte() -> None:
    linha = "SUMMARY:" + "ã" * 80
    dobrada = dobrar_linha(linha)
    partes = dobrada.split("\r\n")
    assert all(len(p.encode("utf-8")) <= 75 for p in partes)
    assert "".join(p[1:] if i else p for i, p in enumerate(partes)) == linha


def test_escape_de_virgula_ponto_e_virgula_barra_e_quebra() -> None:
    assert escapar_texto("a,b;c\\d\ne") == r"a\,b\;c\\d\ne"
    ics = gerar_ics(eventos_do_edital(edital()), AGORA)
    resumo = next(lin for lin in _linhas_logicas(ics) if lin.startswith("SUMMARY:"))
    assert r"com geofone\; rede" in resumo and r"vazamentos\, com" in resumo


def test_encerramento_em_utc_com_alarmes() -> None:
    ics = gerar_ics(eventos_do_edital(edital()), AGORA)
    linhas = _linhas_logicas(ics)
    # 10:00 de Brasília = 13:00 UTC.
    assert "DTSTART:20261203T130000Z" in linhas
    assert "DTEND:20261203T133000Z" in linhas
    assert "TRIGGER:-P3D" in linhas and "TRIGGER:-P1D" in linhas
    assert "DTSTAMP:20261130T124000Z" in linhas
    assert linhas.count("BEGIN:VEVENT") == linhas.count("END:VEVENT") == 1


def test_uid_estavel_e_sequence_cresce_com_a_atualizacao() -> None:
    antes = eventos_do_edital(edital(), atualizado=datetime(2026, 11, 20, 8, 0))[0]
    depois = eventos_do_edital(
        edital(encerramento=datetime(2026, 12, 8, 10, 0)), atualizado=datetime(2026, 11, 29, 8, 0)
    )[0]
    assert antes.uid == depois.uid
    assert depois.sequencia > antes.sequencia
    outro = eventos_do_edital(edital(id_na_fonte="999/2026"))[0]
    assert outro.uid != antes.uid
    assert "/" not in antes.uid and "~" not in antes.uid


def test_prazo_a_confirmar_nao_gera_evento() -> None:
    assert eventos_do_edital(edital(encerramento=None, prazo_a_confirmar=True)) == []


def test_prazos_do_processo_com_data_viram_eventos_e_relativos_nao() -> None:
    prazos: list[Any] = [
        {"tipo": "impugnacao", "data": "2026-11-30", "hora": "18:00"},
        {"tipo": "visita_tecnica", "data": "2026-12-01", "data_fim": "2026-12-02"},
        {"tipo": "esclarecimento", "data": None, "dias_antes": 3, "dias_uteis": True},
        # A sessão no mesmo horário do encerramento não duplica.
        {"tipo": "sessao", "data": "2026-12-03", "hora": "10:00"},
        {"tipo": "desconhecido", "data": "2026-12-01"},
        "lixo",
    ]
    eventos = eventos_do_edital(edital(), prazos)
    tipos = sorted(e.uid.split("-")[0] for e in eventos)
    assert tipos == ["encerramento", "impugnacao", "visita_tecnica"]
    ics = _linhas_logicas(gerar_ics(eventos, AGORA))
    assert "DTSTART;VALUE=DATE:20261201" in ics and "DTEND;VALUE=DATE:20261203" in ics
    assert "DTSTART:20261130T210000Z" in ics


def test_prazos_gravados_pela_extracao_viram_eventos() -> None:
    """Contrato com a correcoes-auditoria: o JSONB é o `model_dump(mode="json")` de
    `PrazoProcesso` (data ISO, hora "HH:MM", `data_fim` e os campos de evidência)."""
    from radar.analise.exigencias import PrazoProcesso

    prazos: list[Any] = [
        PrazoProcesso(
            tipo="impugnacao", data=date(2026, 11, 30), hora="18:00", trecho="t", pagina=3
        ).model_dump(mode="json"),
        PrazoProcesso(
            tipo="visita_tecnica",
            data=date(2026, 12, 1),
            data_fim=date(2026, 12, 2),
            trecho="t",
            pagina=4,
        ).model_dump(mode="json"),
        PrazoProcesso(
            tipo="esclarecimento", dias_antes=3, dias_uteis=True, trecho="t", pagina=5
        ).model_dump(mode="json"),
    ]
    eventos = eventos_do_edital(edital(), prazos)
    assert sorted(e.uid.split("-")[0] for e in eventos) == [
        "encerramento",
        "impugnacao",
        "visita_tecnica",
    ]
    ics = _linhas_logicas(gerar_ics(eventos, AGORA))
    assert "DTSTART:20261130T210000Z" in ics
    assert "DTSTART;VALUE=DATE:20261201" in ics and "DTEND;VALUE=DATE:20261203" in ics


def test_sem_prazos_do_processo_so_o_encerramento() -> None:
    assert len(eventos_do_edital(edital(), [])) == 1


def test_link_do_painel_no_evento() -> None:
    evento = eventos_do_edital(edital(), url_painel="https://painel.exemplo/")[0]
    assert evento.url == "https://painel.exemplo/#/edital/pncp~123%2F2026"
    assert "URL:https://painel.exemplo/#/edital/pncp~123%2F2026" in _linhas_logicas(
        gerar_ics([evento], AGORA)
    )


def test_calendario_vazio_e_valido() -> None:
    assert gerar_ics([], AGORA).count("BEGIN:VCALENDAR") == 1


def test_selecao_prefere_triados_e_cai_para_aptos() -> None:
    triado = edital("t/1", triagem="avaliando")
    apto = edital("a/1", triagem=None, veredito="apto")
    inapto = edital("i/1", triagem=None, veredito="inapto")
    nao_vamos = edital("n/1", triagem="nao_vamos")
    assert selecionar_acompanhados([triado, apto, nao_vamos], True) == ([triado], "triados")
    assert selecionar_acompanhados([apto, inapto, nao_vamos], True) == ([apto], "aptos")
    assert selecionar_acompanhados([apto, inapto], False) == ([], "nenhum")


def test_evento_dia_inteiro_sem_hora() -> None:
    evento = Evento(uid="x@radar", titulo="t", descricao="", inicio=date(2026, 12, 1))
    linhas = _linhas_logicas(gerar_ics([evento], AGORA))
    assert "DTSTART;VALUE=DATE:20261201" in linhas and "DTEND;VALUE=DATE:20261202" in linhas
    assert not any(lin.startswith("DESCRIPTION") for lin in linhas)


def test_eventos_da_agenda_sem_editais_nao_consulta() -> None:
    assert eventos_da_agenda(None, [], None, None) == []  # type: ignore[arg-type]


def test_caracteres_de_controle_viram_espaco() -> None:
    sujo = edital(objeto="Rede\x0bde\x00agua\x1f com\ttab\x7f")
    ics = gerar_ics(eventos_do_edital(sujo), AGORA)
    assert not any(c in ics for c in "\x00\x0b\x1f\x7f")
    resumo = next(lin for lin in _linhas_logicas(ics) if lin.startswith("SUMMARY:"))
    assert "Rede de agua  com\ttab " in resumo


def test_situacao_anormal() -> None:
    from radar.editais.agenda import situacao_anormal

    for anormal in ("Suspensa", "Revogada", "Anulação", "Cancelado", "Adiada", "Deserta"):
        assert situacao_anormal(anormal), anormal
    for natural in ("Divulgada no PNCP", "Encerrada", "Homologada", "Em julgamento", None):
        assert not situacao_anormal(natural), natural


def test_edital_fora_dos_abertos_sai_cancelado_sem_alarme() -> None:
    from radar.editais import EditalDetalhe

    base = edital()
    suspenso = EditalDetalhe(
        **base.__dict__,
        orgao_cnpj=None,
        situacao_nome="Suspensa",
        situacao_normalizada="outra",
        data_publicacao=None,
        data_abertura_proposta=None,
    )
    (evento,) = eventos_do_edital(suspenso)
    assert evento.cancelado and evento.alarmes == ()
    linhas = _linhas_logicas(gerar_ics([evento], AGORA))
    assert "STATUS:CANCELLED" in linhas and "BEGIN:VALARM" not in linhas
    # O mesmo UID do evento aberto: o calendário cancela em vez de duplicar.
    assert evento.uid == eventos_do_edital(base)[0].uid


def test_prazo_lido_pela_ia_sem_acerto_medido_sai_a_conferir() -> None:
    prazos: list[Any] = [{"tipo": "impugnacao", "data": "2026-11-30", "hora": "18:00"}]
    _, contido = eventos_do_edital(edital(), prazos)
    assert contido.titulo.startswith("Prazo de impugnação (a conferir): ")
    assert contido.descricao.startswith("Data lida pela IA no edital, ainda não conferida")
    _, medido = eventos_do_edital(edital(), prazos, prazos_medidos=True)
    assert medido.titulo.startswith("Prazo de impugnação: ")
    assert "lida pela IA" not in medido.descricao
