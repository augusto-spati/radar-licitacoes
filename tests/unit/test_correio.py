"""Correio: MIME com texto, HTML e anexo; SESv2 com conteúdo Raw (Stubber, sem rede)."""

from email import message_from_bytes, policy

import boto3
import pytest
from botocore.stub import ANY, Stubber

from radar.comum import Anexo, CorreioMemoria, CorreioSES, ErroCorreio, MensagemEmail
from radar.comum.config import Config
from radar.comum.correio import montar_mime

MENSAGEM = MensagemEmail(
    remetente="remetente@exemplo.com",
    destinatario="destino@exemplo.com",
    assunto="Radar 30/11: 2 novos",
    texto="Olá, prazos",
    html="<p>Olá, prazos</p>",
    anexos=(Anexo("radar.ics", "text/calendar", b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"),),
)


def _cliente() -> object:
    return boto3.client(
        "sesv2",
        region_name="us-east-2",
        aws_access_key_id="teste",
        aws_secret_access_key="teste",
    )


def test_mime_tem_texto_html_e_anexo() -> None:
    mensagem = message_from_bytes(montar_mime(MENSAGEM), policy=policy.default)
    assert mensagem["Subject"] == "Radar 30/11: 2 novos"
    assert mensagem["To"] == "destino@exemplo.com"
    corpo = mensagem.get_body(preferencelist=("plain",))
    assert corpo is not None and "Olá, prazos" in corpo.get_content()
    html = mensagem.get_body(preferencelist=("html",))
    assert html is not None and "<p>Olá" in html.get_content()
    anexos = list(mensagem.iter_attachments())
    assert [a.get_filename() for a in anexos] == ["radar.ics"]
    assert anexos[0].get_content_type() == "text/calendar"
    assert "BEGIN:VCALENDAR" in str(anexos[0].get_content())


def test_ses_envia_raw() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stub:  # type: ignore[arg-type]
        stub.add_response(
            "send_email",
            {"MessageId": "abc-123"},
            {
                "FromEmailAddress": "remetente@exemplo.com",
                "Destination": {"ToAddresses": ["destino@exemplo.com"]},
                "Content": {"Raw": {"Data": ANY}},
            },
        )
        assert CorreioSES("us-east-2", cliente).enviar(MENSAGEM) == "abc-123"
        stub.assert_no_pending_responses()


def test_ses_recusa_vira_erro_sem_destinatario_na_mensagem() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stub:  # type: ignore[arg-type]
        stub.add_client_error("send_email", "MessageRejected", "Email address is not verified.")
        with pytest.raises(ErroCorreio) as erro:
            CorreioSES("us-east-2", cliente).enviar(MENSAGEM)
    assert "destino@exemplo.com" not in str(erro.value)


def test_correio_em_memoria() -> None:
    correio = CorreioMemoria()
    correio.enviar(MENSAGEM)
    assert correio.enviadas == [MENSAGEM]
    with pytest.raises(ErroCorreio):
        CorreioMemoria(falhar=True).enviar(MENSAGEM)


def test_destinatarios_da_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "RADAR_RESUMO_DESTINATARIOS", " A@Exemplo.com, b@exemplo.com,,a@exemplo.com "
    )
    assert Config().destinatarios_do_resumo() == ["a@exemplo.com", "b@exemplo.com"]
    monkeypatch.delenv("RADAR_RESUMO_DESTINATARIOS")
    assert Config().destinatarios_do_resumo() == []


def test_anexo_calendario_com_method_publish() -> None:
    anexo = Anexo("radar.ics", "text/calendar", b"BEGIN:VCALENDAR\r\n", (("method", "PUBLISH"),))
    mime = message_from_bytes(
        montar_mime(MensagemEmail("r@exemplo.com", "d@exemplo.com", "a", "t", anexos=(anexo,))),
        policy=policy.default,
    )
    (parte,) = list(mime.iter_attachments())
    assert parte.get_param("method") == "PUBLISH"
