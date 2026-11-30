import signal
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from pdf_minimo import pdf_com_texto
from radar.analise import extracao
from radar.analise.extracao import (
    PRAZO_MAXIMO_S,
    ErroExtracao,
    TextoExtraido,
    com_prazo,
    eh_pdf,
    extrair_paginas,
    prazo_para,
    status_do_texto,
)

DADOS = Path(__file__).resolve().parents[1] / "dados" / "ia"
PDF_TEXTO = (DADOS / "edital_texto.pdf").read_bytes()


def test_eh_pdf() -> None:
    assert eh_pdf(b"%PDF-1.7\n...")
    assert not eh_pdf(b"PK\x03\x04")
    assert not eh_pdf(b"")


def test_extrair_paginas_pdf_de_texto() -> None:
    texto = extrair_paginas((DADOS / "edital_texto.pdf").read_bytes())
    assert len(texto.paginas) == 2
    assert "capital social" in texto.paginas[0]
    assert "consórcio" in texto.paginas[1]
    assert texto.paginas_sem_texto == 0
    assert status_do_texto(texto) == "extraido"


def test_escaneado_vira_sem_texto() -> None:
    texto = extrair_paginas((DADOS / "edital_escaneado.pdf").read_bytes())
    assert len(texto.paginas) == 2
    assert texto.paginas_sem_texto == 2
    assert status_do_texto(texto) == "sem_texto"


def test_metade_sem_texto_ainda_extrai() -> None:
    metade = TextoExtraido(paginas=["a" * 300, ""], paginas_sem_texto=1)
    assert status_do_texto(metade) == "extraido"
    assert status_do_texto(TextoExtraido(paginas=[], paginas_sem_texto=0)) == "sem_texto"


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="limite por SIGALRM só em POSIX")
def test_com_prazo_interrompe_extracao_demorada() -> None:
    def demorada() -> None:
        fim = time.monotonic() + 5
        while time.monotonic() < fim:
            pass

    inicio = time.monotonic()
    with pytest.raises(ErroExtracao, match="prazo"):
        com_prazo(demorada, 0.2)
    assert time.monotonic() - inicio < 2
    assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)


def test_com_prazo_devolve_o_resultado() -> None:
    assert com_prazo(lambda: 42, 5) == 42


def test_com_prazo_fora_da_thread_principal_roda_sem_limite() -> None:
    resultado: list[int] = []
    thread = threading.Thread(target=lambda: resultado.append(com_prazo(lambda: 7, 0.01)))
    thread.start()
    thread.join()
    assert resultado == [7]


def test_extrair_paginas_arma_o_alarme_depois_do_prazo(monkeypatch: pytest.MonkeyPatch) -> None:
    prazos: list[float] = []

    def falso(funcao: Callable[[], object], prazo_s: float) -> object:
        prazos.append(prazo_s)
        return funcao()

    monkeypatch.setattr(extracao, "com_prazo", falso)
    extrair_paginas(PDF_TEXTO, prazo_s=12)
    # A abertura (prazo próprio, até PRAZO_BASE_S) e a leitura das páginas.
    assert prazos == [12, 12 + extracao.FOLGA_ALARME_S]


def test_prazo_proporcional_as_paginas_com_teto_de_600_s() -> None:
    assert PRAZO_MAXIMO_S == 600
    assert prazo_para(2) == 61
    assert prazo_para(270) == 195
    assert prazo_para(835) == 477.5
    assert prazo_para(5000) == 600
    assert prazo_para(5000, teto_s=300) == 300
    assert prazo_para(2, teto_s=10) == 10


def test_prazo_sem_valor_usa_o_proporcional_com_o_teto(monkeypatch: pytest.MonkeyPatch) -> None:
    prazos: list[float] = []

    def falso(funcao: Callable[[], object], prazo_s: float) -> object:
        prazos.append(prazo_s)
        return funcao()

    monkeypatch.setattr(extracao, "com_prazo", falso)
    extrair_paginas(PDF_TEXTO)  # 2 páginas
    extrair_paginas(PDF_TEXTO, teto_s=20)
    folga = extracao.FOLGA_ALARME_S
    base = extracao.PRAZO_BASE_S
    assert prazos == [base, prazo_para(2) + folga, 20, 20 + folga]


