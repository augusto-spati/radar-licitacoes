import copy
import json
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from radar.analise.modelos import AnaliseEdital
from radar.comum.prazos import SITUACAO_DATA_A_CONFIRMAR
from radar.editais import (
    Criterios,
    Prioridade,
    Recorte,
    TriagemResumo,
    carregar_criterios,
    filtrar,
    gravar_triagem,
    listar_abertos,
    obter_edital,
    registrar,
)

RAIZ = Path(__file__).resolve().parent.parent.parent
AMOSTRA: dict[str, Any] = json.loads(
    (RAIZ / "tests" / "dados" / "registro_pregao.json").read_text(encoding="utf-8")
)
FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 11, 26, 12, 0, tzinfo=FUSO)

CRITERIOS = Criterios(
    linhas={
        "perdas": ["hidrometro", "vazamento"],
        "comercial": ["leitura de hidrometro", "leitura"],
        "redes": ["rede de agua"],
    },
    ufs=["SP", "PR"],
    modalidades=[6],
)


def _registro(
    numero: str,
    objeto: str,
    uf: str = "SP",
    encerramento: str | None = "2026-12-11T10:00:00",
    situacao_id: int = 1,
) -> dict[str, Any]:
    registro = copy.deepcopy(AMOSTRA)
    registro["numeroControlePNCP"] = numero
    registro["objetoCompra"] = objeto
    registro["unidadeOrgao"]["ufSigla"] = uf
    registro["dataEncerramentoProposta"] = encerramento
    registro["situacaoCompraId"] = situacao_id
    return registro


def test_termo_sem_acento_acha_texto_com_acento(sessao: Session) -> None:
    registrar(
        sessao,
        [_registro("1/2026", "Prestação de serviços de LEITURA DE HIDRÔMETROS")],
    )

    resultado = filtrar(sessao, CRITERIOS, AGORA)

    assert [r.id_na_fonte for r in resultado] == ["1/2026"]
    assert set(resultado[0].linhas) == {"comercial", "perdas"}


def test_filtra_uf(sessao: Session) -> None:
    objeto = "Manutenção de rede de água"
    registrar(sessao, [_registro("sp/2026", objeto, "SP"), _registro("ba/2026", objeto, "BA")])

    resultado = filtrar(sessao, CRITERIOS, AGORA)

    assert [r.id_na_fonte for r in resultado] == ["sp/2026"]


def test_somente_abertos(sessao: Session) -> None:
    registrar(
        sessao,
        [_registro("velho/2026", "Conserto de vazamento", encerramento="2026-11-25T10:00:00")],
    )

    assert filtrar(sessao, CRITERIOS, AGORA) == []
    assert len(filtrar(sessao, CRITERIOS, AGORA, somente_abertos=False)) == 1


def test_nao_casa_termo_solto(sessao: Session) -> None:
    registrar(sessao, [_registro("onibus/2026", "Contratação de locação de ônibus")])

    assert filtrar(sessao, CRITERIOS, AGORA) == []


def test_carregar_criterios() -> None:
    criterios = carregar_criterios(RAIZ / "config" / "filtro.toml")

    assert len(criterios.linhas) == 4
    assert criterios.ufs == ["SP", "PR", "PE", "MG", "DF"]  # DF: Caesb (29/11/2026)


def test_listar_abertos_ignora_texto_e_respeita_uf_prazo_e_limite(sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("tarde/2026", "Compra de canetas", encerramento="2026-12-20T10:00:00"),
            _registro("cedo/2026", "Conserto de vazamento", encerramento="2026-12-01T10:00:00"),
            _registro("velho/2026", "Compra de papel", encerramento="2026-11-20T10:00:00"),
            _registro("ba/2026", "Compra de lapis", "BA", encerramento="2026-12-02T10:00:00"),
        ],
    )

    resultado = listar_abertos(sessao, CRITERIOS, AGORA, limite=10)

    assert [r.id_na_fonte for r in resultado] == ["cedo/2026", "tarde/2026"]
    assert resultado[0].linhas == ["perdas"]
    assert resultado[1].linhas == []
    assert len(listar_abertos(sessao, CRITERIOS, AGORA, limite=1)) == 1


