"""Aplicação FastAPI sob /api: leitura dos editais e escrita só da triagem."""

import logging
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

from radar.analise import (
    Catalogo,
    CatalogoInvalido,
    ResumoDoPerfil,
    carregar_catalogo,
    carregar_config_ia,
    ler_perfil_resumo,
    obter_analise,
)
from radar.api.contestaveis import ContestaveisOut, contestaveis_out
from radar.api.identidade import Identidade, identidade_do_evento
from radar.api.modelos import (
    AnaliseOut,
    Criterio,
    EditalDetalheOut,
    FiltroTriagem,
    FiltroVeredito,
    HistoricoOut,
    ListaOut,
    OrdenarLista,
    PainelOut,
    PrecosOut,
    PreferenciasIn,
    PreferenciasOut,
    StatusOut,
    TriagemIn,
    TriagemOut,
    analise_out,
    detalhe_out,
    historico_out,
    iso_com_fuso,
    painel_out,
    precos_out,
    resumo_out,
    triagem_out,
)
from radar.coleta import falhas_de_coleta, ultima_atualizacao
from radar.comum import criar_engine, fabrica_sessao, obter_config
from radar.editais import (
    Aderencia,
    CacheDescontos,
    EditalResumo,
    Fonte,
    Parametros,
    Prioridade,
    Recorte,
    aderencias,
    apagar_triagem,
    carregar_criterios,
    carregar_parametros,
    criterios_disponiveis,
    filtrar,
    gravar_prioridade,
    gravar_triagem,
    historico_do_edital,
    ler_config_aderencia,
    ler_prioridade,
    obter_edital,
    ordenar_por_aderencia,
    resolver_prioridade,
    separar_id_publico,
    separar_painel,
)
from radar.precos import referencias

FUSO = ZoneInfo("America/Sao_Paulo")
# Com `ordenar=aderencia`, quantos editais (na ordem da prioridade) entram na conta da nota.
TETO_ORDENAR_ENCAIXE = 1000
logger = logging.getLogger(__name__)


def _agora() -> datetime:
    return datetime.now(FUSO)


def _considerar_veredito(resumo: ResumoDoPerfil | None) -> bool:
    return resumo is not None and not resumo.exemplo


def prioridade_da_requisicao(
    resumo: ResumoDoPerfil | None, ordem: list[Criterio] | None
) -> Prioridade:
    """A prioridade de `ordem=` com os valores do perfil; critério inválido é 422."""
    try:
        return resolver_prioridade(
            None if ordem is None else [c.value for c in ordem],
            considerar_veredito=_considerar_veredito(resumo),
            uf_sede=None if resumo is None else resumo.uf_sede,
            valor_maximo_obra=None if resumo is None else resumo.valor_maximo_obra,
        )
    except ValueError as erro:
        raise HTTPException(status_code=422, detail=str(erro)) from erro


def _preferencias_out(
    prioridade: tuple[str, ...], resumo: ResumoDoPerfil | None
) -> PreferenciasOut:
    disponiveis = criterios_disponiveis(
        _considerar_veredito(resumo),
        None if resumo is None else resumo.uf_sede,
        None if resumo is None else resumo.valor_maximo_obra,
    )
    return PreferenciasOut(
        prioridade=[Criterio(c) for c in prioridade],
        disponiveis=[Criterio(c) for c in disponiveis],
    )


def _config_aderencia(caminho: Path) -> dict[str, Any] | None:
    """config/aderencia.toml; ausente ou quebrado, a API segue sem a nota (só loga)."""
    try:
        return ler_config_aderencia(caminho)
    except FileNotFoundError:
        logger.warning("config_aderencia_ausente", extra={"caminho": str(caminho)})
    except (tomllib.TOMLDecodeError, TypeError, ValueError) as erro:
        logger.error(
            "config_aderencia_invalida", extra={"caminho": str(caminho), "erro": repr(erro)}
        )
    return None


def _parametros(
    config_aderencia: dict[str, Any] | None, resumo: ResumoDoPerfil | None
) -> Parametros | None:
    """Config padrão com o bloco do perfil gravado; parâmetro inválido = sem nota (loga)."""
    if config_aderencia is None:
        return None
    try:
        return carregar_parametros(config_aderencia, None if resumo is None else resumo.aderencia)
    except (KeyError, TypeError, ValueError) as erro:
        logger.error("parametros_aderencia_invalidos", extra={"erro": repr(erro)})
        return None