def _pdf(paginas: int) -> bytes:
    linha = "Qualificação técnica: atestado de capacidade técnica de obra de saneamento. "
    return pdf_com_texto([[f"página {i + 1}", linha * 3, linha * 3] for i in range(paginas)])


def _relogio_de_passos(passo: float = 1.0) -> Callable[[], float]:
    """Relógio falso: cada leitura anda `passo` segundos."""
    agora = [0.0]

    def relogio() -> float:
        agora[0] += passo
        return agora[0]

    return relogio


def test_passou_do_prazo_guarda_as_paginas_ja_lidas() -> None:
    texto = extrair_paginas(_pdf(10), prazo_s=3.5, relogio=_relogio_de_passos())
    assert len(texto.paginas) == 3
    assert texto.paginas_total == 10
    assert texto.parcial
    assert "página 3" in texto.paginas[2]
    assert status_do_texto(texto) == "parcial"


def test_lido_inteiro_nao_e_parcial() -> None:
    texto = extrair_paginas(_pdf(5), prazo_s=100, relogio=_relogio_de_passos())
    assert len(texto.paginas) == 5
    assert texto.paginas_total is None
    assert not texto.parcial
    assert status_do_texto(texto) == "extraido"


def test_nenhuma_pagina_no_prazo_e_erro() -> None:
    with pytest.raises(ErroExtracao, match="nenhuma das 4 páginas"):
        extrair_paginas(_pdf(4), prazo_s=0)


def test_parcial_com_paginas_lidas_escaneadas_e_sem_texto() -> None:
    texto = TextoExtraido(paginas=["", "", "a" * 300], paginas_sem_texto=2, paginas_total=9)
    assert texto.parcial
    assert status_do_texto(texto) == "sem_texto"


def test_pdf_grande_sintetico_cabe_no_prazo_padrao() -> None:
    # ~270 páginas como as partes do edital que estouravam os 120 s antigos no Fargate.
    inicio = time.monotonic()
    texto = extrair_paginas(_pdf(270))
    assert len(texto.paginas) == 270
    assert not texto.parcial
    assert time.monotonic() - inicio < 30


def test_pypdf_de_reserva_quando_o_pdfium_nao_abre(monkeypatch: pytest.MonkeyPatch) -> None:
    def recusa(dados: bytes) -> object:
        raise RuntimeError("pdfium recusou")

    monkeypatch.setattr(extracao, "_abrir_pdfium", recusa)
    texto = extrair_paginas(PDF_TEXTO)
    assert len(texto.paginas) == 2
    assert "capital social" in texto.paginas[0]


def test_pdfium_e_pypdf_leem_o_mesmo_texto(monkeypatch: pytest.MonkeyPatch) -> None:
    dados = _pdf(3)
    pdfium = extrair_paginas(dados)
    monkeypatch.setattr(extracao, "_abrir_pdfium", lambda dados: 1 / 0)
    pypdf = extrair_paginas(dados)
    normal = [" ".join(p.split()) for p in pdfium.paginas]
    assert normal == [" ".join(p.split()) for p in pypdf.paginas]
    assert "\r" not in "".join(pdfium.paginas)


def test_texto_fora_da_caixa_da_pagina_tambem_sai() -> None:
    # 120 linhas de 10 pt numa página de 595 pt: metade fica abaixo da margem (o pypdf lê).
    texto = extrair_paginas(pdf_com_texto([[f"linha {i} R$ 1,00" for i in range(120)]]))
    assert "linha 119 R$ 1,00" in texto.paginas[0]
    assert texto.paginas[0].count("R$") == 120


