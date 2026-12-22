"""Aplicação FastAPI sob /api: leitura dos editais; escrita só do que é da empresa ou do usuário
(triagem, acompanhamento, checklist, ver depois, anotações, contestação da análise,
preferências, visões salvas e o perfil da empresa)."""

import logging
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as HTTPExceptionDaBase

from radar.analise import (
    Catalogo,
    CatalogoInvalido,
    ConfigIA,
    PerfilAlteradoPorOutro,
    ResumoDoPerfil,
    carregar_catalogo,
    carregar_config_embeddings,
    carregar_config_ia,
    carregar_config_verificacao,
    gravar_perfil,
    historico_do_perfil,
    ler_campos_medidos,
    ler_perfil_gravado,
    ler_perfil_resumo,
    medido,
    obter_analise,
    pendencias_do_perfil,
    saude_da_ia,
    versao_prompt_atual,
    versao_prompt_configurada,
)
from radar.api.contestaveis import ContestaveisOut, contestaveis_out
from radar.api.identidade import Identidade, identidade_do_evento
from radar.api.modelos import (
    AcompanhamentoOut,
    AnaliseOut,
    AvisosDiarioOut,
    ContestacaoOut,
    ContratosAVencerOut,
    Criterio,
    EditalDetalheOut,
    EncerraEmDias,
    FiltroTriagem,
    FiltroVeredito,
    HistoricoOut,
    ListaOut,
    MercadoEditalOut,
    MercadoOut,
    OrdenacaoMercado,
    OrdenarLista,
    PainelOut,
    PlanilhaOut,
    PrecosOut,
    PreferenciasIn,
    PreferenciasOut,
    SaudeColetasOut,
    SaudeIAOut,
    StatusOut,
    TalvezOut,
    TriagemIn,
    TriagemOut,
    VaiSairOut,
    acompanhamento_out,
    analise_out,
    aviso_diario_out,
    contestacao_out,
    contratos_a_vencer_out,
    detalhe_out,
    historico_out,
    iso_com_fuso,
    item_vai_sair_out,
    mercado_edital_out,
    mercado_out,
    painel_out,
    planilha_out,
    precos_out,
    resumo_out,
    saude_coletas_out,
    saude_ia_out,
    talvez_out,
    triagem_out,
)
from radar.api.modelos_acoes import (
    AdiamentoOut,
    AdiarIn,
    AnotacaoIn,
    AnotacaoOut,
    ContestacaoIn,
    adiamento_out,
    anotacao_out,
)
from radar.api.modelos_acompanhamento import (
    AcompanhamentoIn,
    ChecklistOut,
    ItemChecklistIn,
    ItemChecklistOut,
    QuadroOut,
    checklist_out,
    item_checklist_out,
    quadro_out,
)
from radar.api.modelos_perfil import (
    DETALHE_ALTERADO_POR_OUTRO,
    DETALHE_JSON_INVALIDO,
    DETALHE_SEM_PERMISSAO,
    RESPOSTAS_PUT_PERFIL,
    AlteracaoPerfilOut,
    PendenciaPerfilOut,
    PerfilIn,
    PerfilOut,
    alteracao_perfil_out,
    frase_de_validacao,
    pendencia_out,
    perfil_out,
)
from radar.api.modelos_propostas import ConcorrenciaPropostasOut, concorrencia_out
from radar.api.modelos_visoes import (
    VisaoIn,
    VisaoOut,
    modelo_da_consulta,
    normalizar_consulta,
    visao_out,
)
from radar.coleta import (
    ATRIBUICAO_QUERIDO_DIARIO,
    LICENCA_URL,
    NOTA_MODIFICACAO,
    contratos_a_vencer,
    falhas_de_coleta,
    listar_avisos,
    objetos_dos_editais,
    saude_das_coletas,
    ultima_atualizacao,
)
from radar.comum import criar_engine, fabrica_sessao, obter_config
from radar.editais import (
    Aderencia,
    AnotacaoDeOutro,
    AnotacoesCheias,
    AnotacoesDoEditalCheias,
    CacheDescontos,
    ChecklistCheio,
    ContestacoesCheias,
    EditalResumo,
    EditalTriado,
    EtapaSemParticipar,
    Fonte,
    Parametros,
    Prioridade,
    Recorte,
    TriagemComEtapa,
    VisoesCheias,
    acompanhados_fora_dos_abertos,
    aderencias,
    adiar,
    anotacoes,
    anotar,
    apagar_anotacao,
    apagar_triagem,
    apagar_visao,
    carregar_criterios,
    carregar_parametros,
    checklist,
    concorrentes,
    contestacoes,
    contestar,
    criterios_disponiveis,
    desfazer_adiamento,
    eventos_da_agenda,
    filtrar,
    gerar_ics,
    gravar_etapa,
    gravar_prioridade,
    gravar_triagem,
    historico_do_edital,
    ler_config_aderencia,
    ler_etapa,
    ler_prioridade,
    limpar_etapa,
    listar_mercado,
    listar_talvez,
    listar_visoes,
    marcar_item,
    mercado_do_edital,
    mudancas_do_edital,
    normalizar_nome_visao,
    obter_edital,
    ordenar_por_aderencia,
    propostas_do_edital,
    quadro,
    resolver_prioridade,
    salvar_visao,
    selecionar_acompanhados,
    separar_id_publico,
    separar_painel,
    tirar_item,
)
from radar.pca import ultima_leitura_pca, vai_sair
from radar.precos import planilha_do_edital, referencias

