"""Do pedido ao veredito com um provedor falso: os campos novos saem com trecho literal e
página, a ficha de risco não entra na comparação e o Bedrock não é chamado."""

import json
from decimal import Decimal
from functools import partial

from radar.analise.comparacao import comparar as _comparar
from radar.analise.extrator import SISTEMA, extrair_exigencias
from radar.analise.medicao import TODOS
from radar.analise.perfil import IndicesPerfil, Perfil
from radar.analise.provedor import ConfigIA, Pedido, PrecoModelo, Resposta

# Estes testes medem a regra de cada campo; a contenção dos campos sem acerto medido tem
# teste próprio (test_contencao_campos_ia.py).
comparar = partial(_comparar, medidos=TODOS)

MODELO = "amazon.nova-lite-v1:0"
CONFIG = ConfigIA(
    regiao="us-east-2",
    modelo_padrao=MODELO,
    teto_mensal_usd=Decimal("2"),
    max_editais_por_rodada=10,
    caracteres_por_trecho=30000,
    max_trechos=34,
    max_tokens=4096,
    modelos={
        MODELO: PrecoModelo(
            modo_saida="ferramenta",
            entrada_usd_mtok=Decimal("0.06"),
            saida_usd_mtok=Decimal("0.24"),
        )
    },
)

EG = "22.3.2. Endividamento Geral (EG) menor ou igual a 0,50."
SUB = "18.1. É vedada a subcontratação do objeto."
PAGAMENTO = "9.1. O pagamento será efetuado em até 30 (trinta) dias após a medição mensal."
SESSAO = "2.1. A sessão pública será aberta em 10/12/2026 às 09:00."
PAGINAS = [f"Edital de exemplo.\n{SESSAO}\n{EG}", f"Minuta do contrato.\n{SUB}\n{PAGAMENTO}"]


class ProvedorFalso:
    def __init__(self) -> None:
        self.pedidos: list[Pedido] = []

    def gerar(self, pedido: Pedido) -> Resposta:
        self.pedidos.append(pedido)
        achados = [
            ("indice_contabil", "eg", 0.5, "<=", EG),
            ("subcontratacao", "vedada", None, "", SUB),
            ("pagamento", "medição mensal", 30, "dias", PAGAMENTO),
            ("prazo_processo", "sessao", None, "", SESSAO),
            # Sem lastro: o trecho não existe no edital.
            ("penalidade", "multa de 20%", 20, "%", "Multa de 20% sobre o valor do contrato."),
        ]
        texto = json.dumps(
            {
                "achados": [
                    {"campo": c, "valor": v, "numero": n, "unidade": u, "trecho": t}
                    for c, v, n, u, t in achados
                ]
            }
        )
        return Resposta(texto=texto, tokens_entrada=100, tokens_saida=10, latencia_ms=1)


def _perfil(eg: str | None) -> Perfil:
    return Perfil(
        porte="demais",
        garantia_maxima_percentual=Decimal("5"),
        faz_visita_tecnica=True,
        depende_de_consorcio=False,
        documentos=[],
        indices_contabeis=IndicesPerfil(eg=None if eg is None else Decimal(eg)),
        subcontratacao_percentual=Decimal("0"),
    )


def test_campos_novos_do_pedido_ao_veredito() -> None:
    provedor = ProvedorFalso()
    extracao = extrair_exigencias(PAGINAS, provedor, MODELO, CONFIG, None)
    assert len(provedor.pedidos) == 1 and provedor.pedidos[0].sistema == SISTEMA
    e = extracao.exigencias
    assert extracao.achados_descartados == 1
    (eg,) = e.indices_contabeis
    assert (eg.indice, eg.operador, eg.numero, eg.trecho, eg.pagina) == (
        "eg", "<=", Decimal("0.5"), EG, 1,
    )  # fmt: skip
    assert e.subcontratacao is not None and e.subcontratacao.pagina == 2
    assert [(r.campo, r.numero, r.pagina) for r in e.riscos] == [("pagamento", Decimal("30"), 2)]
    (sessao,) = e.prazos_processo
    assert (sessao.data.isoformat() if sessao.data else None, sessao.hora) == (
        "2026-12-10",
        "09:00",
    )

    apto = comparar(e, _perfil("0.42"), extracao.incompleta)
    assert [i.campo for i in apto.itens] == ["indice_eg", "subcontratacao"]
    assert apto.veredito == "apto"
    assert comparar(e, _perfil("0.80"), extracao.incompleta).veredito == "inapto"
    assert comparar(e, _perfil(None), extracao.incompleta).veredito == "verificar"


def test_prompt_descreve_todos_os_campos_novos() -> None:
    for campo in (
        "subcontratacao",
        "qualificacao_pessoal",
        "indice_contabil",
        "pagamento",
        "penalidade",
        "mobilizacao",
        "exigencia_operacional",
        "reajuste",
        "criterio_julgamento",
        "modo_disputa",
        "prazo_processo",
        "bdi_referencia",
    ):
        assert f"| `{campo}` |" in SISTEMA