def test_pagina_que_falha_vira_vazia(monkeypatch: pytest.MonkeyPatch) -> None:
    def leitor(dados: bytes, prazo_s: float) -> object:
        def texto(indice: int) -> str:
            if indice == 1:
                raise ValueError("página ruim")
            return "a" * 300

        return extracao._Leitor(3, texto, lambda: None)

    monkeypatch.setattr(extracao, "_abrir", leitor)
    texto = extrair_paginas(b"%PDF")
    assert texto.paginas == ["a" * 300, "", "a" * 300]
    assert texto.paginas_sem_texto == 1


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="limite por SIGALRM só em POSIX")
def test_pagina_presa_fica_com_as_anteriores(monkeypatch: pytest.MonkeyPatch) -> None:
    def leitor(dados: bytes, prazo_s: float) -> object:
        def texto(indice: int) -> str:
            if indice == 2:
                fim = time.monotonic() + 5
                while time.monotonic() < fim:
                    pass
            return "a" * 300

        return extracao._Leitor(5, texto, lambda: None)

    monkeypatch.setattr(extracao, "_abrir", leitor)
    monkeypatch.setattr(extracao, "FOLGA_ALARME_S", 0.2)
    texto = extrair_paginas(b"%PDF", prazo_s=0.1)
    assert len(texto.paginas) == 2
    assert texto.paginas_total == 5
    assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="limite por SIGALRM só em POSIX")
def test_com_prazo_vence_mesmo_com_except_exception_em_laco() -> None:
    # Como o pypdf: captura Exception em volta de cada objeto e segue.
    def engole_tudo() -> None:
        fim = time.monotonic() + 5
        while time.monotonic() < fim:
            try:
                sum(range(10_000))
            except Exception:  # noqa: S112
                continue

    inicio = time.monotonic()
    with pytest.raises(ErroExtracao, match="prazo"):
        com_prazo(engole_tudo, 0.2)
    assert time.monotonic() - inicio < 2
    assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)


def test_hifenizacao_do_pdfium_volta_a_forma_do_pypdf() -> None:
    # O PDFium junta a palavra partida no fim da linha com U+FFFE ("consór\ufffecio").
    dados = pdf_com_texto(
        [["É vedada a participação de empresas reunidas em consór-", "cio, sob qualquer forma."]]
    )
    [pagina] = extrair_paginas(dados).paginas
    assert "\ufffe" not in pagina
    assert "consór-\ncio" in pagina


def test_consorcio_hifenizado_pelo_pdfium_ancora() -> None:
    from radar.analise.exigencias import Achado
    from radar.analise.normalizacao import ancorar

    dados = pdf_com_texto(
        [["É vedada a participação de empresas reunidas em consór-", "cio, sob qualquer forma."]]
    )
    [pagina] = extrair_paginas(dados).paginas
    citado = "É vedada a participação de empresas reunidas em consórcio, sob qualquer forma."
    achado = Achado(campo="consorcio", valor="vedado", numero=None, unidade="", trecho=citado)
    ancorados, descartados = ancorar([achado], pagina, 1)
    assert (len(ancorados), descartados) == (1, 0)


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="limite por SIGALRM só em POSIX")
def test_abertura_presa_do_pypdf_respeita_o_prazo(monkeypatch: pytest.MonkeyPatch) -> None:
    def recusa(dados: bytes) -> object:
        raise RuntimeError("pdfium recusou")

    def presa(dados: bytes) -> object:
        fim = time.monotonic() + 5
        while time.monotonic() < fim:
            try:
                sum(range(10_000))
            except Exception:  # noqa: S112
                continue
        raise AssertionError("não devia chegar aqui")

    monkeypatch.setattr(extracao, "_abrir_pdfium", recusa)
    monkeypatch.setattr(extracao, "_abrir_pypdf", presa)
    inicio = time.monotonic()
    with pytest.raises(ErroExtracao, match="abertura do PDF passou do prazo") as erro:
        extrair_paginas(PDF_TEXTO, teto_s=0.2)
    assert time.monotonic() - inicio < 2
    # Não é a mensagem da extração antiga (que dispara a retentativa).
    assert not str(erro.value).startswith("extração passou do prazo")
    assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)