def _analise(
    sessao: Session,
    id_na_fonte: str,
    veredito: str,
    criada_em: datetime,
    modelo: str = "m",
    itens: tuple[tuple[str, str], ...] = (),
    id_: int | None = None,
    **dados_do_edital: Any,
) -> None:
    analise = AnaliseEdital(
        **dados_do_edital,
        fonte="pncp",
        id_na_fonte=id_na_fonte,
        modelo=modelo,
        versao_prompt=f"v{criada_em.isoformat()}{veredito}",
        hash_documentos="h",
        veredito=veredito,
        incompleta=False,
        exigencias={},
        comparacao={"itens": [{"campo": c, "situacao": s} for c, s in itens]},
        trechos=0,
        trechos_invalidos=0,
        achados_descartados=0,
        truncado=False,
        tokens_entrada=0,
        tokens_saida=0,
        custo_usd=Decimal("0"),
        criada_em=criada_em,
    )
    if id_ is not None:
        analise.id = id_
    sessao.add(analise)
    sessao.flush()


def _ids(sessao: Session, recorte: Recorte, **kw: Any) -> list[str]:
    return [r.id_na_fonte for r in filtrar(sessao, CRITERIOS, AGORA, recorte=recorte, **kw)]


def _fixar_visto(sessao: Session, id_na_fonte: str, quando: datetime) -> None:
    sessao.execute(
        text("UPDATE edital SET primeiro_visto_em = :q WHERE id_na_fonte = :i"),
        {"q": quando, "i": id_na_fonte},
    )


def _dia(dia: int, mes: int = 11, hora: int = 12) -> datetime:
    return datetime(2026, mes, dia, hora, 0, tzinfo=FUSO)


def test_resumo_traz_veredito_da_analise_mais_nova_do_modelo(sessao: Session) -> None:
    registrar(sessao, [_registro("a/2026", "Conserto de vazamento")])
    _analise(sessao, "a/2026", "apto", _dia(20))
    _analise(sessao, "a/2026", "inapto", _dia(25))
    _analise(sessao, "a/2026", "verificar", _dia(26), modelo="outro")

    assert filtrar(sessao, CRITERIOS, AGORA, modelo_analise="m")[0].veredito == "inapto"


def test_empate_de_criada_em_fica_com_o_maior_id(sessao: Session) -> None:
    registrar(sessao, [_registro("a/2026", "Conserto de vazamento")])
    _analise(sessao, "a/2026", "apto", _dia(25), id_=900001)
    _analise(sessao, "a/2026", "inapto", _dia(25), id_=900002)

    assert filtrar(sessao, CRITERIOS, AGORA, modelo_analise="m")[0].veredito == "inapto"


def test_motivo_verificar_e_o_campo_do_primeiro_item_verificar(sessao: Session) -> None:
    registrar(sessao, [_registro("a/2026", "Conserto de vazamento")])
    _analise(
        sessao,
        "a/2026",
        "verificar",
        _dia(25),
        itens=(
            ("capital_social_minimo", "atende"),
            ("atestados", "verificar"),
            ("documentos", "verificar"),
        ),
    )

    resumo = filtrar(sessao, CRITERIOS, AGORA, modelo_analise="m")[0]

    assert resumo.motivo_verificar == "atestados"


def test_sem_analise_ou_sem_modelo_veredito_nulo(sessao: Session) -> None:
    registrar(sessao, [_registro("a/2026", "Conserto de vazamento")])

    resumo = filtrar(sessao, CRITERIOS, AGORA, modelo_analise="m")[0]
    assert (resumo.veredito, resumo.motivo_verificar) == (None, None)
    _analise(sessao, "a/2026", "apto", _dia(25))
    resumo = filtrar(sessao, CRITERIOS, AGORA)[0]
    assert (resumo.veredito, resumo.motivo_verificar) == (None, None)


