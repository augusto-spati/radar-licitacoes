"""Extração das exigências em trechos: um pedido por trecho, ancoragem e junção no fim."""

import copy
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from importlib import resources
from typing import Any

from pydantic import ValidationError

from radar.analise.exigencias import Achado, Exigencias, RespostaExtracao, esquema_resposta
from radar.analise.normalizacao import (
    AchadoAncorado,
    Sinal,
    ancorar,
    juntar,
    sem_paginas,
    sinais_do_texto,
)
from radar.analise.provedor import ConfigIA, ErroProvedor, Pedido, Provedor
from radar.analise.trechos import Trecho, dividir

logger = logging.getLogger(__name__)

SISTEMA: str = (
    resources.files("radar.analise").joinpath("prompts/extracao.md").read_text(encoding="utf-8")
)


# Extração dividida (`[extracao_dividida]` de config/ia.toml, só nos evals por enquanto): o
# mesmo prompt com este aviso no fim e o esquema com `campo` restrito ao grupo.
AVISO_GRUPO = (
    "\n\nNesta chamada, devolva só achados destes campos: {campos}. Os outros campos são "
    "extraídos em outra chamada: ignore-os."
)
LeitorAchados = Callable[[str], list[Achado]]


def ler_achados(texto: str) -> list[Achado]:
    """A resposta da extração (`{"achados": [...]}`) validada; ValidationError se não serve."""
    return RespostaExtracao.model_validate_json(texto).achados


@dataclass(frozen=True)
class Chamada:
    """Um pedido por trecho: o prompt, o esquema e quais campos valem na resposta."""

    sistema: str
    esquema: dict[str, Any]
    campos: frozenset[str] | None = None  # None: todos


def esquema_do_grupo(esquema: dict[str, Any], campos: tuple[str, ...]) -> dict[str, Any]:
    """O esquema da extração com o `enum` de `campo` restrito a `campos`."""
    restrito = copy.deepcopy(esquema)
    achado = restrito["properties"]["achados"]["items"]
    achado["properties"]["campo"]["enum"] = list(campos)
    return restrito


def chamadas_divididas(
    grupos: Mapping[str, tuple[str, ...]],
    sistema: str = "",
    esquema: dict[str, Any] | None = None,
) -> list[Chamada]:
    """Uma chamada por grupo de campos, na ordem do config."""
    base = esquema if esquema is not None else esquema_resposta()
    texto = sistema or SISTEMA
    return [
        Chamada(
            sistema=texto + AVISO_GRUPO.format(campos=", ".join(f"`{c}`" for c in campos)),
            esquema=esquema_do_grupo(base, campos),
            campos=frozenset(campos),
        )
        for campos in grupos.values()
    ]


def delimitar(texto: str, tag: str = "edital") -> str:
    """O texto entre `<tag>` e `</tag>`. Qualquer fechamento dentro do texto (`</EDITAL >`,
    `< / edital>`) é neutralizado, sem diferenciar caixa nem espaços."""
    fechamento = re.compile(rf"<\s*/\s*{re.escape(tag)}\s*>", re.IGNORECASE)
    return f"<{tag}>\n{fechamento.sub(f'[/{tag}]', texto)}\n</{tag}>"


@dataclass(frozen=True)
class Extracao:
    exigencias: Exigencias
    trechos: int
    trechos_invalidos: int
    achados_descartados: int
    truncado: bool
    tokens_entrada: int
    tokens_saida: int
    # Dos `trechos_invalidos`, os que são só de documento informativo (minuta do contrato).
    invalidos_informativos: int = 0
    # O corte em `max_trechos` só deixou de fora páginas de documento informativo.
    truncado_so_informativo: bool = False

    @property
    def incompleta(self) -> bool:
        """Faltou ler parte do que entra no veredito. A minuta do contrato só alimenta a
        ficha de risco: trecho dela inválido ou cortado não tira o `apto` de ninguém."""
        invalidos = self.trechos_invalidos - self.invalidos_informativos
        return invalidos > 0 or (self.truncado and not self.truncado_so_informativo)

    @property
    def ficha_incompleta(self) -> bool:
        """Faltou ler parte da minuta: a ficha de risco e caixa pode estar incompleta."""
        return self.invalidos_informativos > 0 or (self.truncado and self.truncado_so_informativo)


