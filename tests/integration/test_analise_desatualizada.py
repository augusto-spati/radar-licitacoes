"""Análise marcada como desatualizada pela coleta: só refaz se os documentos mudaram."""

from pathlib import Path

from sqlalchemy import update
from sqlalchemy.orm import Session
from test_pipeline_analise import (
    AGORA,
    ALVO,
    MODELO,
    PDF_TEXTO,
    ProvedorFalso,
    ProvedorProibido,
    Rede,
    _dep,
)

from radar.analise import AnaliseEdital, analisar_edital, ja_analisado, versao_prompt_atual


def _marcar(sessao: Session) -> None:
    sessao.execute(update(AnaliseEdital).values(desatualizada_em=AGORA))
    sessao.commit()


def test_marcada_volta_a_ser_candidata(sessao: Session, tmp_path: Path) -> None:
    analisar_edital(sessao, ALVO, _dep(Rede({1: PDF_TEXTO}), tmp_path, ProvedorFalso()), AGORA)
    versao = versao_prompt_atual()
    assert ja_analisado(sessao, ALVO, MODELO, versao)

    _marcar(sessao)

    assert not ja_analisado(sessao, ALVO, MODELO, versao)


def test_documentos_iguais_so_tiram_a_marca_sem_ia(sessao: Session, tmp_path: Path) -> None:
    rede = Rede({1: PDF_TEXTO})
    primeira = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    criada_em = primeira.criada_em
    _marcar(sessao)

    segunda = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorProibido()), AGORA)

    assert segunda.desatualizada_em is None
    assert segunda.criada_em == criada_em
    assert ja_analisado(sessao, ALVO, MODELO, versao_prompt_atual())


def test_documento_novo_refaz_a_analise(sessao: Session, tmp_path: Path) -> None:
    primeira = analisar_edital(
        sessao, ALVO, _dep(Rede({1: PDF_TEXTO}), tmp_path, ProvedorFalso()), AGORA
    )
    hash_antes = primeira.hash_documentos
    _marcar(sessao)
    provedor = ProvedorFalso()
    rede = Rede({1: PDF_TEXTO, 2: PDF_TEXTO})

    refeita = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, provedor), AGORA)

    assert provedor.chamadas >= 1
    assert refeita.desatualizada_em is None
    assert refeita.hash_documentos != hash_antes
    # O documento 1, já extraído, sai do armazém: só o novo é baixado.
    assert [c for c in rede.caminhos if c.endswith("/1")] == []


def test_republicado_alem_dos_tres_entra_na_selecao(sessao: Session, tmp_path: Path) -> None:
    tres = {1: PDF_TEXTO, 2: PDF_TEXTO, 3: PDF_TEXTO}
    analisar_edital(sessao, ALVO, _dep(Rede(tres), tmp_path, ProvedorFalso()), AGORA)
    _marcar(sessao)
    rede = Rede({**tres, 4: PDF_TEXTO})

    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)

    assert any(c.endswith("/4") for c in rede.caminhos)