def test_encerra_em_dias_conta_dias_de_calendario_em_brasilia(sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("dia20/2026", "Conserto de vazamento", encerramento="2026-12-16T23:59:00"),
            _registro("dia21/2026", "Conserto de vazamento", encerramento="2026-12-17T00:00:00"),
        ],
    )

    assert _ids(sessao, Recorte(encerra_em_dias=20)) == ["dia20/2026"]


def test_encerra_em_dias_zero_e_so_hoje(sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("hoje/2026", "Conserto de vazamento", encerramento="2026-11-26T18:00:00"),
            _registro("amanha/2026", "Conserto de vazamento", encerramento="2026-11-27T08:00:00"),
        ],
    )

    assert _ids(sessao, Recorte(encerra_em_dias=0)) == ["hoje/2026"]


def test_novos_sao_os_vistos_ha_ate_3_dias(sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("entra/2026", "Conserto de vazamento"),
            _registro("fora/2026", "Conserto de vazamento"),
        ],
    )
    _fixar_visto(sessao, "entra/2026", AGORA - timedelta(days=3))
    _fixar_visto(sessao, "fora/2026", AGORA - timedelta(days=3, minutes=1))

    assert _ids(sessao, Recorte(novos=True)) == ["entra/2026"]


def test_vereditos_filtra_e_sem_analise_casa_nulo(sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("apto/2026", "Conserto de vazamento", encerramento="2026-12-01T10:00:00"),
            _registro("inapto/2026", "Conserto de vazamento", encerramento="2026-12-02T10:00:00"),
            _registro("nada/2026", "Conserto de vazamento", encerramento="2026-12-03T10:00:00"),
        ],
    )
    _analise(sessao, "apto/2026", "apto", _dia(25))
    _analise(sessao, "inapto/2026", "inapto", _dia(25))

    recorte = Recorte(vereditos=frozenset({"apto", "sem_analise"}))
    assert _ids(sessao, recorte, modelo_analise="m") == ["apto/2026", "nada/2026"]
    assert _ids(sessao, Recorte(vereditos=frozenset({"inapto"})), modelo_analise="m") == [
        "inapto/2026"
    ]


def test_limite_nulo_traz_todos(sessao: Session) -> None:
    registrar(sessao, [_registro(f"{i}/2026", "Conserto de vazamento") for i in range(3)])

    assert len(filtrar(sessao, CRITERIOS, AGORA, limite=None)) == 3
    assert len(filtrar(sessao, CRITERIOS, AGORA, limite=2)) == 2


def test_obter_edital_traz_veredito_e_primeiro_visto_em(sessao: Session) -> None:
    registrar(sessao, [_registro("a/2026", "Conserto de vazamento")])
    _analise(sessao, "a/2026", "apto", _dia(25))
    visto = AGORA - timedelta(days=1)
    _fixar_visto(sessao, "a/2026", visto)

    detalhe = obter_edital(sessao, "pncp", "a/2026", CRITERIOS, modelo_analise="m")

    assert detalhe is not None
    assert detalhe.veredito == "apto"
    assert detalhe.primeiro_visto_em == visto
    assert listar_abertos(sessao, CRITERIOS, AGORA, 10, modelo_analise="m")[0].veredito == "apto"


def _triar(sessao: Session, numero: str, estado: str) -> None:
    gravar_triagem(sessao, "pncp", numero, estado, None, "a@exemplo.com", AGORA)


def _tres_triagens(sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("sem/2026", "Conserto de vazamento", encerramento="2026-12-01T10:00:00"),
            _registro(
                "participar/2026", "Conserto de vazamento", encerramento="2026-12-02T10:00:00"
            ),
            _registro("nao/2026", "Conserto de vazamento", encerramento="2026-12-03T10:00:00"),
        ],
    )
    _triar(sessao, "participar/2026", "participar")
    _triar(sessao, "nao/2026", "nao_vamos")