def _so_informativo(
    trecho: Trecho, informativas: frozenset[int], anterior: Trecho | None = None
) -> bool:
    """O trecho só traz páginas de documento informativo. A primeira página só fica de fora da
    conta quando é a de sobreposição: a última do trecho `anterior`, que tinha mais de uma
    página e por isso já a enviou inteira."""
    if not informativas or trecho.pagina_final not in informativas:
        return False
    sobreposta = (
        anterior is not None
        and anterior.pagina_final == trecho.pagina_inicial
        and anterior.pagina_inicial < anterior.pagina_final
        and trecho.pagina_final > trecho.pagina_inicial
    )
    primeira = trecho.pagina_inicial + 1 if sobreposta else trecho.pagina_inicial
    return all(pagina in informativas for pagina in range(primeira, trecho.pagina_final + 1))


def _plano(texto: str) -> str:
    return " ".join(texto.split()).casefold()


def _marcar_comunicado(
    ancorado: AchadoAncorado, trecho: Trecho, de_comunicado: frozenset[int], anterior: str = ""
) -> AchadoAncorado:
    """Achado ancorado em página de comunicado fica marcado (achado comum, que nunca substitui
    nem decide sozinho). Se o mesmo texto também está no edital dentro do trecho (a resposta
    que repete a cláusula), a âncora só parou na primeira ocorrência: o achado é ancorado de
    novo só nas páginas do edital, com todas as guardas de `ancorar` (o "não" antes do trecho,
    regra de consorciada, lastro do número). Se não sobrevive lá, continua de comunicado: "será
    permitida a participação em consórcio" da pergunta não vira achado do edital que diz "Não
    será permitida..."."""
    if ancorado.pagina not in de_comunicado:
        return ancorado
    so_edital = sem_paginas(trecho.texto, trecho.pagina_inicial, de_comunicado)
    no_edital, _ = ancorar([ancorado.achado], so_edital, trecho.pagina_inicial, anterior)
    if no_edital and no_edital[0].pagina not in de_comunicado:
        novo = no_edital[0]
        # Só vale o encaixe literal: o quase literal casaria "igual ou superior a 1,00" do
        # comunicado com "igual ou superior a 1,50" do edital e o achado mudaria de dono.
        if (
            _plano(ancorado.achado.trecho) in _plano(novo.achado.trecho)
            and novo.achado.numero == ancorado.achado.numero
            and novo.numero_sem_lastro == ancorado.numero_sem_lastro
        ):
            return novo
    return replace(ancorado, comunicado=True)


