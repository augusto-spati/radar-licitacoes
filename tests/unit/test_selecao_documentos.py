"""Seleção dos documentos para a análise: os mais novos e, na reanálise, o documento novo."""

from radar.analise.arquivos_pncp import ArquivoPNCP, escolher_documentos
from radar.analise.arquivos_sanepar import arquivos_sanepar


def _arquivo(seq: int, tipo: str = "Edital", titulo: str = "") -> ArquivoPNCP:
    return ArquivoPNCP(seq, titulo or f"doc{seq}.pdf", tipo, f"https://pncp.gov.br/a/{seq}")


def test_com_mais_de_tres_ficam_os_primeiros_e_na_reanalise_o_novo_entra() -> None:
    arquivos = [_arquivo(s) for s in (1, 2, 3, 4)]
    assert [a.sequencial for a in escolher_documentos(arquivos)] == [1, 2, 3]
    assert [a.sequencial for a in escolher_documentos(arquivos, depois_de=3)] == [1, 2, 4]


def test_errata_so_entra_na_reanalise_com_documento_novo() -> None:
    arquivos = [_arquivo(1), _arquivo(2, "Termo de Referência"), _arquivo(5, "Outros", "Errata 01")]
    assert [a.sequencial for a in escolher_documentos(arquivos)] == [1, 2]
    assert [a.sequencial for a in escolher_documentos(arquivos, depois_de=2)] == [1, 2, 5]


def test_documento_novo_tem_prioridade_sobre_os_antigos() -> None:
    arquivos = [*(_arquivo(s) for s in (1, 2, 3)), _arquivo(9, "Outros", "Resposta ao pedido")]
    assert [a.sequencial for a in escolher_documentos(arquivos, depois_de=3)] == [1, 3, 9]


def _bruto(*anexos: tuple[str, str]) -> dict[str, object]:
    return {"detalhe": {"anexos": [{"nome": n, "id": i} for n, i in anexos]}}


def test_sanepar_republicado_entra_na_reanalise() -> None:
    bruto = _bruto(
        ("Edital.pdf", "100"),
        ("Termo de Referência.pdf", "101"),
        ("Edital - anexo II.pdf", "102"),
        ("Edital republicado.pdf", "150"),
    )
    assert [a.sequencial for a in arquivos_sanepar(bruto)] == [100, 101, 102]
    assert [a.sequencial for a in arquivos_sanepar(bruto, depois_de=102)] == [100, 101, 150]


def test_sanepar_errata_entra_sempre_na_vaga_de_comunicado() -> None:
    """Com os comunicados da correcoes-auditoria, a errata da Sanepar não espera a reanálise:
    entra sempre, antes do edital e da mais nova para a mais antiga, com ou sem `depois_de`."""
    bruto = _bruto(("Edital.pdf", "100"), ("Errata 01.pdf", "120"), ("Errata antiga.pdf", "90"))
    assert [a.sequencial for a in arquivos_sanepar(bruto)] == [120, 90, 100]
    assert [a.sequencial for a in arquivos_sanepar(bruto, depois_de=100)] == [120, 90, 100]


def test_pncp_alteracoes_novas_nao_tiram_o_edital() -> None:
    arquivos = [
        _arquivo(1),
        _arquivo(2, "Termo de Referência"),
        _arquivo(3),
        _arquivo(7, "Outros", "Esclarecimento 01"),
        _arquivo(8, "Outros", "Resposta ao pedido"),
        _arquivo(9, "Outros", "Errata 01"),
    ]
    # Uma vaga para o edital mais novo; as outras para as alterações, das mais novas.
    assert [a.sequencial for a in escolher_documentos(arquivos, depois_de=3)] == [3, 8, 9]


def test_sanepar_republicado_entra_mesmo_com_tres_alteracoes_novas() -> None:
    bruto = _bruto(
        ("Edital.pdf", "100"),
        ("Termo de Referência.pdf", "101"),
        ("Esclarecimento 01.pdf", "110"),
        ("Resposta 01.pdf", "111"),
        ("Esclarecimento 02.pdf", "112"),
        ("Edital republicado.pdf", "150"),
    )
    # A resposta (ato da Sanepar) vai na vaga de comunicado; o esclarecimento solto é a petição
    # do licitante e fica fora. As 3 vagas de edital: o republicado e os dois originais.
    assert [a.sequencial for a in arquivos_sanepar(bruto, depois_de=101)] == [111, 100, 101, 150]
    # Sem `depois_de` dá o mesmo: 100, 101 e 150 são os únicos editais e cabem nas 3 vagas.
    assert [a.sequencial for a in arquivos_sanepar(bruto)] == [111, 100, 101, 150]