def test_resumo_traz_a_triagem(sessao: Session) -> None:
    _tres_triagens(sessao)

    por_id = {
        r.id_na_fonte: r
        for r in filtrar(sessao, CRITERIOS, AGORA, recorte=Recorte(incluir_nao_vamos=True))
    }

    assert por_id["participar/2026"].triagem == TriagemResumo(
        "participar", None, "a@exemplo.com", AGORA
    )
    assert por_id["sem/2026"].triagem is None


def test_lista_esconde_nao_vamos_por_padrao(sessao: Session) -> None:
    _tres_triagens(sessao)

    assert _ids(sessao, Recorte()) == ["sem/2026", "participar/2026"]
    assert _ids(sessao, Recorte(incluir_nao_vamos=True)) == [
        "sem/2026",
        "participar/2026",
        "nao/2026",
    ]


def test_recorte_por_triagem_e_sem(sessao: Session) -> None:
    _tres_triagens(sessao)

    assert _ids(sessao, Recorte(triagens=frozenset({"sem"}))) == ["sem/2026"]
    assert _ids(sessao, Recorte(triagens=frozenset({"nao_vamos"}))) == ["nao/2026"]
    assert _ids(sessao, Recorte(triagens=frozenset({"sem", "participar"}))) == [
        "sem/2026",
        "participar/2026",
    ]


def test_obter_edital_e_listar_abertos_trazem_a_triagem(sessao: Session) -> None:
    _tres_triagens(sessao)

    detalhe = obter_edital(sessao, "pncp", "nao/2026", CRITERIOS)

    assert detalhe is not None
    assert detalhe.triagem is not None
    assert detalhe.triagem.estado == "nao_vamos"
    estados = {d.id_na_fonte: d.triagem for d in listar_abertos(sessao, CRITERIOS, AGORA, 10)}
    assert estados["sem/2026"] is None
    assert estados["nao/2026"] is not None


def test_prioridade_vale_antes_do_limite(sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("longe", "Conserto de vazamento", "SP", encerramento="2026-12-11T10:00:00"),
            _registro("perto", "Conserto de vazamento", "PR", encerramento="2026-11-28T10:00:00"),
        ],
    )
    p = Prioridade(ordem=("local", "prazo"), uf_sede="SP")

    assert [r.id_na_fonte for r in filtrar(sessao, CRITERIOS, AGORA, limite=1, prioridade=p)] == [
        "longe"
    ]
    assert [r.id_na_fonte for r in filtrar(sessao, CRITERIOS, AGORA, limite=1)] == ["perto"]


def test_padrao_continua_por_prazo(sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("tarde", "Conserto de vazamento", "SP", encerramento="2026-12-20T10:00:00"),
            _registro("sem", "Conserto de vazamento", "SP", encerramento=None),
            _registro("cedo", "Conserto de vazamento", "PR", encerramento="2026-11-30T10:00:00"),
            _registro("meio", "Conserto de vazamento", "SP", encerramento="2026-12-10T10:00:00"),
        ],
    )

    resultado = filtrar(sessao, CRITERIOS, AGORA, somente_abertos=False, prioridade=Prioridade())

    assert [r.id_na_fonte for r in resultado] == ["cedo", "meio", "tarde", "sem"]