def extrair_exigencias(
    paginas: list[str],
    provedor: Provedor,
    modelo: str,
    config: ConfigIA,
    valor_estimado: Decimal | None,
    paginas_de_retificacao: frozenset[int] = frozenset(),
    paginas_informativas: frozenset[int] = frozenset(),
    chamadas: list[Chamada] | None = None,
    leitor: LeitorAchados = ler_achados,
) -> Extracao:
    """Divide, pede cada trecho, valida, ancora e junta. `TetoAtingido` e `RespostaAusente`
    propagam; resposta que não valida ou cortada em `max_tokens` conta em `trechos_invalidos`,
    sem nova tentativa.

    `paginas_de_retificacao`: as páginas (do texto juntado) de comunicado, errata ou resposta
    da Sanepar. O que sai delas é achado comum e nunca substitui o do edital: se diverge, o
    campo dá `verificar` com os dois valores; se só consta delas, não promove a `atende`.
    `paginas_informativas`: as da minuta do contrato, que não deixam a análise incompleta. Os
    sinais que o código lê direto do texto (`sinais_do_texto`) entram mesmo quando a resposta
    do trecho não serve.

    `chamadas`: os pedidos de cada trecho (padrão: um, com o prompt e o esquema da produção).
    Nos evals: o prompt "professor" do gabarito de referência ou a extração dividida (uma
    chamada por grupo de campos; se alguma falhar, o trecho conta como inválido e os achados
    das outras valem). `leitor`: como a resposta vira achados."""
    todos = dividir(paginas, config.caracteres_por_trecho)
    trechos = todos[: config.max_trechos]
    truncado = len(todos) > len(trechos)
    so_informativo = truncado and all(
        _so_informativo(todos[i], paginas_informativas, todos[i - 1])
        for i in range(len(trechos), len(todos))
    )
    pedidos = chamadas or [Chamada(sistema=SISTEMA, esquema=esquema_resposta())]
    ancorados: list[AchadoAncorado] = []
    sinais: list[Sinal] = []
    invalidos = informativos = descartados = entrada = saida = 0
    for indice, trecho in enumerate(trechos, start=1):
        # Sinal em página de comunicado não conta: pode ser a pergunta de um licitante.
        sinais.extend(
            s
            for s in sinais_do_texto(trecho.texto, trecho.pagina_inicial)
            if s.pagina not in paginas_de_retificacao
        )
        informativo = _so_informativo(
            trecho, paginas_informativas, trechos[indice - 2] if indice > 1 else None
        )
        achados: list[Achado] = []
        falhou = False
        for chamada in pedidos:
            try:
                resposta = provedor.gerar(
                    Pedido(
                        modelo=modelo,
                        sistema=chamada.sistema,
                        texto=delimitar(trecho.texto),
                        esquema=chamada.esquema,
                        max_tokens=config.max_tokens,
                        # Resposta cortada pode validar com menos achados (os do fim do trecho
                        # somem): recusada, o trecho conta como inválido e a análise, incompleta.
                        recusar_truncada=True,
                    )
                )
            except ErroProvedor as erro:
                falhou = True
                if erro.resposta is not None:
                    entrada += erro.resposta.tokens_entrada
                    saida += erro.resposta.tokens_saida
                logger.warning(
                    "trecho_invalido", extra={"trecho": indice, "erro_provedor": str(erro)}
                )
                continue
            entrada += resposta.tokens_entrada
            saida += resposta.tokens_saida
            try:
                lidos = leitor(resposta.texto)
            except ValidationError as erro:
                falhou = True
                logger.warning(
                    "trecho_invalido",
                    # Sem o texto da resposta: o log group é o do coletor, e um "resultado:"
                    # vindo do modelo calaria o alarme "coletor não rodou".
                    extra={
                        "trecho": indice,
                        "erros": erro.error_count(),
                        "tamanho": len(resposta.texto),
                    },
                )
                continue
            if chamada.campos is not None:
                fora = [a for a in lidos if a.campo not in chamada.campos]
                descartados += len(fora)
                lidos = [a for a in lidos if a.campo in chamada.campos]
            achados.extend(lidos)
        if falhou:
            invalidos += 1
            informativos += informativo
            if len(pedidos) == 1:
                continue
        # O texto antes do pedaço entra só na janela das guardas do atestado (o título do
        # quadro que ficou no pedaço anterior): não vai ao modelo nem à chave do cache.
        anterior = trecho.antes
        bons, perdidos = ancorar(achados, trecho.texto, trecho.pagina_inicial, anterior)
        ancorados.extend(
            _marcar_comunicado(a, trecho, paginas_de_retificacao, anterior) for a in bons
        )
        descartados += perdidos
    exigencias, fora_do_vocabulario = juntar(ancorados, valor_estimado, sinais)
    return Extracao(
        exigencias=exigencias,
        trechos=len(trechos),
        trechos_invalidos=invalidos,
        achados_descartados=descartados + fora_do_vocabulario,
        truncado=truncado,
        tokens_entrada=entrada,
        tokens_saida=saida,
        invalidos_informativos=informativos,
        truncado_so_informativo=so_informativo,
    )