def criar_app(
    fabrica: Callable[[], Session] | None = None,
    config_filtro: Path | None = None,
    relogio: Callable[[], datetime] | None = None,
    identidade_fixa: Identidade | None = None,
) -> FastAPI:
    """`fabrica` devolve uma Session, usada como context manager (uma por requisição).

    Sem `config_filtro`, usa `RADAR_CONFIG_FILTRO` (padrão: config/filtro.toml da raiz).
    `identidade_fixa` é quem escreve quando não há claims do JWT (só o `radar api` local);
    com `RADAR_EXIGIR_IDENTIDADE=true` ela é ignorada e escrita sem claims é 401.
    """
    config = obter_config()
    fabrica = fabrica or fabrica_sessao(criar_engine(config))
    relogio = relogio or _agora
    arquivo_filtro = config_filtro or config.config_filtro
    criterios = carregar_criterios(arquivo_filtro)
    config_aderencia = _config_aderencia(
        config.config_aderencia or arquivo_filtro.parent / "aderencia.toml"
    )
    # Sem config/ia.toml (ex.: Lambda sem RADAR_CONFIG_IA), só a rota da análise fica fora.
    try:
        modelo_padrao: str | None = carregar_config_ia(config.config_ia).modelo_padrao
    except FileNotFoundError:
        logger.warning("config_ia_ausente", extra={"caminho": str(config.config_ia)})
        modelo_padrao = None
    except (tomllib.TOMLDecodeError, KeyError, TypeError, ValueError, ArithmeticError) as erro:
        # ia.toml quebrado não derruba a API inteira: só a rota da análise fica fora.
        logger.error(
            "config_ia_invalida", extra={"caminho": str(config.config_ia), "erro": repr(erro)}
        )
        modelo_padrao = None
    # Catálogo dos pontos contestáveis ausente ou quebrado: só a rota dele fica fora.
    caminho_catalogo = config.config_contestaveis or (
        config.config_filtro.parent / "catalogo_contestaveis.toml"
    )
    catalogo: Catalogo | None
    try:
        catalogo = carregar_catalogo(caminho_catalogo)
    except FileNotFoundError:
        logger.warning("catalogo_contestaveis_ausente", extra={"caminho": str(caminho_catalogo)})
        catalogo = None
    except (tomllib.TOMLDecodeError, CatalogoInvalido, ValueError) as erro:
        logger.error(
            "catalogo_contestaveis_invalido",
            extra={"caminho": str(caminho_catalogo), "erro": repr(erro)},
        )
        catalogo = None
    # `linha` e `uf` são enums dos critérios carregados: o OpenAPI (e o api.d.ts do
    # front) carrega as uniões `Linha` e `UF`, e valor fora delas é 422 da validação.
    # Para o mypy são strings (StrEnum é str); o tipo real só existe em tempo de execução.
    if TYPE_CHECKING:
        type Linha = str
        type UF = str
    else:
        Linha = StrEnum("Linha", {nome: nome for nome in criterios.linhas})
        UF = StrEnum("UF", {uf: uf for uf in criterios.ufs})
    app = FastAPI(title="Radar de licitações", docs_url=None, redoc_url=None)

    def sessao_da_requisicao() -> Iterator[Session]:
        with fabrica() as sessao:
            yield sessao

    SessaoDep = Annotated[Session, Depends(sessao_da_requisicao)]

    cache_descontos = CacheDescontos()

    def notas(
        sessao: Session, editais: list[EditalResumo], resumo: ResumoDoPerfil | None
    ) -> dict[tuple[str, str], Aderencia]:
        if resumo is not None and not resumo.aderencia_disponivel:
            return {}  # banco sem a migração 0029: sem nota (o log saiu na leitura do resumo)
        parametros = _parametros(config_aderencia, resumo)
        if parametros is None or not editais:
            return {}
        return aderencias(
            sessao,
            editais,
            criterios,
            relogio(),
            parametros,
            modelo_analise=modelo_padrao,
            considerar_veredito=_considerar_veredito(resumo),
            cache=cache_descontos,
        )

    def identidade_da_requisicao(request: Request) -> Identidade:
        """Só das claims validadas pelo API Gateway (o Mangum põe o evento no scope)."""
        identidade = identidade_do_evento(request.scope.get("aws.event"))
        if identidade is not None:
            return identidade
        if identidade_fixa is not None and not config.exigir_identidade:
            return identidade_fixa
        raise HTTPException(status_code=401, detail="identidade ausente")

    IdentidadeDep = Annotated[Identidade, Depends(identidade_da_requisicao)]

    @app.get("/api/status")
    def status(sessao: SessaoDep) -> StatusOut:
        return StatusOut(atualizado_em=iso_com_fuso(ultima_atualizacao(sessao)))

    @app.get("/api/editais")
    def listar(
        sessao: SessaoDep,
        linha: Linha | None = None,
        uf: Annotated[list[UF] | None, Query()] = None,
        todos: bool = False,
        limite: Annotated[int, Query(ge=1, le=500)] = 200,
        encerra_em_dias: Annotated[int | None, Query(ge=0, le=365)] = None,
        novos: bool = False,
        veredito: Annotated[list[FiltroVeredito] | None, Query()] = None,
        triagem: Annotated[list[FiltroTriagem] | None, Query()] = None,
        nao_vamos: bool = False,
        ordem: Annotated[list[Criterio] | None, Query()] = None,
        ordenar: OrdenarLista = OrdenarLista.prioridade,
    ) -> ListaOut:
        """Sem `triagem`, esconde "Não vamos" (`nao_vamos=true` traz de volta).

        `ordem` (repetível) é a prioridade, aplicada antes do `limite`; sem ela, os
        critérios disponíveis na ordem padrão. `ordenar=aderencia`: maior nota de aderência
        primeiro (a prioridade desempata; porta "Fora" por último), antes do `limite`, entre os
        primeiros 1000 da prioridade.
        """
        resumo = ler_perfil_resumo(sessao)
        prioridade = prioridade_da_requisicao(resumo, ordem)
        escolhidos = criterios
        if linha is not None:
            escolhidos = replace(escolhidos, linhas={str(linha): criterios.linhas[linha]})
        if uf:
            pedidas = {str(u) for u in uf}
            escolhidos = replace(escolhidos, ufs=[u for u in criterios.ufs if u in pedidas])
        recorte = Recorte(
            encerra_em_dias=encerra_em_dias,
            novos=novos,
            vereditos=frozenset(v.value for v in veredito or []),
            triagens=frozenset(t.value for t in triagem or []),
            incluir_nao_vamos=nao_vamos,
        )
        por_aderencia = ordenar == OrdenarLista.aderencia and config_aderencia is not None
        editais = filtrar(
            sessao,
            escolhidos,
            relogio(),
            somente_abertos=not todos,
            # Por encaixe, a nota decide quem fica no corte: avalia os primeiros
            # TETO_ORDENAR_ENCAIXE da prioridade (também com `todos=true`).
            limite=TETO_ORDENAR_ENCAIXE if por_aderencia else limite,
            modelo_analise=modelo_padrao,
            recorte=recorte,
            prioridade=prioridade,
        )
        calculadas = notas(sessao, editais, resumo)
        if por_aderencia:
            editais = ordenar_por_aderencia(editais, calculadas, limite)
        return ListaOut(
            atualizado_em=iso_com_fuso(ultima_atualizacao(sessao)),
            perfil_exemplo=resumo is None or resumo.exemplo,
            editais=[resumo_out(e, calculadas.get((e.fonte, e.id_na_fonte))) for e in editais],
        )

    @app.get("/api/painel")
    def painel(
        sessao: SessaoDep, ordem: Annotated[list[Criterio] | None, Query()] = None
    ) -> PainelOut:
        """Home em cinco seções; contadores da base inteira, nunca de lista cortada.

        A base traz os "Não vamos" (a Lista os esconde por padrão): a seção deles precisa.
        `ordem` só ordena dentro de cada seção: a base não tem corte, os contadores não mudam.
        """
        agora = relogio()
        resumo = ler_perfil_resumo(sessao)
        prioridade = prioridade_da_requisicao(resumo, ordem)
        editais = filtrar(
            sessao,
            criterios,
            agora,
            limite=None,
            modelo_analise=modelo_padrao,
            recorte=Recorte(incluir_nao_vamos=True),
            prioridade=prioridade,
        )
        perfil_exemplo = not _considerar_veredito(resumo)
        separado = separar_painel(editais, agora, considerar_veredito=not perfil_exemplo)
        falhas = falhas_de_coleta(sessao, agora, [f.value for f in Fonte])
        return painel_out(separado, ultima_atualizacao(sessao), perfil_exemplo, falhas)

    @app.get("/api/editais/{id_publico:path}")
    def detalhe(id_publico: str, sessao: SessaoDep) -> EditalDetalheOut:
        """`id_publico` é `<fonte>~<id_na_fonte>`; o id da fonte pode ter `/` (ou `%2F`)."""
        chave = separar_id_publico(id_publico)
        edital = None if chave is None else obter_edital(sessao, *chave, criterios, modelo_padrao)
        if edital is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        calculada = notas(sessao, [edital], ler_perfil_resumo(sessao))
        return detalhe_out(edital, calculada.get((edital.fonte, edital.id_na_fonte)))

    @app.get("/api/historicos/{id_publico:path}")
    def historico(id_publico: str, sessao: SessaoDep) -> HistoricoOut:
        """Histórico do órgão do edital e régua de desconto; vazio (não 404) sem contratações."""
        chave = separar_id_publico(id_publico)
        lido = (
            None
            if chave is None
            else historico_do_edital(sessao, criterios, *chave, relogio(), modelo_padrao)
        )
        if lido is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        return historico_out(lido)

    @app.get("/api/precos/{id_publico:path}")
    def precos(id_publico: str, sessao: SessaoDep) -> PrecosOut:
        """Preços de referência dos serviços das linhas do edital; vazio (não 404) sem dados."""
        chave = separar_id_publico(id_publico)
        edital = None if chave is None else obter_edital(sessao, *chave, criterios)
        if edital is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        # A planilha do próprio edital (7b.2) não é referência para ele mesmo.
        proprio = edital.id_na_fonte if edital.fonte == "pncp" else None
        return precos_out(
            edital.uf,
            referencias(sessao, edital.linhas, edital.uf, excluir_planilha_de=proprio),
        )

    @app.get("/api/analises/{id_publico:path}")
    def analise(id_publico: str, sessao: SessaoDep) -> AnaliseOut:
        """Exigências extraídas por IA e comparadas com o perfil (modelo padrão)."""
        if modelo_padrao is None:
            raise HTTPException(status_code=503, detail="análise indisponível")
        chave = separar_id_publico(id_publico)
        lida = None if chave is None else obter_analise(sessao, *chave, modelo_padrao)
        if lida is None:
            raise HTTPException(status_code=404, detail="análise não encontrada")
        return analise_out(lida)

    @app.get("/api/contestaveis/{id_publico:path}")
    def contestaveis(id_publico: str, sessao: SessaoDep) -> ContestaveisOut:
        """Pontos contestáveis (regras sobre um catálogo fechado, sem IA), prazo-limite estimado
        e a minuta por template. Edital sem análise: só o prazo, com `analisado` falso."""
        if catalogo is None:
            raise HTTPException(status_code=503, detail="pontos contestáveis indisponíveis")
        chave = separar_id_publico(id_publico)
        edital = None if chave is None else obter_edital(sessao, *chave, criterios, modelo_padrao)
        if edital is None or chave is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        lida = None if modelo_padrao is None else obter_analise(sessao, *chave, modelo_padrao)
        return contestaveis_out(edital, lida, catalogo, relogio().date())

    @app.put("/api/triagem/{id_publico:path}")
    def marcar_triagem(
        id_publico: str, corpo: TriagemIn, sessao: SessaoDep, identidade: IdentidadeDep
    ) -> TriagemOut:
        """Grava (ou troca) a triagem; o último a gravar vence. Quem vem só do token."""
        chave = separar_id_publico(id_publico)
        gravada = (
            None
            if chave is None
            else gravar_triagem(
                sessao, *chave, corpo.estado.value, corpo.motivo, identidade.email, relogio()
            )
        )
        if gravada is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_triagem(id_publico, gravada.estado, identidade)
        return triagem_out(gravada)

    @app.delete("/api/triagem/{id_publico:path}", status_code=204, response_class=Response)
    def desmarcar_triagem(id_publico: str, sessao: SessaoDep, identidade: IdentidadeDep) -> None:
        """Volta o edital a "sem triagem" (idempotente para edital existente)."""
        chave = separar_id_publico(id_publico)
        if chave is None or not apagar_triagem(sessao, *chave):
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_triagem(id_publico, None, identidade)

    @app.get("/api/preferencias")
    def preferencias(sessao: SessaoDep, identidade: IdentidadeDep) -> PreferenciasOut:
        """A prioridade de quem pede (padrão se nunca escolheu) e os critérios que valem."""
        return _preferencias_out(ler_prioridade(sessao, identidade.sub), ler_perfil_resumo(sessao))

    @app.put("/api/preferencias")
    def gravar_preferencias(
        corpo: PreferenciasIn, sessao: SessaoDep, identidade: IdentidadeDep
    ) -> PreferenciasOut:
        """Grava a ordem dos quatro critérios (mesmo os indisponíveis agora); o último vence."""
        gravada = gravar_prioridade(
            sessao, identidade.sub, [c.value for c in corpo.prioridade], relogio()
        )
        sessao.commit()
        # `sub`, nunca o e-mail.
        logger.info(
            "preferencia_alterada", extra={"sub": identidade.sub, "prioridade": list(gravada)}
        )
        return _preferencias_out(gravada, ler_perfil_resumo(sessao))

    return app


def _log_triagem(id_publico: str, estado: str | None, identidade: Identidade) -> None:
    # `sub`, nunca o e-mail: o log não guarda dado pessoal de quem triou.
    logger.info(
        "triagem_alterada",
        extra={"id_publico": id_publico, "estado": estado, "sub": identidade.sub},
    )