def test_prazo_a_confirmar_fica_nos_abertos_por_ultimo(sessao: Session) -> None:
    # Adiado sem a data nova (DAE Jundiaí): prazo nulo e a situação original do sinal.
    registrar(
        sessao,
        [
            _registro("adiado/2026", "Conserto de vazamento", encerramento=None),
            _registro("nulo/2026", "Conserto de vazamento", encerramento=None),
            _registro("cedo/2026", "Conserto de vazamento", encerramento="2026-12-01T10:00:00"),
            _registro("fechado/2026", "Conserto de vazamento", encerramento=None),
        ],
    )
    sessao.execute(
        text(
            "UPDATE edital SET situacao_original = :sinal"
            " WHERE id_na_fonte IN ('adiado/2026', 'fechado/2026')"
        ),
        {"sinal": SITUACAO_DATA_A_CONFIRMAR},
    )
    sessao.execute(
        text(
            "UPDATE edital SET situacao_normalizada = 'encerrada'"
            " WHERE id_na_fonte = 'fechado/2026'"
        )
    )

    resultado = filtrar(sessao, CRITERIOS, AGORA)
    assert [(r.id_na_fonte, r.prazo_a_confirmar) for r in resultado] == [
        ("cedo/2026", False),
        ("adiado/2026", True),
    ]
    abertos = listar_abertos(sessao, CRITERIOS, AGORA, limite=10)
    assert [r.id_na_fonte for r in abertos] == ["cedo/2026", "adiado/2026"]
    # Sem data, nunca nas janelas de prazo (Reta final, Decidir).
    assert filtrar(sessao, CRITERIOS, AGORA, recorte=Recorte(encerra_em_dias=365)) == [
        r for r in resultado if r.id_na_fonte == "cedo/2026"
    ]


def _sem_valor_nem_municipio(numero: str, encerramento: str = "2026-12-11T10:00:00") -> Any:
    """Como a Sanepar: a fonte não traz valor estimado nem município."""
    registro = _registro(numero, "Conserto de vazamento", "PR", encerramento=encerramento)
    registro["valorTotalEstimado"] = None
    registro["unidadeOrgao"]["municipioNome"] = None
    return registro


def _por_id(sessao: Session, **kw: Any) -> dict[str, Any]:
    return {r.id_na_fonte: r for r in filtrar(sessao, CRITERIOS, AGORA, **kw)}


def test_valor_e_municipio_do_edital_so_quando_a_fonte_nao_traz(sessao: Session) -> None:
    registrar(sessao, [_sem_valor_nem_municipio("sem/2026"), _registro("com/2026", "Vazamento")])
    for numero in ("sem/2026", "com/2026"):
        _analise(
            sessao,
            numero,
            "apto",
            _dia(25),
            valor_estimado_edital=Decimal("500000"),
            municipio_edital="Ponta Grossa",
        )

    resumos = _por_id(sessao, modelo_analise="m")
    sem, com = resumos["sem/2026"], resumos["com/2026"]
    assert (sem.valor_estimado, sem.municipio) == (Decimal("500000"), "Ponta Grossa")
    assert sem.valor_do_edital and sem.municipio_do_edital and not sem.orcamento_sigiloso
    # A fonte sempre vence.
    assert (com.valor_estimado, com.municipio) == (Decimal("1369661.52"), "São Luís")
    assert not com.valor_do_edital and not com.municipio_do_edital
    # Sem modelo (o `radar analisar` monta o alvo assim): só o da fonte.
    sem_modelo = _por_id(sessao)["sem/2026"]
    assert (sem_modelo.valor_estimado, sem_modelo.municipio) == (None, None)
    assert not sem_modelo.valor_do_edital
    detalhe = obter_edital(sessao, "pncp", "sem/2026", CRITERIOS, modelo_analise="m")
    assert detalhe is not None and detalhe.valor_do_edital
    assert detalhe.valor_estimado == Decimal("500000")


def test_orcamento_sigiloso_so_sem_valor_nenhum(sessao: Session) -> None:
    registrar(sessao, [_sem_valor_nem_municipio("sig/2026"), _registro("com/2026", "Vazamento")])
    for numero in ("sig/2026", "com/2026"):
        _analise(sessao, numero, "verificar", _dia(25), orcamento_sigiloso=True)

    resumos = _por_id(sessao, modelo_analise="m")
    assert resumos["sig/2026"].orcamento_sigiloso
    assert resumos["sig/2026"].valor_estimado is None
    assert not resumos["com/2026"].orcamento_sigiloso