FUSO = ZoneInfo("America/Sao_Paulo")
# Com `ordenar=aderencia`, quantos editais (na ordem da prioridade) entram na conta da nota.
TETO_ORDENAR_ENCAIXE = 1000
logger = logging.getLogger(__name__)
# Janela do "talvez interesse" sem `[embeddings]` legível no ia.toml (o padrão de lá).
JANELA_TALVEZ_PADRAO = 30
# Respostas 409 da triagem com o acompanhamento (a regra está em `radar.editais`).
DETALHE_TRIAGEM_COM_ETAPA = (
    "o edital tem etapa de acompanhamento registrada (proposta enviada ou resultado): "
    "desfaça a etapa antes de mudar a triagem"
)
DETALHE_ETAPA_SEM_PARTICIPAR = (
    'a etapa só pode ser registrada em edital marcado como "Vamos participar"'
)
DETALHE_CHECKLIST_CHEIO = "o checklist do edital já tem 100 itens: tire algum antes de pôr outro"
DETALHE_ADIAR_TRIADO = (
    "o edital já foi triado: ver depois é só para edital sem triagem (limpe a triagem antes)"
)
DETALHE_ANOTACOES_CHEIAS = (
    "você já tem 50 anotações neste edital: apague alguma das suas antes de escrever outra"
)
DETALHE_ANOTACOES_DO_EDITAL_CHEIAS = "o edital já tem 300 anotações: não cabe mais nenhuma"
DETALHE_ANOTACAO_DE_OUTRO = "só quem escreveu a anotação pode apagá-la"
DETALHE_CONTESTACOES_CHEIAS = "o edital já tem 100 contestações da análise registradas"
DETALHE_VISOES_CHEIAS = "você já tem 10 visões salvas: exclua alguma antes de salvar outra"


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
    config_ia: ConfigIA | None = None
    try:
        config_ia = carregar_config_ia(config.config_ia)
        modelo_padrao: str | None = config_ia.modelo_padrao
    except FileNotFoundError:
        logger.warning("config_ia_ausente", extra={"caminho": str(config.config_ia)})
        modelo_padrao = None
    except (tomllib.TOMLDecodeError, KeyError, TypeError, ValueError, ArithmeticError) as erro:
        # ia.toml quebrado não derruba a API inteira: só a rota da análise fica fora.
        logger.error(
            "config_ia_invalida", extra={"caminho": str(config.config_ia), "erro": repr(erro)}
        )
        modelo_padrao = None
    # A versão da análise da rodada com o modelo padrão (com a verificação e a arbitragem como
    # estão no ia.toml): a saúde da IA conta quem está em outra. Seção quebrada: a de sempre.
    versao_atual = versao_prompt_atual()
    if config_ia is not None:
        try:
            versao_atual = versao_prompt_configurada(config.config_ia, config_ia)
        except (KeyError, TypeError, ValueError, ArithmeticError) as erro:
            logger.error("versao_da_analise_indisponivel", extra={"erro": repr(erro)})
            # Só a arbitragem quebrada: a verificação continua na versão.
            try:
                verificacao = carregar_config_verificacao(config.config_ia, config_ia)
                versao_atual = versao_prompt_atual(verificacao)
            except (KeyError, TypeError, ValueError, ArithmeticError):
                pass
    # Campos da extração com acerto medido (`[campos_medidos]`): sem o arquivo, nenhum (tudo
    # sai "a conferir"); seção quebrada não derruba a API, contém tudo.
    try:
        medidos = ler_campos_medidos(config.config_ia)
    except (OSError, tomllib.TOMLDecodeError, ValueError) as erro:
        logger.warning("campos_medidos_indisponivel", extra={"erro": repr(erro)})
        medidos = frozenset()
    # A janela do talvez é a do `radar talvez calcular` (um lugar só: config/ia.toml).
    try:
        janela_talvez = carregar_config_embeddings(config.config_ia).janela_dias
    except (OSError, tomllib.TOMLDecodeError, KeyError, TypeError, ValueError, ArithmeticError):
        janela_talvez = JANELA_TALVEZ_PADRAO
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
    # Os filtros da lista como modelo, para validar a consulta das visões salvas com os mesmos
    # enums e limites da rota `GET /api/editais`.
    consulta_da_visao = modelo_da_consulta(Linha, UF)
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
            return {}  # banco sem a migração 0026: sem nota (o log saiu na leitura do resumo)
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
            campos_ia_medidos=medidos,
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

    def editor_do_perfil(identidade: IdentidadeDep) -> Identidade:
        """Quem pode gravar o perfil (`RADAR_EDITORES_PERFIL`; vazia, todo logado). É
        dependência, e não um `if` na rota, para o 403 sair antes da validação do corpo."""
        if not config.pode_editar_perfil(identidade.email):
            raise HTTPException(status_code=403, detail=DETALHE_SEM_PERMISSAO)
        return identidade

    EditorDoPerfilDep = Annotated[Identidade, Depends(editor_do_perfil)]

    @app.exception_handler(RequestValidationError)
    async def corpo_invalido(request: Request, erro: RequestValidationError) -> Response:
        """O 422 do `PUT /api/perfil` é uma frase em português com o campo (a tela a mostra);
        as outras rotas ficam com a lista padrão do FastAPI."""
        if request.method == "PUT" and request.url.path == "/api/perfil":
            return JSONResponse(
                status_code=422, content={"detail": frase_de_validacao(erro.errors())}
            )
        return await request_validation_exception_handler(request, erro)

    @app.exception_handler(HTTPExceptionDaBase)
    async def corpo_ilegivel(request: Request, erro: HTTPExceptionDaBase) -> Response:
        """Corpo que o leitor de JSON nem consegue abrir (milhares de níveis aninhados estouram
        a pilha dele) sai do FastAPI como 400 em inglês; no `PUT /api/perfil` vira o mesmo 422
        em português do JSON quebrado. O 400 só nasce da leitura do corpo: nenhuma rota daqui
        responde 400. Todo o resto segue o tratamento padrão."""
        if (
            erro.status_code == 400
            and request.method == "PUT"
            and request.url.path == "/api/perfil"
        ):
            return JSONResponse(status_code=422, content={"detail": DETALHE_JSON_INVALIDO})
        return await http_exception_handler(request, erro)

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
        encerra_em_dias: Annotated[EncerraEmDias | None, Query()] = None,
        novos: bool = False,
        veredito: Annotated[list[FiltroVeredito] | None, Query()] = None,
        triagem: Annotated[list[FiltroTriagem] | None, Query()] = None,
        nao_vamos: bool = False,
        adiados: bool = False,
        ordem: Annotated[list[Criterio] | None, Query()] = None,
        ordenar: OrdenarLista = OrdenarLista.prioridade,
    ) -> ListaOut:
        """Sem `triagem`, esconde "Não vamos" (`nao_vamos=true` traz de volta).

        `triagem=sem` é a fila de decisão: não traz o edital adiado ("ver depois") até a data
        de volta, salvo o que encerra em até 7 dias. `adiados=true` traz só os que têm
        adiamento valendo (`adiado_ate` preenchido), estejam ou não fora da fila.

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
            adiados=adiados,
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
            # Com `linha`, só o que casa com ela: o triado de outro assunto não entra.
            incluir_triados=linha is None,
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
        O edital adiado ("ver depois") fica fora de Decidir, de Mais adiante e dos contadores
        `decidir` e `novos` até a data de volta, salvo se encerra em até 7 dias.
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

    @app.get(
        "/api/agenda.ics",
        response_class=Response,
        responses={200: {"content": {"text/calendar": {"schema": {"type": "string"}}}}},
    )
    def agenda(sessao: SessaoDep) -> Response:
        """Prazos dos editais acompanhados em iCalendar (RFC 5545), para baixar e importar.

        Acompanhados: triados como Avaliando ou Vamos participar; sem nenhum triado, apto e
        verificar (perfil real). O triado que saiu dos abertos por situação anormal vem com
        STATUS:CANCELLED. Atrás do mesmo JWT das outras rotas: não serve para assinatura
        por URL no calendário (o app de calendário não manda o token).
        """
        agora = relogio()
        resumo = ler_perfil_resumo(sessao)
        editais = filtrar(
            sessao, criterios, agora, limite=None, modelo_analise=modelo_padrao, recorte=Recorte()
        )
        acompanhados, _ = selecionar_acompanhados(editais, _considerar_veredito(resumo))
        # O triado suspenso, revogado ou anulado sai como evento cancelado (não some).
        fora = acompanhados_fora_dos_abertos(sessao, criterios, agora, modelo_padrao)
        eventos = eventos_da_agenda(
            sessao,
            [*acompanhados, *fora],
            modelo_padrao,
            config.url_painel,
            prazos_medidos=medido("prazo_processo", medidos),
        )
        return Response(
            content=gerar_ics(eventos, agora),
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="radar.ics"'},
        )

    @app.get(
        "/api/agenda/{id_publico:path}.ics",
        response_class=Response,
        responses={200: {"content": {"text/calendar": {"schema": {"type": "string"}}}}},
    )
    def agenda_do_edital(id_publico: str, sessao: SessaoDep) -> Response:
        """Os prazos de um edital em iCalendar (o "pôr na agenda"), triado ou não.

        Os mesmos eventos que ele tem em `/api/agenda.ics` (mesmo `UID`: importar os dois não
        duplica): o encerramento e os prazos que a análise leu. Edital sem prazo conhecido
        devolve um calendário válido sem eventos; o que saiu dos abertos, eventos cancelados.
        """
        chave = separar_id_publico(id_publico)
        edital = None if chave is None else obter_edital(sessao, *chave, criterios, modelo_padrao)
        if edital is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        eventos = eventos_da_agenda(
            sessao,
            [edital],
            modelo_padrao,
            config.url_painel,
            prazos_medidos=medido("prazo_processo", medidos),
        )
        return Response(
            content=gerar_ics(eventos, relogio()),
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="radar-edital.ics"'},
        )

    @app.get("/api/vai-sair")
    def vai_sair_lista(
        sessao: SessaoDep,
        meses: Annotated[int, Query(ge=1, le=24)] = 12,
        uf: Annotated[list[UF] | None, Query()] = None,
        linha: Linha | None = None,
        previstos: bool = False,
    ) -> VaiSairOut:
        """Itens do PCA (o que os órgãos planejam contratar) com data desejada até `meses` à
        frente, mais os atrasados de até 90 dias; ordem: data desejada, depois maior valor.

        Filtros no servidor, antes do corte: `uf` (item de UF desconhecida sempre entra),
        `linha`, e `previstos` (tira os que já viraram edital; o "possível edital" fica)."""
        resultado = vai_sair(
            sessao,
            relogio().date(),
            meses,
            [str(u) for u in uf or []],
            None if linha is None else str(linha),
            previstos,
        )
        return VaiSairOut(
            lido_em=iso_com_fuso(ultima_leitura_pca(sessao)),
            meses=meses,
            total=resultado.total,
            truncado=resultado.total > len(resultado.itens),
            itens=[item_vai_sair_out(i) for i in resultado.itens],
        )

    @app.get("/api/talvez-interesse")
    def talvez_interesse(
        sessao: SessaoDep,
        dias: Annotated[int | None, Query(ge=1, le=365)] = None,
        limite: Annotated[int, Query(ge=1, le=200)] = 50,
        todos: bool = False,
    ) -> TalvezOut:
        """Editais fora do filtro de palavras parecidos com os triados (`radar talvez calcular`).

        Do maior score ao menor; sem "Não vamos" e sem o que passou a casar com o filtro. Só
        abertos (`todos=true` traz os encerrados). Lista vazia (não 404) antes do 1º cálculo.
        Sem `dias`, a janela do config/ia.toml (a mesma do cálculo), devolvida em `dias`.
        """
        lista = listar_talvez(
            sessao,
            criterios,
            relogio(),
            dias or janela_talvez,
            limite,
            modelo_analise=modelo_padrao,
            somente_abertos=not todos,
        )
        return talvez_out(lista)

    @app.get("/api/contratos-a-vencer")
    def contratos(
        sessao: SessaoDep,
        meses: Annotated[int, Query(ge=1, le=24)] = 24,
        uf: Annotated[list[UF] | None, Query()] = None,
        limite: Annotated[int, Query(ge=1, le=2000)] = 1000,
    ) -> ContratosAVencerOut:
        """Rescindidos há até 12 meses (primeiro) e contratos com vigência efetiva de hoje a
        `meses` à frente, do mais próximo; republicações contam uma vez.

        `uf` (repetível) recorta pelas UFs do filtro; sem ela, todas. `total` diz quantos
        casam antes do `limite`.
        """
        hoje = relogio().astimezone(FUSO).date()
        lidos = contratos_a_vencer(
            sessao, hoje, meses, [str(u) for u in uf] if uf else None, limite
        )
        return contratos_a_vencer_out(lidos, hoje, meses, limite)

    @app.get("/api/avisos-diario")
    def avisos_diario(
        sessao: SessaoDep,
        dias: Annotated[int, Query(ge=1, le=180)] = 30,
        uf: UF | None = None,
    ) -> AvisosDiarioOut:
        """Avisos dos diários oficiais (Querido Diário, CC-BY 4.0) dos últimos `dias` dias.

        Não são editais: cada um aponta para o diário e, quando casou, para o edital do mesmo
        ato. Do diário mais novo para o mais antigo, até 500.
        """
        avisos, cortada = listar_avisos(sessao, relogio(), dias, None if uf is None else str(uf))
        objetos = objetos_dos_editais(
            sessao,
            [
                (a.edital_fonte, a.edital_id_na_fonte)
                for a in avisos
                if a.edital_fonte and a.edital_id_na_fonte
            ],
        )
        return AvisosDiarioOut(
            atribuicao=ATRIBUICAO_QUERIDO_DIARIO,
            licenca_url=LICENCA_URL,
            nota=NOTA_MODIFICACAO,
            dias=dias,
            cortada=cortada,
            avisos=[
                aviso_diario_out(a, objetos.get((a.edital_fonte or "", a.edital_id_na_fonte or "")))
                for a in avisos
            ],
        )

    @app.get("/api/editais/{id_publico:path}")
    def detalhe(id_publico: str, sessao: SessaoDep) -> EditalDetalheOut:
        """`id_publico` é `<fonte>~<id_na_fonte>`; o id da fonte pode ter `/` (ou `%2F`)."""
        chave = separar_id_publico(id_publico)
        edital = (
            None
            if chave is None
            else obter_edital(sessao, *chave, criterios, modelo_padrao, agora=relogio())
        )
        if edital is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        calculada = notas(sessao, [edital], ler_perfil_resumo(sessao))
        return detalhe_out(
            edital,
            mudancas_do_edital(sessao, edital.fonte, edital.id_na_fonte),
            propostas_do_edital(sessao, edital.fonte, edital.id_na_fonte),
            calculada.get((edital.fonte, edital.id_na_fonte)),
            ler_etapa(sessao, edital.fonte, edital.id_na_fonte),
        )

    @app.get("/api/concorrentes")
    def concorrencia(
        sessao: SessaoDep,
        linha: Linha | None = None,
        uf: UF | None = None,
        meses: Annotated[int | None, Query(ge=1, le=120)] = None,
        limite: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> ConcorrenciaPropostasOut:
        """Empresas que disputaram licitações da linha e UF (hoje só a Sanepar, com todas as
        propostas): participações, vitórias, desconto mediano e posição média. `meses` recorta
        pela homologação; vazio (não 404) sem dados."""
        desde = None if meses is None else relogio().date() - timedelta(days=30 * meses)
        return concorrencia_out(
            concorrentes(
                sessao,
                None if linha is None else str(linha),
                None if uf is None else str(uf),
                desde=desde,
                limite=limite,
            )
        )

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

    @app.get("/api/planilhas/{id_publico:path}")
    def planilha(
        id_publico: str,
        sessao: SessaoDep,
        pagina: Annotated[int, Query(ge=1, le=1000)] = 1,
    ) -> PlanilhaOut:
        """Tabela de custos: a planilha orçamentária inteira do edital, com curva ABC e totais.

        Vazia (não 404) quando o edital não tem planilha lida; só editais do PNCP têm (7b.2).
        `linhas` vem em páginas de 500, na ordem da curva ABC; o resto é da planilha inteira.
        """
        chave = separar_id_publico(id_publico)
        edital = None if chave is None else obter_edital(sessao, *chave, criterios)
        if edital is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        # Planilha só do PNCP (7b.2): de outra fonte, a tabela vem vazia.
        id_pncp = edital.id_na_fonte if edital.fonte == "pncp" else None
        return planilha_out(planilha_do_edital(sessao, id_pncp, edital.valor_estimado, pagina))

    @app.get("/api/analises/{id_publico:path}")
    def analise(id_publico: str, sessao: SessaoDep) -> AnaliseOut:
        """Exigências extraídas por IA e comparadas com o perfil (modelo padrão)."""
        if modelo_padrao is None:
            raise HTTPException(status_code=503, detail="análise indisponível")
        chave = separar_id_publico(id_publico)
        lida = None if chave is None else obter_analise(sessao, *chave, modelo_padrao)
        if lida is None or chave is None:
            raise HTTPException(status_code=404, detail="análise não encontrada")
        return analise_out(lida, medidos, contestacoes(sessao, *chave))

    @app.get("/api/mercado")
    def mercado(
        sessao: SessaoDep,
        uf: Annotated[list[UF] | None, Query()] = None,
        ordenar: OrdenacaoMercado = OrdenacaoMercado.potencial,
        vence_em_anos: Annotated[int | None, Query(ge=0, le=50)] = None,
        limite: Annotated[int, Query(ge=1, le=2000)] = 200,
    ) -> MercadoOut:
        """Mapa de prospecção: indicadores de água (SINISA) dos municípios das UFs do filtro.

        Sem `uf`, todas as do filtro. `vence_em_anos`: só delegação com data própria do
        município (a genérica do prestador fica de fora) que termina até N anos à frente; as
        vencidas entram. `total` conta antes do `limite`.
        """
        pedidas = {str(u) for u in uf or []}
        ufs = [u for u in criterios.ufs if not pedidas or u in pedidas]
        return mercado_out(
            listar_mercado(
                sessao,
                ufs,
                relogio().date(),
                ordenar=ordenar.value,
                vence_em_anos=vence_em_anos,
                limite=limite,
            )
        )

    @app.get("/api/mercado/editais/{id_publico:path}")
    def mercado_edital(id_publico: str, sessao: SessaoDep) -> MercadoEditalOut:
        """Indicadores do município do edital; `municipio` nulo (não 404) sem dados.

        Prefere o município de execução que a análise do modelo padrão tirou do edital
        (`origem` = `edital`); senão o da unidade compradora (`orgao`).
        """
        chave = separar_id_publico(id_publico)
        achado = (
            None
            if chave is None
            else mercado_do_edital(sessao, *chave, modelo_padrao, relogio().date())
        )
        if achado is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        return mercado_edital_out(achado)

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
        return contestaveis_out(edital, lida, catalogo, relogio().date(), medidos)

    @app.get("/api/saude-ia")
    def saude_ia(sessao: SessaoDep, identidade: IdentidadeDep) -> SaudeIAOut:
        """Saúde da IA (7 e 30 dias, por fonte) das análises gravadas do modelo padrão.

        Lê `analise_edital` e a view `gasto_llm` (0022), nunca `resposta_llm`.
        """
        if modelo_padrao is None:
            raise HTTPException(status_code=503, detail="análise indisponível")
        saude = saude_da_ia(sessao, relogio(), modelo_padrao, versao_atual)
        return saude_ia_out(saude)

    @app.get("/api/saude-coletas")
    def saude_coletas(sessao: SessaoDep, identidade: IdentidadeDep) -> SaudeColetasOut:
        """Saúde das coletas: todas as fontes do enum `Fonte`, inclusive a que nunca rodou.

        Lê `coleta_janela`, `coleta_retrato` e `pagina_bruta`. Do erro sai só a categoria
        (`problema`), nunca o texto: ele traz o endereço e pedaços da página da fonte.
        """
        return saude_coletas_out(saude_das_coletas(sessao, relogio(), [f.value for f in Fonte]))

    @app.put("/api/triagem/{id_publico:path}")
    def marcar_triagem(
        id_publico: str, corpo: TriagemIn, sessao: SessaoDep, identidade: IdentidadeDep
    ) -> TriagemOut:
        """Grava (ou troca) a triagem; o último a gravar vence. Quem vem só do token.

        409 se o edital tem etapa de acompanhamento (proposta enviada ou resultado) e o estado
        pedido não é `participar`: a etapa tem de ser desfeita antes.
        """
        chave = separar_id_publico(id_publico)
        try:
            gravada = (
                None
                if chave is None
                else gravar_triagem(
                    sessao, *chave, corpo.estado.value, corpo.motivo, identidade.email, relogio()
                )
            )
        except TriagemComEtapa as erro:
            raise HTTPException(status_code=409, detail=DETALHE_TRIAGEM_COM_ETAPA) from erro
        if gravada is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_triagem(id_publico, gravada.estado, identidade)
        return triagem_out(gravada)

    @app.delete("/api/triagem/{id_publico:path}", status_code=204, response_class=Response)
    def desmarcar_triagem(id_publico: str, sessao: SessaoDep, identidade: IdentidadeDep) -> None:
        """Volta o edital a "sem triagem" (idempotente para edital existente).

        409 se o edital tem etapa de acompanhamento (como no PUT com outro estado)."""
        chave = separar_id_publico(id_publico)
        try:
            apagado = chave is not None and apagar_triagem(sessao, *chave)
        except TriagemComEtapa as erro:
            raise HTTPException(status_code=409, detail=DETALHE_TRIAGEM_COM_ETAPA) from erro
        if not apagado:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_triagem(id_publico, None, identidade)

    @app.get("/api/acompanhamento")
    def acompanhamento(sessao: SessaoDep, identidade: IdentidadeDep) -> QuadroOut:
        """O quadro de acompanhamento: quatro etapas e os prazos dos próximos 7 dias.

        `avaliando` e `participar` vêm da triagem dos editais abertos (e dos "Vamos participar"
        encerrados há até uma semana); `proposta_enviada` e `resultado`, da etapa gravada, e
        incluem os editais já encerrados (`resultado`, só os dos últimos 90 dias). Cada edital
        aparece numa etapa só.
        """
        lido = quadro(
            sessao,
            criterios,
            relogio(),
            modelo_padrao,
            prazos_medidos=medido("prazo_processo", medidos),
        )
        return quadro_out(lido)

    @app.put("/api/acompanhamento/{id_publico:path}")
    def marcar_etapa(
        id_publico: str, corpo: AcompanhamentoIn, sessao: SessaoDep, identidade: IdentidadeDep
    ) -> AcompanhamentoOut:
        """Grava (ou troca) a etapa depois de "Vamos participar"; o último a gravar vence.

        409 se a triagem do edital não é "Vamos participar".
        """
        chave = separar_id_publico(id_publico)
        try:
            gravada = (
                None
                if chave is None
                else gravar_etapa(
                    sessao,
                    *chave,
                    corpo.etapa,
                    corpo.resultado,
                    corpo.motivo,
                    corpo.observacao,
                    identidade.email,
                    relogio(),
                )
            )
        except EtapaSemParticipar as erro:
            raise HTTPException(status_code=409, detail=DETALHE_ETAPA_SEM_PARTICIPAR) from erro
        except ValueError as erro:
            raise HTTPException(status_code=422, detail=str(erro)) from erro
        if gravada is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_acompanhamento(id_publico, gravada.etapa, identidade)
        return acompanhamento_out(gravada)

    @app.delete("/api/acompanhamento/{id_publico:path}", status_code=204, response_class=Response)
    def desmarcar_etapa(id_publico: str, sessao: SessaoDep, identidade: IdentidadeDep) -> None:
        """Desfaz a etapa: o edital volta a "Vamos participar" (idempotente)."""
        chave = separar_id_publico(id_publico)
        if chave is None or not limpar_etapa(sessao, *chave):
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_acompanhamento(id_publico, None, identidade)

    @app.get("/api/checklist/{id_publico:path}")
    def ler_checklist(
        id_publico: str, sessao: SessaoDep, identidade: IdentidadeDep
    ) -> ChecklistOut:
        """Os itens do checklist do edital e as sugestões tiradas da análise (modelo padrão)."""
        chave = separar_id_publico(id_publico)
        lido = None if chave is None else checklist(sessao, *chave, modelo_padrao)
        if lido is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        return checklist_out(lido)

    @app.put("/api/checklist/{id_publico:path}")
    def marcar_item_do_checklist(
        id_publico: str, corpo: ItemChecklistIn, sessao: SessaoDep, identidade: IdentidadeDep
    ) -> ItemChecklistOut:
        """Põe o item na lista ou troca a marca dele; o último a gravar vence.

        409 se o item é novo e a lista já tem 100 itens.
        """
        chave = separar_id_publico(id_publico)
        try:
            gravado = (
                None
                if chave is None
                else marcar_item(
                    sessao, *chave, corpo.item, corpo.feito, identidade.email, relogio()
                )
            )
        except ChecklistCheio as erro:
            raise HTTPException(status_code=409, detail=DETALHE_CHECKLIST_CHEIO) from erro
        except ValueError as erro:
            raise HTTPException(status_code=422, detail=str(erro)) from erro
        if gravado is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_checklist(id_publico, identidade)
        return item_checklist_out(gravado)

    @app.delete("/api/checklist/{id_publico:path}", status_code=204, response_class=Response)
    def tirar_item_do_checklist(
        id_publico: str,
        item: Annotated[str, Query(min_length=1)],
        sessao: SessaoDep,
        identidade: IdentidadeDep,
    ) -> None:
        """Tira o item da lista; item que não está lá também devolve 204."""
        chave = separar_id_publico(id_publico)
        try:
            tirado = chave is not None and tirar_item(sessao, *chave, item)
        except ValueError as erro:
            raise HTTPException(status_code=422, detail=str(erro)) from erro
        if not tirado:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_checklist(id_publico, identidade)

    @app.put("/api/adiar/{id_publico:path}")
    def adiar_edital(
        id_publico: str, corpo: AdiarIn, sessao: SessaoDep, identidade: IdentidadeDep
    ) -> AdiamentoOut:
        """ "Ver depois": tira o edital sem triagem da fila de decisão até o dia `ate` (nesse
        dia ele já voltou). O último a gravar vence.

        `ate` vai de amanhã a 60 dias à frente (422 fora disso). 409 se o edital já foi triado;
        triar depois apaga o adiamento. O edital que encerra em até 7 dias não sai da fila.
        """
        chave = separar_id_publico(id_publico)
        try:
            gravado = (
                None
                if chave is None
                else adiar(sessao, *chave, corpo.ate, identidade.email, relogio())
            )
        except EditalTriado as erro:
            raise HTTPException(status_code=409, detail=DETALHE_ADIAR_TRIADO) from erro
        except ValueError as erro:
            raise HTTPException(status_code=422, detail=str(erro)) from erro
        if gravado is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_acao("edital_adiado", id_publico, identidade)
        return adiamento_out(gravado)

    @app.delete("/api/adiar/{id_publico:path}", status_code=204, response_class=Response)
    def desfazer_adiar(id_publico: str, sessao: SessaoDep, identidade: IdentidadeDep) -> None:
        """Desfaz o "ver depois": o edital volta para a fila agora (idempotente)."""
        chave = separar_id_publico(id_publico)
        if chave is None or not desfazer_adiamento(sessao, *chave):
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_acao("adiamento_desfeito", id_publico, identidade)

    @app.get("/api/anotacoes/{id_publico:path}")
    def ler_anotacoes(
        id_publico: str, sessao: SessaoDep, identidade: IdentidadeDep
    ) -> list[AnotacaoOut]:
        """As anotações da empresa no edital, da mais antiga para a mais nova."""
        chave = separar_id_publico(id_publico)
        lidas = None if chave is None else anotacoes(sessao, *chave)
        if lidas is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        return [anotacao_out(a, identidade.sub) for a in lidas]

    @app.post("/api/anotacoes/{id_publico:path}", status_code=201)
    def escrever_anotacao(
        id_publico: str, corpo: AnotacaoIn, sessao: SessaoDep, identidade: IdentidadeDep
    ) -> AnotacaoOut:
        """Acrescenta uma anotação (até 1000 caracteres). 409 se quem escreve já tem 50 no
        edital (pode apagar das suas) ou se o edital já tem 300 no total."""
        chave = separar_id_publico(id_publico)
        try:
            gravada = (
                None
                if chave is None
                else anotar(
                    sessao, *chave, corpo.texto, identidade.email, identidade.sub, relogio()
                )
            )
        except AnotacoesCheias as erro:
            raise HTTPException(status_code=409, detail=DETALHE_ANOTACOES_CHEIAS) from erro
        except AnotacoesDoEditalCheias as erro:
            raise HTTPException(
                status_code=409, detail=DETALHE_ANOTACOES_DO_EDITAL_CHEIAS
            ) from erro
        except ValueError as erro:
            raise HTTPException(status_code=422, detail=str(erro)) from erro
        if gravada is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_acao("anotacao_escrita", id_publico, identidade)
        return anotacao_out(gravada, identidade.sub)

    @app.delete(
        "/api/anotacoes/{id_publico:path}/{id_anotacao}",
        status_code=204,
        response_class=Response,
    )
    def apagar_anotacao_do_edital(
        id_publico: str, id_anotacao: int, sessao: SessaoDep, identidade: IdentidadeDep
    ) -> None:
        """Apaga a anotação; só quem escreveu (403 para os outros). A que já não existe (ou cujo
        número nem poderia existir) também devolve 204."""
        chave = separar_id_publico(id_publico)
        try:
            apagada = chave is not None and apagar_anotacao(
                sessao, *chave, id_anotacao, identidade.sub
            )
        except AnotacaoDeOutro as erro:
            raise HTTPException(status_code=403, detail=DETALHE_ANOTACAO_DE_OUTRO) from erro
        if not apagada:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_acao("anotacao_apagada", id_publico, identidade)

    @app.post("/api/contestacoes/{id_publico:path}", status_code=201)
    def contestar_analise(
        id_publico: str, corpo: ContestacaoIn, sessao: SessaoDep, identidade: IdentidadeDep
    ) -> ContestacaoOut:
        """ "A análise está errada": registra que a análise errou ou deixou passar um ponto.

        Ancorada em `campo` e `trecho`, não na análise: aparece em `contestacoes` de
        `GET /api/analises/{id}` também depois de a análise ser refeita. Não muda o veredito.
        A mesma pessoa no mesmo ponto só troca o texto. 409 se o edital já tem 100.
        """
        chave = separar_id_publico(id_publico)
        try:
            gravada = (
                None
                if chave is None
                else contestar(
                    sessao,
                    *chave,
                    corpo.campo,
                    corpo.trecho,
                    corpo.tipo,
                    corpo.texto,
                    identidade.email,
                    identidade.sub,
                    relogio(),
                )
            )
        except ContestacoesCheias as erro:
            raise HTTPException(status_code=409, detail=DETALHE_CONTESTACOES_CHEIAS) from erro
        except ValueError as erro:
            raise HTTPException(status_code=422, detail=str(erro)) from erro
        if gravada is None:
            raise HTTPException(status_code=404, detail="edital não encontrado")
        sessao.commit()
        _log_acao("analise_contestada", id_publico, identidade)
        return contestacao_out(gravada)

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

    @app.get("/api/visoes")
    def visoes(sessao: SessaoDep, identidade: IdentidadeDep) -> list[VisaoOut]:
        """As visões salvas de quem pede (nunca as de outro usuário), na ordem em que foram
        criadas."""
        return [visao_out(v) for v in listar_visoes(sessao, identidade.sub)]

    @app.put("/api/visoes/{nome:path}")
    def salvar_visao_da_lista(
        nome: str, corpo: VisaoIn, sessao: SessaoDep, identidade: IdentidadeDep
    ) -> VisaoOut:
        """Salva um recorte da lista com um nome; com um nome que o usuário já tem, troca a
        consulta e mantém o lugar.

        O nome vai aparado, de 1 a 40 caracteres; maiúsculas e minúsculas não distinguem
        ("Obras SP" e "obras sp" são a mesma visão, com a grafia da última gravação). A barra
        vale, crua ou como `%2F`. `consulta` é a query string dos filtros de `GET /api/editais`
        (`linha`, `uf`, `encerra_em_dias`, `novos`, `veredito`, `triagem`, `nao_vamos`,
        `adiados`), com as mesmas regras de lá, e volta normalizada; vazia é a lista sem filtro.
        Chave ou valor fora disso é 422. 409 se o nome é novo e o usuário já tem 10.
        """
        try:
            limpo = normalizar_nome_visao(nome)
            consulta = normalizar_consulta(corpo.consulta, consulta_da_visao)
            gravada = salvar_visao(sessao, identidade.sub, limpo, consulta, relogio())
        except VisoesCheias as erro:
            raise HTTPException(status_code=409, detail=DETALHE_VISOES_CHEIAS) from erro
        except ValueError as erro:
            raise HTTPException(status_code=422, detail=str(erro)) from erro
        sessao.commit()
        _log_visao("visao_salva", identidade)
        return visao_out(gravada)

    @app.delete("/api/visoes/{nome:path}", status_code=204, response_class=Response)
    def apagar_visao_da_lista(nome: str, sessao: SessaoDep, identidade: IdentidadeDep) -> None:
        """Apaga a visão do usuário com esse nome (sem distinguir maiúsculas); a que não existe
        também devolve 204."""
        apagar_visao(sessao, identidade.sub, nome)
        sessao.commit()
        _log_visao("visao_apagada", identidade)

    @app.get("/api/perfil")
    def perfil(sessao: SessaoDep, identidade: IdentidadeDep) -> PerfilOut:
        """O perfil da empresa gravado no banco (`dados` nulo enquanto não há), quem alterou por
        último e se os vereditos ainda esperam o recálculo. Todo usuário logado lê;
        `pode_editar` diz se quem pede pode gravar."""
        return perfil_out(ler_perfil_gravado(sessao), config.pode_editar_perfil(identidade.email))

    @app.put("/api/perfil", responses=RESPOSTAS_PUT_PERFIL)
    def gravar_perfil_da_empresa(
        corpo: PerfilIn, sessao: SessaoDep, identidade: EditorDoPerfilDep
    ) -> PerfilOut:
        """Grava o perfil inteiro; o último a gravar vence e a versão anterior vai para o
        histórico. Os vereditos não mudam na hora: `recalculo_pendente` fica verdadeiro até a
        próxima análise (dias úteis, 09:00) recompará-los. Gravar o perfil igual ao atual não
        muda nada.

        `exemplo` não é campo do perfil gravado pela tela (o que vier é ignorado). 403 para
        quem não é editor. Com `alterado_em` no corpo (o do perfil que a tela carregou), 409 se
        o perfil gravado já é outro; sem ele, vale o último a gravar. 422 com `detail` em
        português, no formato `"<campo>: <motivo>"`
        (`capital_social: tem de ser maior ou igual a 0`, `atestados.0.descricao: campo
        obrigatório`).
        """
        try:
            gravado, alterados = gravar_perfil(
                sessao,
                corpo.dados,
                identidade.email,
                identidade.sub,
                relogio(),
                visto_em=corpo.alterado_em,
            )
        except PerfilAlteradoPorOutro as erro:
            sessao.rollback()
            raise HTTPException(status_code=409, detail=DETALHE_ALTERADO_POR_OUTRO) from erro
        sessao.commit()
        if alterados:
            # `sub` e os NOMES dos campos: o perfil é dado da empresa, nenhum valor vai ao log.
            logger.info("perfil_alterado", extra={"sub": identidade.sub, "campos": alterados})
        return perfil_out(gravado, True)

    @app.get("/api/perfil/pendencias")
    def pendencias_perfil(sessao: SessaoDep, identidade: IdentidadeDep) -> list[PendenciaPerfilOut]:
        """O que os editais abertos pedem e falta no perfil, por campo, do mais pedido para o
        menos: `editais` conta os abertos (a base do Painel, sem os "Não vamos") cuja análise
        mais nova tem o campo em `verificar` porque o perfil não informa o dado, não lista a
        qualificação ou o documento exigido, ou não tem atestado que case com o serviço.
        `verificar` por outro motivo (documentos divergentes, trecho ambíguo, atestado que casa
        só por termo) não entra. Não depende de haver perfil gravado."""
        abertos = filtrar(sessao, criterios, relogio(), limite=None)
        chaves = [(e.fonte, e.id_na_fonte) for e in abertos]
        return [pendencia_out(p) for p in pendencias_do_perfil(sessao, chaves, modelo_padrao)]

    @app.get("/api/perfil/historico")
    def historico_perfil(sessao: SessaoDep, identidade: IdentidadeDep) -> list[AlteracaoPerfilOut]:
        """As 20 alterações mais recentes do perfil, da mais nova para a mais velha: só quem e
        quando, nunca os dados."""
        return [alteracao_perfil_out(a) for a in historico_do_perfil(sessao)]

    return app


def _log_triagem(id_publico: str, estado: str | None, identidade: Identidade) -> None:
    # `sub`, nunca o e-mail: o log não guarda dado pessoal de quem triou.
    logger.info(
        "triagem_alterada",
        extra={"id_publico": id_publico, "estado": estado, "sub": identidade.sub},
    )


def _log_acompanhamento(id_publico: str, etapa: str | None, identidade: Identidade) -> None:
    # Só a etapa e o `sub`: resultado, motivo e observação são dado da empresa.
    logger.info(
        "acompanhamento_alterado",
        extra={"id_publico": id_publico, "etapa": etapa, "sub": identidade.sub},
    )


def _log_checklist(id_publico: str, identidade: Identidade) -> None:
    # O texto do item é dado da empresa: não vai para o log.
    logger.info("checklist_alterado", extra={"id_publico": id_publico, "sub": identidade.sub})


def _log_acao(evento: str, id_publico: str, identidade: Identidade) -> None:
    # Só o edital e o `sub`: data de volta, anotação e contestação são dado da empresa.
    logger.info(evento, extra={"id_publico": id_publico, "sub": identidade.sub})


def _log_visao(evento: str, identidade: Identidade) -> None:
    # Só o `sub`: o nome e a consulta da visão são do usuário e não vão para o log.
    logger.info(evento, extra={"sub": identidade.sub})
