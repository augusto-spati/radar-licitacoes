"""Envio de e-mail: pelo SES (SESv2, conteúdo `Raw` para aceitar anexo) ou em memória (testes).

`boto3` é importado só no `CorreioSES` sem cliente: importar este módulo não toca a AWS. A conta
SES fica no sandbox (o mesmo SES do login, `infra/prod/auth.tf`): remetente e destinatário
precisam ser identidades verificadas.
"""

from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Any, Protocol


@dataclass(frozen=True)
class Anexo:
    nome: str
    # "text/calendar", "application/pdf"...
    tipo: str
    conteudo: bytes
    # Parâmetros do Content-Type (`text/calendar; method=PUBLISH`, RFC 6047).
    parametros: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class MensagemEmail:
    remetente: str
    destinatario: str
    assunto: str
    texto: str
    html: str | None = None
    anexos: tuple[Anexo, ...] = field(default_factory=tuple)


class ErroCorreio(RuntimeError):
    """O envio falhou (a mensagem não leva o corpo nem o destinatário)."""


class Correio(Protocol):
    def enviar(self, mensagem: MensagemEmail) -> str:
        """Envia e devolve o id da mensagem; `ErroCorreio` se falhar."""
        ...


def montar_mime(mensagem: MensagemEmail) -> bytes:
    """MIME multipart: texto puro, HTML alternativo (se houver) e os anexos."""
    mime = EmailMessage()
    mime["From"] = mensagem.remetente
    mime["To"] = mensagem.destinatario
    mime["Subject"] = mensagem.assunto
    mime["Date"] = formatdate(localtime=False)
    mime["Message-ID"] = make_msgid(domain="radar-licitacoes")
    mime.set_content(mensagem.texto, subtype="plain", charset="utf-8")
    if mensagem.html is not None:
        mime.add_alternative(mensagem.html, subtype="html", charset="utf-8")
    for anexo in mensagem.anexos:
        principal, _, secundario = anexo.tipo.partition("/")
        mime.add_attachment(
            anexo.conteudo,
            maintype=principal,
            subtype=secundario,
            filename=anexo.nome,
            params=dict(anexo.parametros),
        )
    return mime.as_bytes()


class CorreioSES:
    """SESv2 `send_email` com conteúdo `Raw` (o único que aceita anexo)."""

    def __init__(self, regiao: str, cliente: Any | None = None) -> None:
        if cliente is None:
            import boto3  # type: ignore[import-untyped]

            cliente = boto3.client("sesv2", region_name=regiao)
        self._cliente: Any = cliente

    def enviar(self, mensagem: MensagemEmail) -> str:
        try:
            resposta = self._cliente.send_email(
                FromEmailAddress=mensagem.remetente,
                Destination={"ToAddresses": [mensagem.destinatario]},
                Content={"Raw": {"Data": montar_mime(mensagem)}},
            )
        except Exception as erro:
            raise ErroCorreio(f"SES recusou o envio: {type(erro).__name__}") from erro
        return str(resposta.get("MessageId", ""))


class CorreioMemoria:
    """Guarda as mensagens em `enviadas`; com `falhar=True`, todo envio levanta `ErroCorreio`."""

    def __init__(self, falhar: bool = False) -> None:
        self.enviadas: list[MensagemEmail] = []
        self.falhar = falhar

    def enviar(self, mensagem: MensagemEmail) -> str:
        if self.falhar:
            raise ErroCorreio("falha simulada")
        self.enviadas.append(mensagem)
        return f"memoria-{len(self.enviadas)}"