def test_faixa_de_valor_usa_o_valor_do_edital(sessao: Session) -> None:
    registrar(
        sessao,
        [
            _sem_valor_nem_municipio("tirado/2026", encerramento="2026-12-20T10:00:00"),
            _sem_valor_nem_municipio("nenhum/2026", encerramento="2026-11-30T10:00:00"),
        ],
    )
    _analise(sessao, "tirado/2026", "apto", _dia(25), valor_estimado_edital=Decimal("500000"))
    _analise(sessao, "nenhum/2026", "apto", _dia(25))
    p = Prioridade(ordem=("valor", "prazo"), valor_maximo_obra=Decimal("1000000"))

    ordem = [
        r.id_na_fonte for r in filtrar(sessao, CRITERIOS, AGORA, modelo_analise="m", prioridade=p)
    ]

    assert ordem == ["tirado/2026", "nenhum/2026"]


def test_valor_zero_da_fonte_vale_como_ausente(sessao: Session) -> None:
    """O PNCP manda 0 em orçamento sigiloso: nem "R$ 0,00", nem "cabe" na faixa de valor."""
    zero = _registro("zero/2026", "Conserto de vazamento", encerramento="2026-11-30T10:00:00")
    zero["valorTotalEstimado"] = 0
    sigiloso = _registro("sig/2026", "Conserto de vazamento", encerramento="2026-11-30T10:00:00")
    sigiloso["valorTotalEstimado"] = 0
    registrar(sessao, [zero, sigiloso, _registro("cabe/2026", "Conserto de vazamento")])
    _analise(sessao, "zero/2026", "apto", _dia(25), valor_estimado_edital=Decimal("3000000"))
    _analise(sessao, "sig/2026", "verificar", _dia(25), orcamento_sigiloso=True)

    resumos = _por_id(sessao, modelo_analise="m")
    assert resumos["zero/2026"].valor_estimado == Decimal("3000000")
    assert resumos["zero/2026"].valor_do_edital
    assert resumos["sig/2026"].valor_estimado is None and resumos["sig/2026"].orcamento_sigiloso
    assert _por_id(sessao)["zero/2026"].valor_estimado is None
    # Sem modelo, o 0 também não "cabe": vai para "sem valor", depois do que cabe.
    p = Prioridade(ordem=("valor", "prazo"), valor_maximo_obra=Decimal("5000000"))
    sem_modelo = [r.id_na_fonte for r in filtrar(sessao, CRITERIOS, AGORA, prioridade=p)]
    assert sem_modelo[0] == "cabe/2026"


def test_analise_mais_nova_sem_valor_apaga_o_da_anterior(sessao: Session) -> None:
    """Mesma regra do veredito: vale a análise mais nova do modelo, de qualquer versão."""
    registrar(sessao, [_sem_valor_nem_municipio("sem/2026")])
    _analise(sessao, "sem/2026", "apto", _dia(20), valor_estimado_edital=Decimal("500000"))
    assert _por_id(sessao, modelo_analise="m")["sem/2026"].valor_estimado == Decimal("500000")
    _analise(sessao, "sem/2026", "verificar", _dia(25))
    assert _por_id(sessao, modelo_analise="m")["sem/2026"].valor_estimado is None


def test_com_analise_desatualizada(sessao: Session) -> None:
    from radar.analise import com_analise_desatualizada

    registrar(sessao, [_registro(n, "Conserto de vazamento") for n in ("a", "b", "c")])
    _analise(sessao, "a", "apto", _dia(20))  # versão velha só
    _analise(sessao, "b", "apto", _dia(20))  # velha e atual
    _analise(sessao, "b", "inapto", _dia(25))
    _analise(sessao, "c", "apto", _dia(20), modelo="outro")
    atual = f"v{_dia(25).isoformat()}inapto"

    assert com_analise_desatualizada(sessao, "m", atual) == {("pncp", "a")}
