"""Porta de entrada de terminal."""

import functools
import json
import logging
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

import typer
import uvicorn
from opentelemetry.context import Context
from opentelemetry.trace import StatusCode
from sqlalchemy.orm import Session, sessionmaker

from radar import __version__
from radar.coleta import (
    FONTE_CONTRATOS,
    FONTE_CONTRATOS_TCEPE,
    LOTE_PADRAO,
    PAUSA_TCEPE_CONTRATOS,
    RETENCAO_PADRAO_DIAS,
    ClienteContratosPNCP,
    ClienteEducado,
    ClientePCA,
    ClientePNCP,
    ClienteQueridoDiario,
    ClienteResultadosPNCP,
    ClienteTcepe,
    CriteriosContrato,
    ErroFonte,
    ErroPCA,
    ErroQueridoDiario,
    ErroResultados,
    ErroTcepe,
    FonteDaeJundiai,
    FonteRetrato,
    NumeroSemBusca,
    carregar_historico,
    coletar_compesa,
    coletar_dias,
    coletar_pendentes,
    coletar_querido_diario,
    consultar_termos,
    criar_http,
    criar_http_contratos,
    criar_http_educado,
    criar_http_pca,
    criar_http_querido_diario,
    criar_http_resultados,
    criar_http_tcepe,
    executar_retrato,
    falhas_de_coleta,
    frescor_por_fonte,
    janelas_com_lease_vivo,
    janelas_paradas,
    liberar_trava,
    limpar_paginas,
    medir_banco,
    meses_ate,
    obter_trava,
    paginas_publicadas_sem_processar,
    planejar_dias,
    planejar_janelas,
    retratos_sem_processar,
    trava_fonte,
    ultimo_retrato,
)
from radar.coleta import (
    auditar as auditar_cobertura,
)
from radar.comum import (
    RAIZ_REPOSITORIO,
    Anexo,
    Correio,
    CorreioSES,
    ErroCorreio,
    Fila,
    FilaSQS,
    Mensagem,
    MensagemEmail,
    configurar_logs,
    criar_engine,
    fabrica_sessao,
    limpar_outbox,
    metricas,
    obter_config,
    pendencias_outbox,
    publicar_outbox,
    regiao_da_url,
)
from radar.comum.telemetria import telemetria_do_processo, tracer
from radar.editais import (
    FONTE_TCEPE,
    UFS_FORA_PLANILHAS,
    AlvoPlanilha,
    Criterios,
    EditalResumo,
    ErroCsv,
    Fonte,
    ParametrosTalvez,
    Recorte,
    VencedorExterno,
    acompanhados_fora_dos_abertos,
    alvo_historico_tcepe,
    alvo_planilha,
    alvos_embedding,
    alvos_planilha,
    alvos_resultado,
    apagar_casos_externos,
    bruto_do_edital,
    calcular_talvez,
    carregar_criterios,
    caso_tcepe,
    casos_externos_gravados,
    contratos_do_processo,
    datas_sessao_dae_jundiai,
    editais_das_mudancas,
    eventos_da_agenda,
    gerar_ics,
    gravar_casos_externos,
    gravar_indicadores,
    gravar_resultados,
    inicio_padrao,
    interpretar_itens,
    ler_arquivo,
    marcar_id_mensagem,
    montar_resumo,
    mudancas_desde,
    obter_edital,
    registrar,
    reservar_envio,
    separar_id_publico,
    situacao_tcepe,
    ultimo_envio,
    vencedor_gravado,
    vencedor_tcepe,
)
from radar.editais import filtrar as filtrar_editais
from radar.pca import alvos_pca, gravar_pca, marcar_publicados
from radar.precos import (
    EditalPlanilha,
    LinhaPlanilha,
    PlanilhaEdital,
    apagar_processos,
    bdi_do_rodape,
    contratados_gravados,
    gasto_planilhas_do_mes,
    gravar_linhas,
    gravar_planilha,
    gravar_precos,
    itens_da_planilha,
    itens_de_processo,
    ler_planilha,
    linhas_completas,
    linhas_da_ia,
    linhas_gravadas,
    marcar_tentativa,
    planilhas_a_ignorar,
    planilhas_para_regravar,
    processo_de_saneamento,
    processo_homologado,
    processos_gravados,
    registrar_gasto_planilha,
    registrar_planilha,
    total_da_ia,
    total_declarado,
)
from radar.processador import (
    FilaLocal,
    criar_fila,
    fontes_retrato,
    planejar_e_enfileirar,
    processar_janela,
)

# A análise (e a API, que a importa) só carrega nos comandos que a usam: o coletor e o relay
# não pagam o import nem quebram se algo da análise (prompt, config) estiver ruim.
if TYPE_CHECKING:
    from radar.analise import (
        AlvoAnalise,
        ClienteArquivosPNCP,
        ConfigArbitragem,
        ConfigEmbeddings,
        ConfigIA,
        ConfigPlanilhas,
        ConfigVerificacao,
        DocumentoPlanilha,
        DocumentosCaesb,
        DocumentosCompesa,
        Provedor,
        ProvedorComCache,
        ProvedorEmbedding,
        Relatorio,
    )

logger = logging.getLogger(__name__)

app = typer.Typer(help="Radar de licitações.", no_args_is_help=True)
app_avaliar = typer.Typer(
    help="Evals da extração com IA (gabarito em evals/).", no_args_is_help=True
)
app.add_typer(app_avaliar, name="avaliar")
app_ia = typer.Typer(help="Operação da IA (saúde tirada do Postgres).", no_args_is_help=True)
app.add_typer(app_ia, name="ia")
app_evals = typer.Typer(
    help="Evals sobre as análises gravadas (sem chamar o modelo).", no_args_is_help=True
)
app.add_typer(app_evals, name="evals")
app_historico = typer.Typer(help="Carga histórica do PNCP.", no_args_is_help=True)
app.add_typer(app_historico, name="historico")
app_resultados = typer.Typer(help="Resultados das contratações (PNCP).", no_args_is_help=True)
app.add_typer(app_resultados, name="resultados")
app_tcepe = typer.Typer(help="Dados abertos do TCE-PE (etapa 7b).", no_args_is_help=True)
app.add_typer(app_tcepe, name="tcepe")
app_planilhas = typer.Typer(
    help="Planilhas orçamentárias dos editais do PNCP (etapa 7b.2).", no_args_is_help=True
)
app.add_typer(app_planilhas, name="planilhas")
app_coletar = typer.Typer(
    help=(
        "Coletas avulsas (fora das janelas do PNCP): fontes por retrato, PCA e diários oficiais"
        " (avisos, não editais)."
    ),
    no_args_is_help=True,
)
app.add_typer(app_coletar, name="coletar")
app_talvez = typer.Typer(
    help="Talvez interesse: editais fora do filtro parecidos com os triados.",
    no_args_is_help=True,
)
app.add_typer(app_talvez, name="talvez")
app_contratos = typer.Typer(help="Contratos do PNCP (contratos a vencer).", no_args_is_help=True)
app.add_typer(app_contratos, name="contratos")
app_manutencao = typer.Typer(
    help="Manutenção do banco (retenção de páginas brutas, tamanho).", no_args_is_help=True
)
app.add_typer(app_manutencao, name="manutencao")
app_mercado = typer.Typer(
    help="Mapa de prospecção: indicadores de água por município (SINISA).", no_args_is_help=True
)
app.add_typer(app_mercado, name="mercado")

UA_TCEPE = "radar-licitacoes-estudo (github.com/augusto-spati/radar-licitacoes)"
URL_SONDA_TCEPE = (
    "https://sistemas.tcepe.tc.br/DadosAbertos/Remessa_ProcessoContratacao!json?anoContratacao=2026"
)


@app_tcepe.command("sondar")
def tcepe_sondar(
    url: Annotated[str, typer.Option(help="URL a sondar.")] = URL_SONDA_TCEPE,
    limite_bytes: Annotated[int, typer.Option(min=1)] = 65_536,
) -> None:
    """Testa se o TCE-PE responde daqui (a pesquisa diz que ele pode recusar IP estrangeiro).

    Lê só o começo da resposta e imprime status, bytes e tempos; sai com 1 se não respondeu.
    """
    import httpx

    configurar_logs()
    inicio = time.monotonic()
    try:
        with (
            httpx.Client(
                timeout=60,
                headers={"User-Agent": UA_TCEPE},
            ) as http,
            http.stream("GET", url) as resposta,
        ):
            primeiro = time.monotonic() - inicio
            lidos = 0
            for parte in resposta.iter_bytes():
                lidos += len(parte)
                if lidos >= limite_bytes:
                    break
            total = time.monotonic() - inicio
            typer.echo(
                f"tcepe: HTTP {resposta.status_code}, {lidos} bytes, "
                f"primeiro byte em {primeiro:.1f} s, total {total:.1f} s, "
                f"tipo {resposta.headers.get('content-type', '?')}"
            )
            if resposta.status_code != 200:
                raise typer.Exit(code=1)
    except httpx.HTTPError as erro:
        decorrido = time.monotonic() - inicio
        typer.echo(f"tcepe: sem resposta em {decorrido:.1f} s: {type(erro).__name__}: {erro}")
        raise typer.Exit(code=1) from erro


FUSO = ZoneInfo("America/Sao_Paulo")
IDADE_MAXIMA_RETRATO = timedelta(hours=36)
# Mensagem publicada e página ainda parada depois disto: o consumidor não está dando conta.
ATRASO_MAXIMO_FILA = timedelta(hours=1)
# Janela em_andamento começada antes disto: a cadeia de fatias parou (a coleta leva ~2 h).
IDADE_MAXIMA_JANELA = timedelta(hours=6)
# Padrão de RADAR_CONFIG_FILTRO (config/filtro.toml da raiz, sem depender do cwd).
ARQUIVO_CONFIG = obter_config().config_filtro

OpcaoConfig = Annotated[
    Path, typer.Option("--config", help="Arquivo de critérios (modalidades, UFs, linhas).")
]


def _agora() -> datetime:
    return datetime.now(FUSO)


@functools.cache
def _fabrica() -> sessionmaker[Session]:
    """Um engine por processo: a fila local abre uma sessão por mensagem."""
    return fabrica_sessao(criar_engine(obter_config()))


def _criar_sessao() -> Session:
    return _fabrica()()


def _criar_cliente() -> ClientePNCP:
    return ClientePNCP(criar_http())


def _criar_cliente_resultados() -> ClienteResultadosPNCP:
    return ClienteResultadosPNCP(criar_http_resultados())


def _criar_cliente_retrato(fonte: FonteRetrato) -> ClienteEducado:
    return ClienteEducado(
        criar_http_educado(), marcador_bloqueio=fonte.marcador_bloqueio, fonte=fonte.nome
    )


def _criar_cliente_querido_diario() -> ClienteQueridoDiario:
    return ClienteQueridoDiario(criar_http_querido_diario())


def _criar_cliente_sqs(url: str) -> Any:
    import boto3  # type: ignore[import-untyped]

    return boto3.client("sqs", region_name=regiao_da_url(url))


def _coletora_local(sessao: Session, mensagem: Mensagem) -> str:
    """`coletar_janela` na fila local: a fatia vai até o fim da janela (sem orçamento)."""
    return processar_janela(sessao, mensagem, _criar_cliente(), uuid4().hex, None).desfecho


def _criar_fila(fontes: dict[str, FonteRetrato], coletar_janelas: bool = False) -> Fila:
    """A fila de `RADAR_FILA`: local (consome aqui mesmo) ou SQS (roteada por tipo).

    `coletar_janelas`: a fila local também coleta as `coletar_janela` (o `planejar` local).
    """
    config = obter_config()
    if config.fila == "sqs" and not (config.fila_url and config.fila_janelas_url):
        typer.echo("RADAR_FILA=sqs exige RADAR_FILA_URL e RADAR_FILA_JANELAS_URL", err=True)
        raise typer.Exit(code=2)
    cliente = None
    if config.fila == "sqs" and config.fila_url:
        cliente = _criar_cliente_sqs(config.fila_url)
    coletora = _coletora_local if coletar_janelas else None
    return criar_fila(config, _criar_sessao, fontes, _agora, cliente, coletora)


def _escolher_fontes(opcao: str | None, disponiveis: list[str]) -> list[str]:
    """Fontes pedidas em `--fontes` (lista separada por vírgula), na ordem de `disponiveis`."""
    if opcao is None:
        return disponiveis
    pedidas = {nome.strip() for nome in opcao.split(",") if nome.strip()}
    desconhecidas = sorted(pedidas - set(disponiveis))
    if desconhecidas or not pedidas:
        typer.echo(
            f"fontes desconhecidas: {', '.join(desconhecidas) or '(nenhuma)'}; "
            f"use {', '.join(disponiveis)}",
            err=True,
        )
        raise typer.Exit(code=2)
    return [nome for nome in disponiveis if nome in pedidas]


def _publicar(sessao: Session, fila: Fila) -> int:
    """Relay da outbox para a fila; devolve as recusas (erro inesperado conta 1).

    Com a fila local, publica só os tipos que ela consome neste comando: uma
    `coletar_janela` (da Lambda coletora) fica pendente, intocada, fora do `planejar`.
    """
    tipos = fila.tipos if isinstance(fila, FilaLocal) else None
    try:
        resumo = publicar_outbox(sessao, fila, agora=_agora, tipos=tipos)
    except Exception:  # a outbox continua pendente; a próxima execução publica
        sessao.rollback()
        logger.exception("relay_erro_inesperado")
        typer.echo("relay: erro inesperado (veja o log)")
        return 1
    typer.echo(f"relay: {resumo.publicadas} publicadas, {resumo.recusadas} recusadas")
    return resumo.recusadas


def _falhas_da_fila(fila: Fila) -> int:
    """Com a fila local, o que o consumidor não conseguiu também faz a execução falhar."""
    if not isinstance(fila, FilaLocal) or not fila.falhas:
        return 0
    typer.echo(f"fila local: {fila.falhas} mensagens com falha (veja o log)")
    return fila.falhas


def _com_fila(sessao: Session, fila: Fila, coletar: Callable[[], int]) -> tuple[int, int, int]:
    """Relay, coleta, relay; devolve as falhas (coleta, relay, fila) para `_encerrar`.

    O relay do começo recupera o que ficou na outbox se a execução anterior morreu entre
    coletar e publicar. O do fim roda depois de todas as coletas soltarem a trava da fonte
    (o consumidor local precisa dela).
    """
    relay = _publicar(sessao, fila)
    coleta = coletar()
    relay += _publicar(sessao, fila)
    return coleta, relay, _falhas_da_fila(fila)


def _rodar_retrato(sessao: Session, fonte: FonteRetrato) -> int:
    """Coleta o retrato de uma fonte (gravar é do consumidor); devolve 1 se falhou.

    Falha de uma fonte não para as outras. A trava da fonte vale durante a coleta. A DAE
    Jundiaí recebe o cache da data da sessão (PDF do edital) lido do banco: só baixa o que
    falta.
    """
    try:
        if isinstance(fonte, FonteDaeJundiai):
            fonte.usar_datas_edital(datas_sessao_dae_jundiai(sessao))
        with _criar_cliente_retrato(fonte) as cliente:
            resumo = executar_retrato(sessao, fonte, cliente, _agora())
    except Exception:  # Ctrl+C (BaseException) continua parando o processo
        sessao.rollback()
        logger.exception("retrato_erro_inesperado", extra={"fonte": fonte.nome})
        typer.echo(f"retrato {fonte.nome}: erro inesperado (veja o log)")
        return 1
    if resumo.status == "ocupado":
        typer.echo(f"retrato {fonte.nome}: já em andamento noutro processo")
        return 0
    if resumo.status != "concluido":
        typer.echo(f"retrato {fonte.nome}: falha: {resumo.erro}")
        return 1
    typer.echo(f"retrato {fonte.nome}: {resumo.registros} registros coletados")
    return 0


def _recusar_pncp_com_lease_vivo() -> None:
    """A coleta local do PNCP não roda enquanto alguém tem o lease de uma janela.

    Lease vivo é a Lambda coletora (ou outro processo) coletando agora: o PNCP local não
    deve rodar contra o banco de produção, onde a cadeia de fatias é da Lambda.
    """
    with _criar_sessao() as sessao:
        vivas = janelas_com_lease_vivo(sessao)
    if vivas:
        typer.echo(
            f"pncp: {vivas} janelas com lease vivo (a Lambda coletora ou outro processo está"
            " coletando); a coleta local do PNCP não roda contra o banco de produção."
            " Use --fontes sem pncp ou espere o lease vencer.",
            err=True,
        )
        raise typer.Exit(code=2)


def _rodar_pncp(sessao: Session, criterios: Criterios, hoje: date, lookback: int) -> int:
    """Janelas do PNCP; devolve as falhas. Um erro inesperado não impede os retratos."""
    try:
        novas = planejar_janelas(
            sessao,
            "atualizacao",
            hoje - timedelta(days=lookback),
            hoje,
            criterios.modalidades_coleta,
        )
        typer.echo(f"janelas novas: {novas}")
        return _coletar(sessao, _criar_cliente())
    except Exception:  # Ctrl+C (BaseException) continua parando o processo
        sessao.rollback()
        logger.exception("pncp_erro_inesperado")
        typer.echo("pncp: erro inesperado (veja o log)")
        return 1


# Contratos a vencer: dias de recuo, requisições por rodada (retentativas incluídas), quantas
# delas ficam reservadas para os termos e até quantos meses à frente os termos são lidos.
CONTRATOS_DIAS = 7
CONTRATOS_LIMITE = 300
CONTRATOS_TERMOS = 60
# Carga inicial: 5 anos de publicação (serviço contínuo é prorrogado ano a ano, até 10 anos).
CONTRATOS_DIAS_CARGA = 5 * 365
CONTRATOS_MESES = 24
# A rodada leva ~5 s por requisição: 2 h cobrem com folga até a carga inicial de 1.000.
TRAVA_CONTRATOS = timedelta(hours=2)


def _criar_cliente_contratos(limite: int) -> ClienteContratosPNCP:
    return ClienteContratosPNCP(criar_http_contratos(), limite_requisicoes=limite)


def _criterios_contrato(criterios: Criterios) -> CriteriosContrato:
    """Linhas do filtro mais os termos de `[contratos.linhas]`; extras e exclusões."""
    linhas = {
        nome: [*termos, *criterios.contratos_linhas.get(nome, [])]
        for nome, termos in criterios.linhas.items()
    }
    return CriteriosContrato(
        linhas=linhas,
        ufs=criterios.ufs,
        extras=criterios.contratos_extras,
        exclusoes=criterios.contratos_exclusoes,
        exclusoes_fracas=criterios.contratos_exclusoes_fracas,
    )


CONTRATOS_TCEPE_LIMITE = 40  # requisições de contratada por rodada (uma por contrato)
TRAVA_CONTRATOS_TCEPE = timedelta(hours=1)


def _criar_cliente_tcepe_contratos() -> ClienteTcepe:
    return ClienteTcepe(criar_http_tcepe(), pausa_s=PAUSA_TCEPE_CONTRATOS)


def _rodar_contratos_tcepe(sessao: Session, criterios: Criterios, hoje: date, limite: int) -> int:
    """Contratos da Compesa pelo TCE-PE (uma chamada) e a contratada de até `limite` deles."""
    filtro = _criterios_contrato(criterios)
    try:
        with trava_fonte(sessao, FONTE_CONTRATOS_TCEPE, TRAVA_CONTRATOS_TCEPE) as obtida:
            if not obtida:
                typer.echo("contratos tcepe-compesa: já em andamento noutro processo")
                return 0
            cliente = _criar_cliente_tcepe_contratos()
            try:
                resumo = coletar_compesa(sessao, cliente, filtro, _agora, limite, hoje)
            finally:
                cliente.fechar()
    except Exception:  # Ctrl+C (BaseException) continua parando o processo
        sessao.rollback()
        logger.exception("contratos_tcepe_erro_inesperado")
        typer.echo("contratos tcepe-compesa: erro inesperado (veja o log)")
        return 1
    typer.echo(
        f"contratos tcepe-compesa: {resumo.lidos} instrumentos lidos, {resumo.gravados} "
        f"gravados, {resumo.apagados} apagados, {resumo.contratadas} contratadas lidas, "
        f"{resumo.falhas} falhas"
    )
    return resumo.falhas


def _rodar_contratos(
    sessao: Session, criterios: Criterios, hoje: date, dias: int, limite: int, termos: int
) -> int:
    """Contratos do PNCP: dias de publicação pendentes, depois os termos; devolve as falhas.

    Os dias novos (de ontem até `dias` atrás) entram no checkpoint; a varredura segue também os
    pendentes mais antigos (a carga inicial em fatias). `termos` requisições do `limite` ficam
    reservadas para os termos dos contratos que vencem perto.
    """
    filtro = _criterios_contrato(criterios)
    try:
        with trava_fonte(sessao, FONTE_CONTRATOS, TRAVA_CONTRATOS) as obtida:
            if not obtida:
                typer.echo("contratos: já em andamento noutro processo")
                return 0
            novos = planejar_dias(
                sessao, [hoje - timedelta(days=n) for n in range(1, dias + 1)], _agora()
            )
            cliente = _criar_cliente_contratos(max(0, limite - termos))
            try:
                resumo = coletar_dias(sessao, cliente, filtro, _agora)
                # PNCP recusando /contratos (429, 5xx): a rodada não insiste nos /termos.
                if not resumo.falhas:
                    cliente.limite = limite
                    consultar_termos(sessao, cliente, hoje, CONTRATOS_MESES, termos, _agora, resumo)
            finally:
                cliente.fechar()
    except Exception:  # Ctrl+C (BaseException) continua parando o processo
        sessao.rollback()
        logger.exception("contratos_erro_inesperado")
        typer.echo("contratos: erro inesperado (veja o log)")
        return 1
    typer.echo(
        f"contratos: {novos} dias novos, {resumo.dias_concluidos} dias concluídos, "
        f"{resumo.paginas} páginas, {resumo.lidos} lidos, {resumo.gravados} gravados, "
        f"{resumo.termos_consultados} termos, {resumo.dias_pendentes} dias pendentes, "
        f"{cliente.requisicoes} requisições"
        + (" (orçamento da rodada esgotado)" if resumo.orcamento_esgotado else "")
    )
    return resumo.falhas


def _coletar(sessao: Session, cliente: ClientePNCP) -> int:
    """Coleta as janelas pendentes; devolve quantas falharam. Cada página vai para a outbox."""
    resumo = coletar_pendentes(sessao, cliente, _agora())
    typer.echo(
        f"coleta: {resumo.concluidas} concluídas, {resumo.falhas} falhas, "
        f"{resumo.divididas} divididas, {resumo.registros} registros"
    )
    return resumo.falhas


def _medir_frescor(sessao: Session, fontes: list[str]) -> dict[str, float]:
    """`FrescorHoras` de cada fonte (a fonte é propriedade, não dimensão) e o log por fonte.

    Medir nunca derruba a execução: erro vira log, a sessão volta limpa e nada é medido.
    """
    horas = _frescor(sessao, fontes)
    for fonte, valor in horas.items():
        logger.info("frescor_medido", extra={"fonte": fonte, "horas": valor})
        metricas.registrar("FrescorHoras", valor, propriedades={"fonte": fonte})
    return horas


def _frescor(sessao: Session, fontes: list[str]) -> dict[str, float]:
    try:
        horas = frescor_por_fonte(sessao, _agora(), fontes)
        sessao.rollback()  # só leitura: não deixa transação aberta durante a coleta
    except Exception:
        sessao.rollback()
        logger.exception("frescor_erro")
        return {}
    return dict(horas)


def _limpar_paginas_na_rodada(sessao: Session, dias_texto: str) -> None:
    """Retenção das páginas brutas no fim da rodada; um erro vira log e não falha a coleta.

    Os lotes commitados antes de um erro ficam apagados (cada lote é seguro sozinho).
    """
    try:
        dias = int(dias_texto)
        if dias < 1:
            raise ValueError
    except ValueError:
        logger.error("limpeza_paginas_config_invalida", extra={"retencao_dias": dias_texto})
        typer.echo(f"paginas brutas: retencao invalida ({dias_texto!r}), limpeza pulada")
        return
    try:
        resumo = limpar_paginas(sessao, _agora(), dias=dias)
    except Exception:
        logger.exception("limpeza_paginas_erro")
        _desfazer(sessao)
        return
    typer.echo(f"paginas brutas: {resumo.linhas} apagadas (~{_mb(resumo.bytes_estimados)} MB)")


def _medir_banco(sessao: Session) -> None:
    """Tamanho do banco e das maiores tabelas no log; medir nunca derruba a execução."""
    try:
        medir_banco(sessao)
    except Exception:
        logger.exception("banco_tamanho_erro")
        _desfazer(sessao)


def _desfazer(sessao: Session) -> None:
    """Rollback que não levanta: com a conexão caída, o próprio rollback pode falhar."""
    try:
        sessao.rollback()
    except Exception:
        logger.exception("rollback_erro")


def _mb(bytes_: int) -> str:
    return f"{bytes_ / 1024 / 1024:.1f}"


def _encerrar(coleta: int = 0, relay: int = 0, fila: int = 0) -> None:
    """Imprime a única linha `resultado:` da execução, por último, e sai com 1 se houve falha.

    A linha é contada pelo filtro de log `radar-coletor-execucoes` em infra/prod/coletor.tf
    (alarme `radar-coletor-nao-rodou`); não a remova.
    """
    total = coleta + relay + fila
    typer.echo(
        f"resultado: {total} falhas (coleta {coleta}, relay {relay}, fila {fila})"
        if total
        else "resultado: sem falhas"
    )
    if total:
        raise typer.Exit(code=1)


def _sair_sem_resultado(falhas: int) -> None:
    """Sai com 1 se houve falha, sem a linha `resultado:` (só a coleta e o relay a imprimem).

    `analisar` roda na família do coletor e escreve no mesmo log group: um `resultado:` dele
    contaria como execução do coletor e calaria o alarme `radar-coletor-nao-rodou`.
    """
    if falhas:
        raise typer.Exit(code=1)


@app.command()
def versao() -> None:
    """Mostra a versão instalada."""
    typer.echo(__version__)


@app.command("carga-inicial")
def carga_inicial(
    dias: Annotated[int, typer.Option(min=1, help="Quantos dias anteriores a hoje coletar.")] = 30,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Planeja janelas de publicação dos últimos dias, coleta e publica na fila.

    Coleta o PNCP aqui mesmo: não rode contra o banco de produção (sai com 2 se alguma
    janela tem lease vivo).
    """
    configurar_logs()
    criterios = carregar_criterios(config)
    _recusar_pncp_com_lease_vivo()
    hoje = _agora().date()
    fila = _criar_fila(fontes_retrato())
    with telemetria_do_processo("radar-coletor"), _criar_sessao() as sessao:

        def coletar() -> int:
            novas = planejar_janelas(
                sessao, "publicacao", hoje - timedelta(days=dias), hoje - timedelta(days=1),
                criterios.modalidades_coleta,
            )  # fmt: skip
            typer.echo(f"janelas novas: {novas}")
            return _coletar(sessao, _criar_cliente())

        falhas = _com_fila(sessao, fila, coletar)
    _encerrar(*falhas)


@app.command()
def atualizar(
    lookback: Annotated[int, typer.Option(min=0, help="Dias de recuo até hoje.")] = 10,
    config: OpcaoConfig = ARQUIVO_CONFIG,
    fontes: Annotated[
        str | None,
        typer.Option(
            "--fontes",
            help="Fontes separadas por vírgula, ex.: pncp,sanepar,dae_jundiai,pncp_contratos"
            " (padrão: todas menos pncp_contratos e tcepe_compesa, que só rodam quando"
            " pedidas).",
        ),
    ] = None,
    contratos_dias: Annotated[
        int, typer.Option(min=1, help="pncp_contratos: dias de publicação de recuo.")
    ] = CONTRATOS_DIAS,
    contratos_limite: Annotated[
        int, typer.Option(min=1, help="pncp_contratos: requisições por rodada.")
    ] = CONTRATOS_LIMITE,
    contratos_termos: Annotated[
        int, typer.Option(min=0, help="pncp_contratos: requisições reservadas aos termos.")
    ] = CONTRATOS_TERMOS,
    limpar: Annotated[
        bool,
        typer.Option(
            "--limpar-paginas/--sem-limpar-paginas",
            envvar="RADAR_LIMPAR_PAGINAS",
            help="Depois da coleta, apaga as páginas brutas do PNCP fora da retenção.",
        ),
    ] = False,
    # Texto, não int: um valor ruim na task não pode derrubar a coleta (só vale com a limpeza
    # ligada, e lá vira log de erro).
    retencao_dias: Annotated[
        str,
        typer.Option(
            "--retencao-dias",
            envvar="RADAR_RETENCAO_PAGINAS_DIAS",
            help="Dias de páginas brutas mantidos pela limpeza (inteiro >= 1).",
        ),
    ] = str(RETENCAO_PADRAO_DIAS),
) -> None:
    """Atualiza o PNCP (janelas do recuo até hoje) e lê o retrato das outras fontes.

    O PNCP é coletado aqui mesmo (laço local): não o inclua contra o banco de produção, onde
    quem coleta é a Lambda (`radar planejar`). Com o PNCP incluído e alguma janela com lease
    vivo, sai com 2 sem coletar nada. No fim mede o tamanho do banco (log `banco_tamanho`,
    aviso `banco_perto_do_limite` acima de 400 MB); com `--limpar-paginas` (ou
    `RADAR_LIMPAR_PAGINAS=true`), antes disso aplica a retenção de `radar manutencao
    limpar-paginas`.
    """
    retratos = fontes_retrato()
    escolhidas = _escolher_fontes(
        fontes, ["pncp", *retratos, FONTE_CONTRATOS, FONTE_CONTRATOS_TCEPE]
    )
    if fontes is None:  # os contratos só rodam quando pedidos (varredura cara do PNCP)
        escolhidas.remove(FONTE_CONTRATOS)
        escolhidas.remove(FONTE_CONTRATOS_TCEPE)
    configurar_logs()
    criterios = carregar_criterios(config)
    if "pncp" in escolhidas:
        _recusar_pncp_com_lease_vivo()
    hoje = _agora().date()
    fila = _criar_fila(retratos)
    # Frescor do PNCP sempre (quem coleta é a Lambda; medir daqui não depende dela) e das
    # fontes de retrato escolhidas: uma fonte fora da nuvem (a Compesa) mediria 9999 h todo
    # dia e o alarme de frescor dispararia sem nada errado.
    # Os contratos não viram edital: ficam fora do frescor (e do alarme dele).
    sem_frescor = ("pncp", FONTE_CONTRATOS, FONTE_CONTRATOS_TCEPE)
    medidas = ["pncp", *(n for n in escolhidas if n not in sem_frescor)]
    with telemetria_do_processo("radar-coletor"):
        ok = False
        try:
            with _criar_sessao() as sessao:

                def coletar() -> int:
                    falhas = 0
                    if "pncp" in escolhidas:
                        falhas += _rodar_pncp(sessao, criterios, hoje, lookback)
                    for nome in escolhidas:
                        if nome in retratos:
                            falhas += _rodar_retrato(sessao, retratos[nome])
                    if FONTE_CONTRATOS in escolhidas:
                        falhas += _rodar_contratos(
                            sessao, criterios, hoje, contratos_dias, contratos_limite,
                            contratos_termos,
                        )  # fmt: skip
                    if FONTE_CONTRATOS_TCEPE in escolhidas:
                        falhas += _rodar_contratos_tcepe(
                            sessao, criterios, hoje, CONTRATOS_TCEPE_LIMITE
                        )
                    return falhas

                _medir_frescor(sessao, medidas)
                falhas = _com_fila(sessao, fila, coletar)
                _medir_frescor(sessao, medidas)
                if limpar:
                    _limpar_paginas_na_rodada(sessao, retencao_dias)
                _medir_banco(sessao)
            ok = not sum(falhas)
        finally:
            metricas.registrar("ExecucaoOk", 1 if ok else 0)
    _encerrar(*falhas)


@app_contratos.command("atualizar")
def contratos_atualizar(
    dias: Annotated[
        int, typer.Option(min=1, help="Dias de publicação de recuo (ontem para trás).")
    ] = CONTRATOS_DIAS,
    limite: Annotated[int, typer.Option(min=1, help="Requisições da rodada.")] = CONTRATOS_LIMITE,
    termos: Annotated[
        int, typer.Option(min=0, help="Requisições reservadas aos termos.")
    ] = CONTRATOS_TERMOS,
    tcepe_compesa: Annotated[
        bool,
        typer.Option(
            "--tcepe-compesa/--sem-tcepe-compesa",
            help="Também lê os contratos da Compesa no TCE-PE (desligado por padrão).",
        ),
    ] = False,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Rodada diária dos contratos (agenda própria às 02:30, longe da coleta do PNCP).

    Põe os dias novos no checkpoint e lê, com paciência, os pendentes (os novos e os da carga
    inicial, do mais novo ao mais antigo) até o limite; depois os termos. Não imprime a linha
    `resultado:` (não conta no alarme do coletor).
    """
    configurar_logs()
    criterios = carregar_criterios(config)
    with telemetria_do_processo("radar-contratos"), _criar_sessao() as sessao:
        hoje = _agora().date()
        falhas = _rodar_contratos(sessao, criterios, hoje, dias, limite, termos)
        if tcepe_compesa:
            falhas += _rodar_contratos_tcepe(sessao, criterios, hoje, CONTRATOS_TCEPE_LIMITE)
    _sair_sem_resultado(falhas)


@app_contratos.command("tcepe-compesa")
def contratos_tcepe_compesa(
    limite: Annotated[
        int,
        typer.Option(min=0, help="Requisições de contratada (uma por contrato) nesta rodada."),
    ] = CONTRATOS_TCEPE_LIMITE,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Contratos da Compesa (que não publica no PNCP) pelos dados abertos do TCE-PE.

    Uma chamada traz todos os instrumentos da Compesa; ficam os contratos em execução que
    casam com as linhas do filtro de contratos, na mesma tabela e página dos do PNCP (fonte
    "TCE-PE"). Depois lê a contratada dos que vencem antes, até `--limite` requisições (2 s
    entre elas). Com `--limite 0` só os contratos. Não imprime a linha `resultado:`.
    """
    configurar_logs()
    criterios = carregar_criterios(config)
    with telemetria_do_processo("radar-contratos"), _criar_sessao() as sessao:
        falhas = _rodar_contratos_tcepe(sessao, criterios, _agora().date(), limite)
    _sair_sem_resultado(falhas)


@app_contratos.command("carregar")
def contratos_carregar(
    dias: Annotated[
        int,
        typer.Option(
            min=1, max=3650, help="Dias de publicação anteriores a hoje (padrão: 5 anos)."
        ),
    ] = CONTRATOS_DIAS_CARGA,
    limite: Annotated[int, typer.Option(min=0, help="Requisições desta rodada.")] = 400,
    termos: Annotated[int, typer.Option(min=0, help="Requisições reservadas aos termos.")] = 50,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Carga inicial em fatias: põe os dias no checkpoint e lê até o limite da rodada.

    Padrão de 5 anos: contrato de serviço contínuo publicado há anos e prorrogado ainda vence
    na janela. Um dia útil tem ~19 páginas de 500; 5 anos são dezenas de milhares de
    requisições, então o que não couber fica pendente e a rodada diária (`contratos atualizar`,
    02:30) continua, do dia mais novo ao mais antigo. Com `--limite 0` só planeja os dias.
    """
    configurar_logs()
    criterios = carregar_criterios(config)
    with telemetria_do_processo("radar-contratos"), _criar_sessao() as sessao:
        falhas = _rodar_contratos(sessao, criterios, _agora().date(), dias, limite, termos)
    _sair_sem_resultado(falhas)


@app_manutencao.command("limpar-paginas")
def manutencao_limpar_paginas(
    dias: Annotated[
        int, typer.Option("--dias", min=1, help="Dias de páginas brutas mantidos.")
    ] = RETENCAO_PADRAO_DIAS,
    simular: Annotated[
        bool, typer.Option("--dry-run", help="Só conta o que seria apagado.")
    ] = False,
    lote: Annotated[
        int, typer.Option("--lote", min=1, help="Linhas por DELETE (um commit por lote).")
    ] = LOTE_PADRAO,
) -> None:
    """Apaga as páginas brutas do PNCP que ninguém mais lê e mostra o tamanho do banco.

    Fica: o que foi coletado nos últimos `--dias`, toda página ainda não processada e toda
    página de janela que não está concluída ou tem lease vivo. As de retrato têm limpeza
    própria (no processamento). O `DELETE` não encolhe o arquivo: o espaço é reusado.
    """
    configurar_logs()
    with _criar_sessao() as sessao:
        resumo = limpar_paginas(sessao, _agora(), dias=dias, lote=lote, simular=simular)
        verbo = "seriam apagadas" if simular else f"apagadas em {resumo.lotes} lotes"
        typer.echo(
            f"paginas brutas: {resumo.linhas} {verbo} "
            f"(~{_mb(resumo.bytes_estimados)} MB de conteúdo)"
        )
        tamanho = medir_banco(sessao)
    typer.echo(f"banco: {_mb(tamanho.total_bytes)} MB")
    for nome, bytes_ in tamanho.tabelas:
        typer.echo(f"  {nome}: {_mb(bytes_)} MB")
    if tamanho.perto_do_limite:
        typer.echo("aviso: banco acima de 400 MB (o plano grátis do Neon tem 512 MB)")


@app.command()
def processar() -> None:
    """Coleta as janelas pendentes e publica a outbox na fila (o consumidor registra).

    Coleta o PNCP aqui mesmo: sai com 2 se alguma janela tem lease vivo.
    """
    configurar_logs()
    _recusar_pncp_com_lease_vivo()
    fila = _criar_fila(fontes_retrato())
    with telemetria_do_processo("radar-coletor"), _criar_sessao() as sessao:
        falhas = _com_fila(sessao, fila, lambda: _coletar(sessao, _criar_cliente()))
    _encerrar(*falhas)


@app.command()
def publicar() -> None:
    """Publica a outbox pendente na fila e apaga as linhas publicadas há mais de 7 dias."""
    configurar_logs()
    fila = _criar_fila(fontes_retrato())
    with _criar_sessao() as sessao:
        falhas = _publicar(sessao, fila)
        apagadas = limpar_outbox(sessao, _agora())
    typer.echo(f"outbox: {apagadas} publicadas antigas apagadas")
    _encerrar(relay=falhas, fila=_falhas_da_fila(fila))


@app.command()
def planejar(
    recuo: Annotated[int, typer.Option(min=0, help="Dias de recuo até hoje.")] = 10,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Planeja as janelas de atualização do PNCP e enfileira a coleta (como o planejador).

    Com a fila local, a cadeia inteira de fatias roda aqui mesmo, janela por janela.
    """
    configurar_logs()
    criterios = carregar_criterios(config)
    fila = _criar_fila(fontes_retrato(), coletar_janelas=True)
    with _criar_sessao() as sessao:
        novas, enfileiradas = planejar_e_enfileirar(sessao, criterios, _agora().date(), recuo)
        typer.echo(f"janelas novas: {novas}, enfileiradas: {enfileiradas}")
        falhas = _publicar(sessao, fila)
    _encerrar(relay=falhas, fila=_falhas_da_fila(fila))


def _atributos_da_fila(cliente: Any, url: str, *nomes: str) -> dict[str, str]:
    resposta = cliente.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn", *nomes])
    return dict(resposta["Attributes"])


@app.command("reprocessar-falhas")
def reprocessar_falhas(
    fila: Annotated[
        str, typer.Option("--fila", help="editais (radar-editais) ou janelas (radar-janelas).")
    ] = "editais",
) -> None:
    """Devolve as mensagens da fila de falhas (DLQ) para a fila principal. Só com SQS."""
    if fila not in ("editais", "janelas"):
        typer.echo(f"fila inválida: {fila!r}; use editais ou janelas", err=True)
        raise typer.Exit(code=2)
    configurar_logs()
    config = obter_config()
    if config.fila != "sqs":
        typer.echo(
            "reprocessar-falhas só funciona com RADAR_FILA=sqs (a fila local não tem DLQ)",
            err=True,
        )
        raise typer.Exit(code=2)
    if fila == "janelas":
        principal, dlq_url = config.fila_janelas_url, config.fila_janelas_falhas_url
        variaveis = "RADAR_FILA_JANELAS_URL e RADAR_FILA_JANELAS_FALHAS_URL"
    else:
        principal, dlq_url = config.fila_url, config.fila_falhas_url
        variaveis = "RADAR_FILA_URL e RADAR_FILA_FALHAS_URL"
    if not principal or not dlq_url:
        typer.echo(f"defina {variaveis}", err=True)
        raise typer.Exit(code=2)
    cliente = _criar_cliente_sqs(principal)
    dlq = _atributos_da_fila(cliente, dlq_url, "ApproximateNumberOfMessages")
    quantas = int(dlq.get("ApproximateNumberOfMessages", "0"))
    if quantas == 0:
        typer.echo("nenhuma mensagem na fila de falhas")
        return
    destino = _atributos_da_fila(cliente, principal)["QueueArn"]
    # Uma coletar_janela devolvida traz o lote dela: se a janela já andou, sai obsoleta.
    handle = FilaSQS(principal, cliente).mover_falhas(dlq["QueueArn"], destino)
    typer.echo(f"{quantas} mensagens sendo movidas para a fila principal (tarefa {handle})")


@app.command()
def auditar(
    endpoint: Annotated[str, typer.Option(help="publicacao ou atualizacao.")] = "publicacao",
    dias: Annotated[
        int | None,
        typer.Option(min=1, help="Janela auditada, em dias (padrão: 30; atualizacao: 10)."),
    ] = None,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Confere a cobertura do PNCP, o último retrato de cada fonte e o que está parado na fila."""
    if endpoint not in ("publicacao", "atualizacao"):
        typer.echo(f"endpoint inválido: {endpoint!r}; use publicacao ou atualizacao", err=True)
        raise typer.Exit(code=2)
    if dias is None:
        dias = 10 if endpoint == "atualizacao" else 30
    configurar_logs()
    criterios = carregar_criterios(config)
    hoje = _agora().date()
    fim = hoje if endpoint == "atualizacao" else hoje - timedelta(days=1)
    inicio = hoje - timedelta(days=dias)
    agora = _agora()
    with telemetria_do_processo("radar-coletor"), _criar_sessao() as sessao:
        # Manual: só imprime. A métrica (e o alarme) é do `atualizar` agendado; um auditar
        # avulso não deve disparar nem calar o alarme de frescor.
        frescor = _frescor(sessao, ["pncp", *fontes_retrato()])
        auditoria = auditar_cobertura(sessao, endpoint, inicio, fim, criterios.modalidades_coleta)
        retratos = [(f.nome, ultimo_retrato(sessao, f.nome)) for f in fontes_retrato().values()]
        pendentes, mais_velha = pendencias_outbox(sessao)
        paradas = paginas_publicadas_sem_processar(sessao, agora - ATRASO_MAXIMO_FILA)
        sem_processar = retratos_sem_processar(sessao)
        paradas_janela = janelas_paradas(sessao, agora - IDADE_MAXIMA_JANELA)
    for fonte, valor in frescor.items():
        typer.echo(f"frescor {fonte}: {valor:.1f} h")
    typer.echo(f"esperadas: {auditoria.esperadas}")
    typer.echo(f"concluidas: {auditoria.concluidas}")
    typer.echo(f"faltando: {len(auditoria.faltando)}")
    for dia, modalidade in auditoria.faltando:
        typer.echo(f"  {dia:%Y-%m-%d} modalidade {modalidade}")
    typer.echo(f"falhas: {len(auditoria.falhas)}")
    for dia, modalidade, erro, proxima, total in auditoria.falhas:
        typer.echo(f"  {dia:%Y-%m-%d} modalidade {modalidade} ({_onde(proxima, total)}): {erro}")
    typer.echo(f"janelas em andamento há mais de 6 h: {len(paradas_janela)}")
    for parada in paradas_janela:
        typer.echo(
            f"  {parada.dia:%Y-%m-%d} modalidade {parada.modalidade}"
            f" ({_onde(parada.proxima_pagina, parada.total_paginas)})"
        )
    retratos_ruins = 0
    for nome, info in retratos:
        if info is None:
            typer.echo(f"retrato {nome}: nenhum")
            retratos_ruins += 1
            continue
        linha = (
            f"retrato {nome}: {info.status} em {info.iniciado_em.astimezone(FUSO):%Y-%m-%d %H:%M}"
            f", {info.registros} registros"
        )
        if info.status != "concluido":
            linha += f": {info.erro}"
            retratos_ruins += 1
        elif agora - info.iniciado_em > IDADE_MAXIMA_RETRATO:
            linha += " (mais de 36 h)"
            retratos_ruins += 1
        typer.echo(linha)
    linha = f"outbox pendente: {pendentes}"
    if mais_velha is not None:
        linha += f" (a mais velha de {mais_velha.astimezone(FUSO):%Y-%m-%d %H:%M})"
    typer.echo(linha)
    typer.echo(f"páginas publicadas sem processar há mais de 1 h: {paradas}")
    if retratos or sem_processar:  # sem fontes de retrato, a saída do PNCP não muda
        typer.echo(f"retratos concluídos sem processar: {sem_processar}")
    fila_parada = pendentes or paradas or sem_processar or paradas_janela
    problemas = {
        "faltando": len(auditoria.faltando),
        "falhas": len(auditoria.falhas),
        "retratos_ruins": retratos_ruins,
        "outbox_pendente": pendentes,
        "paginas_paradas": paradas,
        "retratos_sem_processar": sem_processar,
        "janelas_paradas": len(paradas_janela),
    }
    if auditoria.faltando or auditoria.falhas or retratos_ruins or fila_parada:
        # O alarme "radar-auditoria-falhou" conta este evento (infra/prod/coletor.tf).
        logger.warning("auditoria_falhou", extra={"endpoint": endpoint, **problemas})
        raise typer.Exit(code=1)
    logger.info("auditoria_ok", extra={"endpoint": endpoint})


def _onde(proxima: int, total: int | None) -> str:
    """Onde a janela parou: a próxima página e o total (desconhecido antes da página 1)."""
    return f"página {proxima}/{total if total is not None else '?'}"


def _linha(edital: EditalResumo) -> str:
    encerramento = (
        f"{edital.data_encerramento_proposta:%d/%m %H:%M}"
        if edital.data_encerramento_proposta
        else "-"
    )
    objeto = edital.objeto.replace("\n", " ")[:80]
    return (
        f"{encerramento:<11}  {edital.uf or '-':<2}  {','.join(edital.linhas):<20}  "
        f"{edital.orgao_nome[:40]:<40}  {objeto}"
    )


@app.command()
def filtrar(
    todos: Annotated[bool, typer.Option("--todos", help="Inclui editais já encerrados.")] = False,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Lista os editais que casam com os critérios."""
    configurar_logs()
    criterios = carregar_criterios(config)
    with _criar_sessao() as sessao:
        editais = filtrar_editais(sessao, criterios, _agora(), somente_abertos=not todos)
    typer.echo(f"{'ENCERRA':<11}  UF  {'LINHAS':<20}  {'ORGAO':<40}  OBJETO")
    for edital in editais:
        typer.echo(_linha(edital))
    typer.echo(f"{len(editais)} editais")


def _exigir_chave_se_claude_api(modelo: str) -> None:
    """Modelo pela API da Anthropic sem chave: sai com código 2 antes de baixar documentos (sem
    isso cada edital da rodada falharia depois do download)."""
    from radar.analise import PREFIXO_CLAUDE_API, ChaveAnthropicAusente, chave_anthropic

    if not modelo.startswith(PREFIXO_CLAUDE_API):
        return
    try:
        chave_anthropic()
    except ChaveAnthropicAusente as erro:
        typer.echo(str(erro), err=True)
        raise typer.Exit(code=2) from erro


def _versao_configurada(caminho_ia: Path, config_ia: "ConfigIA") -> str:
    """A versão da análise da rodada de produção (`versao_prompt_configurada`); seção
    `[verificacao]` ou `[arbitragem_conflitos]` quebrada sai com 2 e a mensagem, sem traceback."""
    from radar.analise import versao_prompt_configurada

    try:
        return versao_prompt_configurada(caminho_ia, config_ia)
    except (KeyError, TypeError, ValueError, ArithmeticError) as erro:
        typer.echo(f"ia.toml inválido ({caminho_ia}): {erro}", err=True)
        raise typer.Exit(code=2) from erro


def _criar_provedor_ia(config: "ConfigIA") -> "Provedor":
    from radar.analise import ProvedorRoteado

    return ProvedorRoteado(config)


def _criar_documentos_compesa() -> "DocumentosCompesa":
    from radar.analise import criar_documentos_compesa

    return criar_documentos_compesa()


def _criar_documentos_caesb() -> "DocumentosCaesb":
    from radar.analise import criar_documentos_caesb

    return criar_documentos_caesb()


def _criar_cliente_sanepar() -> "ClienteArquivosPNCP":
    from radar.analise import criar_cliente_sanepar

    return criar_cliente_sanepar()


def _criar_cliente_arquivos() -> "ClienteArquivosPNCP":
    from radar.analise import ClienteArquivosPNCP, criar_http_arquivos

    return ClienteArquivosPNCP(criar_http_arquivos())


# Quantos editais abertos o `analisar` considera antes de cortar no limite da rodada.
CANDIDATOS_ANALISE = 1000
# Não começa edital novo depois disto (a agenda é diária; o resto fica para amanhã).
ORCAMENTO_RODADA_S = 30 * 60
# Lease em trava_fonte: uma rodada de análise por vez (agendada e manual não se sobrepõem).
# Renovado a cada edital; precisa cobrir um edital inteiro (até 3 downloads de 180 s, a
# extração e os pedidos ao Bedrock).
TRAVA_ANALISE = "analise"
DURACAO_TRAVA_ANALISE = timedelta(minutes=60)
_relogio_rodada = time.monotonic


# Vagas da rodada reservadas para a Sanepar: os editais de obra dela ficam abertos por semanas e,
# na ordem por encerramento, perderiam sempre para os pregões do PNCP que fecham antes.
RESERVA_SANEPAR = 3


def _candidatos_por_fonte(
    abertos: list[EditalResumo], fontes: tuple[str, ...]
) -> list[EditalResumo]:
    """Até RESERVA_SANEPAR da Sanepar primeiro, depois o resto das `fontes` por encerramento."""
    analisaveis = [e for e in abertos if e.fonte in fontes]
    reservados = [e for e in analisaveis if e.fonte == "sanepar"][:RESERVA_SANEPAR]
    ja = {(e.fonte, e.id_na_fonte) for e in reservados}
    return reservados + [e for e in analisaveis if (e.fonte, e.id_na_fonte) not in ja]


def _reanalise_que_ganha_primeiro(
    candidatos: list[EditalResumo], desatualizados: set[tuple[str, str]]
) -> list[EditalResumo]:
    """Quem já tem análise de outra versão do prompt e cuja fonte traz valor e município (a
    reanálise pouco acrescenta) vai para o fim; o resto mantém a ordem (edital novo e, na
    troca de versão, Sanepar e quem não tem valor ou município na fonte vêm antes)."""

    def ganha_pouco(e: EditalResumo) -> bool:
        tem_dados = e.valor_estimado is not None and e.valor_estimado > 0 and bool(e.municipio)
        return tem_dados and (e.fonte, e.id_na_fonte) in desatualizados

    return sorted(candidatos, key=ganha_pouco)


def _alvos_analise(
    sessao: Session,
    criterios: Criterios,
    edital: str | None,
    modelo: str,
    refazer: bool,
    limite: int,
    fontes: tuple[str, ...],
    verificacao: "ConfigVerificacao | None" = None,
    arbitragem: "ConfigArbitragem | None" = None,
) -> tuple[list["AlvoAnalise"], int]:
    """Os editais a analisar e quantos foram pulados por já terem análise."""
    from radar.analise import (
        AlvoAnalise,
        com_analise_desatualizada,
        ja_analisado,
        versao_prompt_atual,
    )

    versao = versao_prompt_atual(verificacao, arbitragem)
    if edital is not None:
        chave = separar_id_publico(edital)
        detalhe = None if chave is None else obter_edital(sessao, *chave, criterios)
        if detalhe is None:
            typer.echo(f"edital não encontrado: {edital}", err=True)
            raise typer.Exit(code=2)
        candidatos: list[EditalResumo] = [detalhe]
    else:
        abertos = filtrar_editais(
            sessao, criterios, _agora(), somente_abertos=True, limite=CANDIDATOS_ANALISE
        )
        candidatos = _reanalise_que_ganha_primeiro(
            _candidatos_por_fonte(abertos, fontes),
            com_analise_desatualizada(sessao, modelo, versao),
        )
    alvos: list[AlvoAnalise] = []
    pulados = 0
    for candidato in candidatos:
        if len(alvos) >= limite:
            break
        # Só o valor da fonte (> 0): o tirado do edital sai da própria análise. Os candidatos vêm
        # sem `modelo_analise`, então `valor_do_edital` é sempre falso aqui; é só uma guarda.
        valor = candidato.valor_estimado
        if candidato.valor_do_edital or (valor is not None and valor <= 0):
            valor = None
        alvo = AlvoAnalise(candidato.fonte, candidato.id_na_fonte, valor)
        if not refazer and ja_analisado(sessao, alvo, modelo, versao):
            pulados += 1
            continue
        if alvo.fonte in ("sanepar", "compesa", "caesb"):
            # Os documentos saem do bruto que a coleta guardou: anexos (Sanepar), número e
            # ZIP_ANEXOS (Compesa), documentos do detalhe (Caesb).
            bruto = bruto_do_edital(sessao, alvo.fonte, alvo.id_na_fonte)
            alvo = replace(alvo, bruto=bruto)
        alvos.append(alvo)
    return alvos, pulados


@app.command()
def analisar(
    limite: Annotated[
        int | None, typer.Option(min=1, help="Máximo de editais (padrão: config/ia.toml).")
    ] = None,
    modelo: Annotated[
        str | None, typer.Option(help="Id do modelo (padrão: modelo_padrao de config/ia.toml).")
    ] = None,
    edital: Annotated[
        str | None, typer.Option(help="Analisa só este id_publico, mesmo encerrado.")
    ] = None,
    refazer: Annotated[bool, typer.Option("--refazer", help="Ignora a análise existente.")] = False,
    fontes: Annotated[
        str,
        typer.Option(
            # dae_jundiai fica de fora de propósito (FONTES_ANALISADAS): analisar os PDFs
            # dela, baixados por postback, é trabalho futuro.
            help="Fontes separadas por vírgula (pncp, sanepar, compesa, caesb). A agenda da AWS "
            "pede as quatro."
        ),
    ] = "pncp,sanepar",
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Extrai as exigências dos editais abertos com IA e compara com o perfil."""
    from radar.analise import (
        FONTES_ANALISADAS,
        CacheBanco,
        Dependencias,
        DocumentosSanepar,
        ProvedorComCache,
        SemDocumentos,
        TetoAtingido,
        analisar_edital,
        carregar_config_arbitragem,
        carregar_config_ia,
        carregar_config_verificacao,
        criar_armazem,
        guarda_teto,
        preparar_perfil_da_rodada,
    )

    configurar_logs()
    fontes_pedidas = tuple(f.strip() for f in fontes.split(",") if f.strip())
    desconhecidas = sorted(set(fontes_pedidas) - set(FONTES_ANALISADAS))
    if not fontes_pedidas or desconhecidas:
        typer.echo(f"fontes sem análise: {', '.join(desconhecidas) or '(nenhuma)'}", err=True)
        raise typer.Exit(code=2)
    ambiente = obter_config()
    if ambiente.ia_provedor == "desligado":
        typer.echo("IA desligada: defina RADAR_IA_PROVEDOR=bedrock", err=True)
        raise typer.Exit(code=2)
    config_ia = carregar_config_ia(ambiente.config_ia)
    modelo = modelo or config_ia.modelo_padrao
    if modelo not in config_ia.modelos:
        typer.echo(f"modelo fora de config/ia.toml: {modelo}", err=True)
        raise typer.Exit(code=2)
    if config_ia.preco(modelo).so_avaliacao:
        typer.echo(f"modelo só de avaliação (radar avaliar): {modelo}", err=True)
        raise typer.Exit(code=2)
    _exigir_chave_se_claude_api(modelo)
    try:
        # A família é comparada com o modelo que de fato extrai nesta rodada (`--modelo`).
        verificacao = carregar_config_verificacao(ambiente.config_ia, config_ia, modelo)
    except ValueError as erro:
        typer.echo(f"config da verificação cruzada inválida: {erro}", err=True)
        raise typer.Exit(code=2) from erro
    try:
        arbitragem = carregar_config_arbitragem(ambiente.config_ia, config_ia)
    except ValueError as erro:
        typer.echo(f"config da arbitragem de conflitos inválida: {erro}", err=True)
        raise typer.Exit(code=2) from erro
    criterios = carregar_criterios(config)
    analisados = falhas = adiados = sem_documentos = 0
    teto = False
    dono = uuid4()
    # Span raiz da rodada e um filho por edital. Atributos só com contagens, ids e desfechos:
    # nunca texto do edital nem da resposta do modelo (exceções também não entram no span).
    with (
        telemetria_do_processo("radar-analisador"),
        tracer().start_as_current_span(
            "analise.rodada",
            context=Context(),
            attributes={"radar.analise.modelo": modelo},
            record_exception=False,
            set_status_on_exception=False,
        ) as rodada,
    ):
        ok = False
        try:
            with _criar_sessao() as sessao:
                if not obter_trava(sessao, TRAVA_ANALISE, dono, DURACAO_TRAVA_ANALISE):
                    # Não é falha: a outra rodada está fazendo o trabalho. Sem "resultado:".
                    typer.echo("analise: outra rodada de análise em andamento; nada feito")
                    ok = True
                    return
                try:
                    # O perfil da rodada (o do banco, se há; senão a origem configurada), com
                    # a carga inicial e a recomparação pendente, e o resumo dele para o painel:
                    # tudo antes de alvos e rede (`radar.analise.perfil_banco`).
                    perfil = preparar_perfil_da_rodada(sessao, ambiente.config_perfil, _agora())
                    alvos, pulados = _alvos_analise(
                        sessao,
                        criterios,
                        edital,
                        modelo,
                        refazer,
                        limite or config_ia.max_editais_por_rodada,
                        fontes_pedidas,
                        verificacao,
                        arbitragem,
                    )
                    sessao.rollback()  # só leitura: nada aberto durante rede e Bedrock
                    # O cache no banco commita cada resposta paga na hora, em conexão própria:
                    # o gasto da rodada já entra no do mês, e um edital que falha não o apaga.
                    provedor = ProvedorComCache(
                        _criar_provedor_ia(config_ia),
                        CacheBanco(sessao),
                        "gravar",
                        config_ia,
                        guarda_teto(sessao, config_ia, _agora, lambda: Decimal(0)),
                    )
                    cliente = _criar_cliente_arquivos()
                    documentos_sanepar = DocumentosSanepar(_criar_cliente_sanepar())
                    documentos_compesa = (
                        _criar_documentos_compesa() if "compesa" in fontes_pedidas else None
                    )
                    documentos_caesb = (
                        _criar_documentos_caesb() if "caesb" in fontes_pedidas else None
                    )
                    dep = Dependencias(
                        cliente_arquivos=cliente,
                        documentos_sanepar=documentos_sanepar,
                        documentos_compesa=documentos_compesa,
                        documentos_caesb=documentos_caesb,
                        armazem=criar_armazem(ambiente.documentos),
                        provedor=provedor,
                        config=config_ia,
                        perfil=perfil,
                        modelo=modelo,
                        verificacao=verificacao,
                        arbitragem=arbitragem,
                        prazo_extracao_max_s=ambiente.prazo_extracao_max_s,
                        orcamento_documentos_s=ambiente.orcamento_documentos_edital_s,
                    )
                    inicio = _relogio_rodada()
                    try:
                        for indice, alvo in enumerate(alvos):
                            if _relogio_rodada() - inicio > ORCAMENTO_RODADA_S:
                                adiados = len(alvos) - indice
                                typer.echo(
                                    f"orçamento de tempo da rodada esgotado: {adiados} editais "
                                    "ficam para a próxima"
                                )
                                break
                            if not obter_trava(sessao, TRAVA_ANALISE, dono, DURACAO_TRAVA_ANALISE):
                                typer.echo(
                                    "trava da análise perdida: rodada interrompida", err=True
                                )
                                falhas += 1
                                break
                            with tracer().start_as_current_span(
                                "analise.edital",
                                attributes={
                                    "radar.fonte": alvo.fonte,
                                    "radar.edital.id_na_fonte": alvo.id_na_fonte,
                                },
                                record_exception=False,
                                set_status_on_exception=False,
                            ) as span:
                                try:
                                    analisar_edital(sessao, alvo, dep, _agora())
                                except SemDocumentos:
                                    # Nada gravado: o edital volta na próxima rodada.
                                    span.set_attribute("radar.desfecho", "sem_documentos")
                                    logger.info(
                                        "analise_sem_documentos",
                                        extra={
                                            "fonte": alvo.fonte,
                                            "id_na_fonte": alvo.id_na_fonte,
                                        },
                                    )
                                    sem_documentos += 1
                                    continue
                                except TetoAtingido:
                                    span.set_attribute("radar.desfecho", "teto")
                                    teto = True
                                    typer.echo("teto mensal da IA atingido: rodada interrompida")
                                    break
                                except Exception as erro:  # um edital ruim não para a rodada
                                    # Só o tipo: a mensagem pode trazer texto do edital/modelo.
                                    span.set_attribute("radar.desfecho", "falha")
                                    span.set_status(StatusCode.ERROR, type(erro).__name__)
                                    sessao.rollback()
                                    logger.exception(
                                        "analise_falhou",
                                        extra={
                                            "fonte": alvo.fonte,
                                            "id_na_fonte": alvo.id_na_fonte,
                                        },
                                    )
                                    falhas += 1
                                    continue
                                span.set_attribute("radar.desfecho", "analisado")
                            analisados += 1
                    finally:
                        cliente.fechar()
                        documentos_sanepar.fechar()
                        if documentos_compesa is not None:
                            documentos_compesa.fechar()
                        if documentos_caesb is not None:
                            documentos_caesb.fechar()
                finally:
                    liberar_trava(sessao, TRAVA_ANALISE, dono)
            rodada.set_attributes(
                {
                    "radar.analise.alvos": len(alvos),
                    "radar.analise.analisados": analisados,
                    "radar.analise.pulados": pulados,
                    "radar.analise.falhas": falhas,
                    "radar.analise.adiados": adiados,
                    "radar.analise.sem_documentos": sem_documentos,
                    "radar.analise.teto": teto,
                    "radar.analise.custo_usd": float(provedor.custo_usd),
                }
            )
            if falhas or teto:
                rodada.set_status(StatusCode.ERROR, "teto" if teto else f"{falhas} falhas")
            ok = not (falhas or teto)
        except BaseException as erro:
            rodada.set_status(StatusCode.ERROR, type(erro).__name__)
            raise
        finally:
            metricas.registrar("ExecucaoOk", 1 if ok else 0)
    # A última linha da saída. Nunca "resultado:": o log group é o do coletor e essa linha
    # cala o alarme "não rodou".
    typer.echo(
        f"analise: {analisados} analisados, {pulados} pulados, {falhas} falhas, "
        f"US$ {provedor.custo_usd:.4f}, {sem_documentos} sem documentos"
    )
    _sair_sem_resultado(falhas + int(teto))


def _gravar_registros(sessao: Session, registros: list[dict[str, Any]]) -> int:
    """`gravar` da carga histórica: registra (sem commit) e conta inseridos + atualizados."""
    resultado = registrar(sessao, registros)
    return resultado.inseridos + resultado.atualizados


def _meses_a_refazer(valores: list[str]) -> set[date]:
    meses: set[date] = set()
    for valor in valores:
        try:
            ano, mes = valor.split("-")
            meses.add(date(int(ano), int(mes), 1))
        except ValueError:
            typer.echo(f"mês inválido (use AAAA-MM): {valor}", err=True)
            raise typer.Exit(code=2) from None
    return meses


@app_historico.command("carregar")
def historico_carregar(
    meses: Annotated[int, typer.Option(min=1, help="Quantos meses para trás.")] = 12,
    refazer_mes: Annotated[
        list[str] | None, typer.Option("--refazer-mes", help="Reabre este mês (AAAA-MM).")
    ] = None,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Carrega o histórico de editais do PNCP, só o que casa com o filtro. Retomável."""
    configurar_logs()
    criterios = carregar_criterios(config)
    termos = criterios.todos_os_termos()
    refazer = _meses_a_refazer(refazer_mes or [])
    with telemetria_do_processo("radar-historico"), _criar_sessao() as sessao:
        try:
            resumo = carregar_historico(
                sessao,
                _criar_cliente(),
                criterios.ufs,
                criterios.modalidades,
                meses_ate(_agora().date(), meses),
                termos,
                _gravar_registros,
                refazer=refazer,
            )
        except RuntimeError as erro:  # trava: outra carga em andamento
            typer.echo(f"historico: {erro}", err=True)
            raise typer.Exit(code=1) from None
    # Nunca "resultado:": o log group é o do coletor.
    typer.echo(
        f"historico: {resumo.combinacoes} combinações ({resumo.concluidas} concluídas, "
        f"{resumo.falhas} falhas), {resumo.paginas} páginas, {resumo.lidos} lidos, "
        f"{resumo.gravados} gravados"
    )
    _sair_sem_resultado(resumo.falhas)


FALHAS_SEGUIDAS_PNCP = 5


@app_coletar.command("querido-diario")
def coletar_querido_diario_cmd(
    dias: Annotated[
        int,
        typer.Option(min=1, max=31, help="Diários raspados nos últimos N dias (padrão: 3)."),
    ] = 3,
    max_textos: Annotated[
        int, typer.Option(min=0, help="Máximo de textos integrais baixados na rodada.")
    ] = 40,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Avisos de contratação nos diários oficiais municipais (Querido Diário, CC-BY 4.0).

    Uma busca por linha de serviço do filtro nos municípios cobertos das UFs do filtro, com
    prazo total de 20 min e disjuntor depois de 2 buscas seguidas com falha. Sai com 1 só se
    todas as buscas feitas falharem (a API às vezes responde 520); falha parcial sai com 0,
    aparece na contagem e cada busca que falha fica no log (`querido_diario_busca_falhou`).
    """
    configurar_logs()
    criterios = carregar_criterios(config)
    cliente = _criar_cliente_querido_diario()
    with telemetria_do_processo("radar-querido-diario"), _criar_sessao() as sessao:
        try:
            resumo = coletar_querido_diario(
                sessao,
                cliente,
                criterios.termos_sem_contexto(),
                criterios.ufs,
                _agora(),
                dias,
                max_textos,
            )
        except ErroQueridoDiario as erro:  # sem a lista de municípios não há rodada
            typer.echo(f"querido-diario: falha: {erro}")
            raise typer.Exit(code=1) from erro
        finally:
            cliente.fechar()
    typer.echo(
        f"querido-diario: {resumo.municipios} municípios, {resumo.consultas} buscas "
        f"({resumo.falhas} com falha), {resumo.diarios} diários, {resumo.textos} textos, "
        f"{resumo.avisos} avisos ({resumo.novos} novos), {resumo.casados} casados com edital, "
        f"{cliente.requisicoes} requisições"
        + (f", interrompida ({resumo.interrompida})" if resumo.interrompida else "")
    )
    for mensagem in resumo.erros:
        typer.echo(f"  falha: {mensagem}")
    if resumo.consultas and resumo.falhas == resumo.consultas:
        raise typer.Exit(code=1)


@app_resultados.command("atualizar")
def resultados_atualizar(
    limite: Annotated[int, typer.Option(min=1, help="Máximo de editais da rodada.")] = 300,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Busca no PNCP os itens e vencedores dos editais encerrados que casam com o filtro."""
    configurar_logs()
    criterios = carregar_criterios(config)
    editais = itens_total = homologadas = falhas = seguidas = 0
    interrompida = False
    with telemetria_do_processo("radar-resultados"), _criar_sessao() as sessao:
        alvos = alvos_resultado(sessao, criterios, _agora(), limite)
        sessao.rollback()  # só leitura: nada aberto durante a rede
        cliente = _criar_cliente_resultados()
        try:
            for alvo in alvos:
                try:
                    brutos = cliente.itens_com_resultados(alvo.cnpj, alvo.ano, alvo.sequencial)
                    resumo = gravar_resultados(
                        sessao,
                        alvo.fonte,
                        alvo.id_na_fonte,
                        interpretar_itens(brutos),
                        _agora(),
                    )
                    sessao.commit()
                except Exception as erro:  # um edital ruim não para a rodada
                    sessao.rollback()
                    logger.exception(
                        "resultados_falhou",
                        extra={"fonte": alvo.fonte, "id_na_fonte": alvo.id_na_fonte},
                    )
                    falhas += 1
                    # Marca como buscado (sem itens): um edital que falha sempre não volta ao topo
                    # dos "nunca buscados" todo dia; a regra dos 7 dias o tenta de novo. Se já
                    # havia itens gravados, a lista vazia não apaga nada (gravar_resultados).
                    try:
                        gravar_resultados(sessao, alvo.fonte, alvo.id_na_fonte, [], _agora())
                        sessao.commit()
                    except Exception:
                        sessao.rollback()
                    # Disjuntor: PNCP fora do ar não vira 300 requisições com retentativas.
                    seguidas = seguidas + 1 if isinstance(erro, ErroResultados) else 0
                    if seguidas >= FALHAS_SEGUIDAS_PNCP:
                        interrompida = True
                        break
                    continue
                seguidas = 0
                editais += 1
                itens_total += len(brutos)
                homologadas += int(resumo.situacao == "homologada")
        finally:
            cliente.fechar()
    typer.echo(
        f"resultados: {editais} editais, {itens_total} itens, {homologadas} homologadas, "
        f"{falhas} falhas"
        + (
            f" (interrompida após {FALHAS_SEGUIDAS_PNCP} falhas seguidas do PNCP)"
            if interrompida
            else ""
        )
    )
    _sair_sem_resultado(falhas)


def _criar_cliente_pca() -> ClientePCA:
    return ClientePCA(criar_http_pca())


def _anos_pca(ano: int | None, hoje: date) -> list[int]:
    """Sem `--ano`: o ano corrente e, a partir de julho, também o seguinte (o PCA do ano que
    vem começa a sair no segundo semestre)."""
    if ano is not None:
        return [ano]
    return [hoje.year, hoje.year + 1] if hoje.month >= 7 else [hoje.year]


@app_coletar.command("pca")
def coletar_pca(
    ano: Annotated[
        int | None,
        typer.Option(min=2023, max=2100, help="Ano do PCA (padrão: corrente e seguinte)."),
    ] = None,
    limite: Annotated[int, typer.Option(min=1, help="Máximo de órgãos por ano na rodada.")] = 200,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Lê no PNCP o PCA dos órgãos que publicam editais das linhas (ou são de água e esgoto),
    grava os itens relevantes e refaz o casamento com os editais ("Vai sair").

    Um órgão que falha fica de fora e a rodada segue; a saída é 1 só se ela foi interrompida
    (5 falhas seguidas de qualquer tipo: PNCP ou banco fora)."""
    configurar_logs()
    criterios = carregar_criterios(config)
    orgaos = gravados = falhas = seguidas = 0
    interrompida = False
    with telemetria_do_processo("radar-pca"), _criar_sessao() as sessao:
        cliente = _criar_cliente_pca()
        try:
            for ano_pca in _anos_pca(ano, _agora().date()):
                alvos = alvos_pca(sessao, criterios, ano_pca, limite)
                sessao.rollback()  # só leitura: nada aberto durante a rede
                for orgao in alvos:
                    try:
                        planos = cliente.planos(orgao.cnpj, ano_pca, orgao.sequenciais)
                        resumo = gravar_pca(sessao, orgao, ano_pca, planos, criterios, _agora())
                        sessao.commit()
                    except Exception as erro:  # um órgão ruim não para a rodada
                        sessao.rollback()
                        logger.exception(
                            "pca_falhou", extra={"orgao_cnpj": orgao.cnpj, "ano": ano_pca}
                        )
                        falhas += 1
                        seguidas += 1
                        logger.warning(
                            "pca_orgao_falhou",
                            extra={"tipo": type(erro).__name__, "pncp": isinstance(erro, ErroPCA)},
                        )
                        if seguidas >= FALHAS_SEGUIDAS_PNCP:
                            interrompida = True
                            break
                        continue
                    seguidas = 0
                    orgaos += 1
                    gravados += resumo.gravados
                if interrompida:
                    break
            casamento = marcar_publicados(sessao, criterios, _agora())
            sessao.commit()
        finally:
            cliente.fechar()
    typer.echo(
        f"pca: {orgaos} órgãos lidos, {gravados} itens relevantes, "
        f"{casamento.publicados} publicados, {casamento.possiveis} possíveis, "
        f"{casamento.desfeitos} desfeitos, {cliente.requisicoes} requisições, {falhas} falhas"
        + (f" (interrompida após {FALHAS_SEGUIDAS_PNCP} falhas seguidas)" if interrompida else "")
    )
    _sair_sem_resultado(int(interrompida))


FALHAS_SEGUIDAS_TCEPE = 5


def _criar_cliente_tcepe() -> ClienteTcepe:
    return ClienteTcepe(criar_http_tcepe())


def _anos_tcepe(anos: str | None) -> list[int]:
    if anos is None:
        ano = _agora().year
        return [ano, ano - 1]
    try:
        return [int(parte) for parte in anos.split(",") if parte.strip()]
    except ValueError as erro:
        raise typer.BadParameter("use anos separados por vírgula, ex.: 2026,2025") from erro


def _alvo_tcepe(processo: dict[str, Any]) -> bool:
    return (
        processo_de_saneamento(processo)
        and processo_homologado(processo)
        and str(processo.get("orcamentoSigiloso") or "0") != "1"
    )


def _contratos_tcepe(
    cliente: ClienteTcepe, processo: dict[str, Any]
) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
    """Contratos do processo com os itens; sem número para buscar, nenhum (só o estimado)."""
    try:
        instrumentos = cliente.instrumentos(
            str(processo["unidadeJurisdicionadaId"]),
            str(processo.get("numeroContratacao") or ""),
            int(processo["anoContratacao"]),
        )
    except NumeroSemBusca:
        logger.warning(
            "tcepe_sem_busca_de_contrato",
            extra={
                "processo": processo.get("processoContratacaoId"),
                "numero": processo.get("numeroContratacao"),
            },
        )
        return []
    return [
        (instrumento, cliente.itens_instrumento(str(instrumento["instrumentoJuridicoId"])))
        for instrumento in instrumentos
    ]


def _precos_de_um_processo(sessao: Session, cliente: ClienteTcepe, processo: dict[str, Any]) -> int:
    """Busca orçamento e contratos de um processo, grava os preços e faz o commit dele.

    Processo já casado com o mesmo `valorHomologado` não tem os contratos buscados de novo
    (`contratados_gravados`). Processo que ficou sem nenhum item com serviço tem as linhas
    antigas apagadas; orçamento vazio (instabilidade) não apaga nada.
    """
    processo_id = str(processo["processoContratacaoId"]).strip()
    orcamento = cliente.orcamento(processo_id)
    if not orcamento:
        # Orçamento vazio de um processo homologado é instabilidade da fonte: não apaga nada.
        logger.warning("tcepe_orcamento_vazio", extra={"processo_id": processo_id})
        return 0
    anteriores = contratados_gravados(sessao, processo_id, processo.get("valorHomologado"))
    # Fecha a leitura antes de buscar os contratos: com dezenas de contratos a rede leva minutos
    # e o Neon derruba a transação ociosa (`idle_in_transaction_session_timeout`).
    sessao.rollback()
    contratos = [] if anteriores is not None else _contratos_tcepe(cliente, processo)
    novos = itens_de_processo(processo, orcamento, contratos, contratados=anteriores)
    if novos:
        gravados = gravar_precos(sessao, novos)
    else:
        apagar_processos(sessao, [processo_id])
        gravados = 0
    sessao.commit()
    return gravados


def _limpar_fora_do_alvo(sessao: Session, brutos: list[dict[str, Any]], alvos: set[str]) -> int:
    """Apaga as linhas dos processos da listagem que saíram do alvo (anulado, revogado, não mais
    homologado, sigiloso, fora do saneamento). Devolve quantos processos foram limpos."""
    na_listagem = {str(p.get("processoContratacaoId") or "").strip() for p in brutos}
    saiu = (na_listagem - alvos) & processos_gravados(sessao)
    if not saiu:
        sessao.rollback()  # fecha a leitura: o Neon derruba transação ociosa durante a rede
        return 0
    apagar_processos(sessao, saiu)
    sessao.commit()
    logger.info("tcepe_processos_removidos", extra={"processos": len(saiu)})
    return len(saiu)


def _linhas_tcepe(processo: dict[str, Any], criterios: Criterios) -> list[str]:
    """Linhas do `filtro.toml` cujo termo (solto ou de regra) está no objeto (sem acento, U+FFFD
    vale uma letra). Só processos da Compesa: a empresa de água, sem o ruído que as regras
    filtram."""
    return [
        nome
        for nome in criterios.linhas
        if processo_de_saneamento(processo, criterios.termos_da_linha(nome))
    ]


def _alvos_historico_tcepe(
    brutos: list[dict[str, Any]], criterios: Criterios
) -> list[tuple[dict[str, Any], list[str]]]:
    """Processos do histórico do órgão: Compesa, homologado, fracassado ou deserto, com alguma
    linha (etapa 7a.3)."""
    alvos = []
    for processo in brutos:
        if alvo_historico_tcepe(processo) and (linhas := _linhas_tcepe(processo, criterios)):
            alvos.append((processo, linhas))
    return alvos


def _vencedor_de_um_processo(
    cliente: ClienteTcepe, processo: dict[str, Any]
) -> VencedorExterno | None:
    """Contratada do contrato que bate com o homologado; sem ele, o participante do processo."""
    try:
        instrumentos = cliente.instrumentos(
            str(processo["unidadeJurisdicionadaId"]),
            str(processo.get("numeroContratacao") or ""),
            int(processo["anoContratacao"]),
        )
    except NumeroSemBusca:
        instrumentos = []
    contratos = [
        (instrumento, cliente.participantes_instrumento(str(instrumento["instrumentoJuridicoId"])))
        for instrumento in contratos_do_processo(processo, instrumentos)
    ]
    vencedor = vencedor_tcepe(contratos)
    if vencedor is None:
        participantes = cliente.participantes_processo(str(processo["processoContratacaoId"]))
        vencedor = vencedor_tcepe([], participantes)
    return vencedor


def _historico_de_um_processo(
    sessao: Session, cliente: ClienteTcepe, processo: dict[str, Any], linhas: list[str]
) -> bool:
    """Grava o caso do processo no histórico do órgão e faz o commit; True se tem vencedor.

    Fracassado ou deserto não tem vencedor: nada de rede. Homologado já gravado com vencedor e
    o mesmo homologado não busca o vencedor de novo.
    """
    processo_id = str(processo["processoContratacaoId"]).strip()
    vencedor = None
    if situacao_tcepe(processo) == "homologada":
        homologado = processo.get("valorHomologado")
        vencedor = vencedor_gravado(sessao, FONTE_TCEPE, processo_id, homologado)
        sessao.rollback()  # fecha a leitura antes da rede (o Neon derruba transação ociosa)
        if vencedor is None:
            vencedor = _vencedor_de_um_processo(cliente, processo)
    caso = caso_tcepe(processo, linhas, vencedor)
    if caso is None:  # sem data: não dá para pôr no recorte de 24 meses
        apagar_casos_externos(sessao, FONTE_TCEPE, [processo_id])
    else:
        gravar_casos_externos(sessao, [caso])
    sessao.commit()
    return caso is not None and caso.vencedor_nome is not None


def _limpar_historico_fora_do_alvo(
    sessao: Session, brutos: list[dict[str, Any]], alvos: set[str]
) -> int:
    """Apaga do histórico os processos da listagem que saíram do alvo (revogado, anulado, não
    mais homologado, sem linha). Processo fora da listagem (outro ano) fica."""
    na_listagem = {str(p.get("processoContratacaoId") or "").strip() for p in brutos}
    saiu = (na_listagem - alvos) & casos_externos_gravados(sessao, FONTE_TCEPE)
    if not saiu:
        sessao.rollback()
        return 0
    apagar_casos_externos(sessao, FONTE_TCEPE, saiu)
    sessao.commit()
    logger.info("tcepe_historico_removidos", extra={"processos": len(saiu)})
    return len(saiu)


@app_tcepe.command("atualizar")
def tcepe_atualizar(
    anos: Annotated[
        str | None,
        typer.Option(help="Anos de contratação, separados por vírgula (padrão: atual e anterior)."),
    ] = None,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Grava preços unitários (estimado e contratado) dos processos de saneamento do TCE-PE e
    os processos da Compesa no histórico do órgão (ela não publica no PNCP)."""
    configurar_logs()
    lista_anos = _anos_tcepe(anos)
    criterios = carregar_criterios(config)
    processos_total = itens_total = falhas = seguidas = removidos = 0
    casos_historico = com_vencedor = removidos_historico = 0
    interrompida = False
    with telemetria_do_processo("radar-tcepe"), _criar_sessao() as sessao:
        cliente = _criar_cliente_tcepe()
        try:
            for ano in lista_anos:
                try:
                    brutos = cliente.processos(ano)
                except Exception as erro:
                    logger.exception("tcepe_falhou", extra={"ano": ano})
                    falhas += 1
                    seguidas = seguidas + 1 if isinstance(erro, ErroTcepe) else 0
                    if seguidas >= FALHAS_SEGUIDAS_TCEPE:
                        interrompida = True
                        break
                    continue
                alvos = [p for p in brutos if _alvo_tcepe(p)]
                removidos += _limpar_fora_do_alvo(
                    sessao,
                    brutos,
                    {str(p.get("processoContratacaoId") or "").strip() for p in alvos} - {""},
                )
                for processo in alvos:
                    try:
                        gravados = _precos_de_um_processo(sessao, cliente, processo)
                    except Exception as erro:  # um processo ruim não para a rodada
                        sessao.rollback()
                        logger.exception(
                            "tcepe_falhou",
                            extra={"processo": processo.get("processoContratacaoId")},
                        )
                        falhas += 1
                        seguidas = seguidas + 1 if isinstance(erro, ErroTcepe) else 0
                        if seguidas >= FALHAS_SEGUIDAS_TCEPE:
                            interrompida = True
                            break
                        continue
                    seguidas = 0
                    processos_total += 1
                    itens_total += gravados
                if interrompida:
                    break
                # Histórico do órgão (7a.3): mesmos processos já baixados, outro recorte.
                alvos_historico = _alvos_historico_tcepe(brutos, criterios)
                removidos_historico += _limpar_historico_fora_do_alvo(
                    sessao,
                    brutos,
                    {str(p["processoContratacaoId"]).strip() for p, _ in alvos_historico},
                )
                for processo, linhas in alvos_historico:
                    try:
                        vencedor = _historico_de_um_processo(sessao, cliente, processo, linhas)
                    except Exception as erro:  # um processo ruim não para a rodada
                        sessao.rollback()
                        logger.exception(
                            "tcepe_historico_falhou",
                            extra={"processo": processo.get("processoContratacaoId")},
                        )
                        falhas += 1
                        seguidas = seguidas + 1 if isinstance(erro, ErroTcepe) else 0
                        if seguidas >= FALHAS_SEGUIDAS_TCEPE:
                            interrompida = True
                            break
                        continue
                    seguidas = 0
                    casos_historico += 1
                    com_vencedor += int(vencedor)
                if interrompida:
                    break
        finally:
            cliente.fechar()
    typer.echo(
        f"tcepe: {processos_total} processos de saneamento, {itens_total} itens gravados, "
        f"{falhas} falhas, {removidos} processos removidos; histórico do órgão: "
        f"{casos_historico} casos ({com_vencedor} com vencedor), "
        f"{removidos_historico} removidos"
        + (
            f" (interrompida após {FALHAS_SEGUIDAS_TCEPE} falhas seguidas do TCE-PE)"
            if interrompida
            else ""
        )
    )
    _sair_sem_resultado(falhas)


# --- Resultados da Sanepar: propostas de todas as proponentes e contratos do processo ---

# A mesma trava do retrato da Sanepar: uma coisa por vez no site (cortesia), e a rodada longa
# da carga histórica não corre junto com o retrato.
TRAVA_SANEPAR = "sanepar"
# Lease curto, renovado no máximo a cada 5 min (antes de um GET): processo que morre não
# segura o retrato por horas, e rodada lenta não perde a trava sem perceber.
DURACAO_TRAVA_SANEPAR_RESULTADOS = timedelta(minutes=30)
RENOVAR_TRAVA_SANEPAR_A_CADA = timedelta(minutes=5)
DIAS_PADRAO_RESULTADOS_SANEPAR = 180
MAX_REQUISICOES_SANEPAR = 120  # ~6 min a 3 s cada


@app_coletar.command("sanepar-resultados")
def coletar_sanepar_resultados(
    desde: Annotated[
        str | None,
        typer.Option(
            help="Publicadas a partir de (AAAA-MM-DD). Padrão: 180 dias atrás. A carga histórica"
            " usa 2023-01-01."
        ),
    ] = None,
    limite: Annotated[int, typer.Option(min=1, help="Máximo de detalhes lidos na rodada.")] = 40,
    max_requisicoes: Annotated[
        int,
        typer.Option(min=1, help="Teto de GETs da rodada (listas e detalhes)."),
    ] = MAX_REQUISICOES_SANEPAR,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Propostas e contratos das licitações encerradas da Sanepar (semanal e carga histórica).

    Relê os editais do radar que encerraram e busca as encerradas da lista pelo objeto
    (vazamento, perdas, hidrometria, rede, ligações), só as que casam com uma linha de serviço.
    """
    from radar.processador.resultados_sanepar import TravaPerdida, rodar_resultados_sanepar

    configurar_logs()
    try:
        inicio = (
            date.fromisoformat(desde)
            if desde
            else _agora().date() - timedelta(days=DIAS_PADRAO_RESULTADOS_SANEPAR)
        )
    except ValueError as erro:
        raise typer.BadParameter("use AAAA-MM-DD, ex.: 2023-01-01") from erro
    criterios = carregar_criterios(config)
    dono = uuid4()
    with telemetria_do_processo("radar-sanepar-resultados"), _criar_sessao() as sessao:
        if not obter_trava(sessao, TRAVA_SANEPAR, dono, DURACAO_TRAVA_SANEPAR_RESULTADOS):
            typer.echo("sanepar-resultados: a Sanepar já está sendo coletada; nada feito")
            return
        renovada = [time.monotonic()]

        def renovar() -> bool:
            agora_s = time.monotonic()
            if agora_s - renovada[0] < RENOVAR_TRAVA_SANEPAR_A_CADA.total_seconds():
                return True
            renovada[0] = agora_s
            return obter_trava(sessao, TRAVA_SANEPAR, dono, DURACAO_TRAVA_SANEPAR_RESULTADOS)

        try:
            with ClienteEducado(criar_http_educado(), fonte="sanepar") as cliente:
                resumo = rodar_resultados_sanepar(
                    sessao,
                    cliente,
                    criterios,
                    desde=inicio,
                    limite=limite,
                    agora=_agora(),
                    max_requisicoes=max_requisicoes,
                    renovar=renovar,
                    relogio=_agora,
                )
        except (ErroFonte, TravaPerdida) as erro:
            sessao.rollback()
            typer.echo(f"sanepar-resultados: interrompida: {erro}")
            raise typer.Exit(code=1) from erro
        finally:
            liberar_trava(sessao, TRAVA_SANEPAR, dono)
    typer.echo(
        f"sanepar-resultados: {resumo.lidas} licitações lidas ({resumo.com_propostas} com"
        f" propostas), {resumo.propostas} propostas, {resumo.contratos} contratos,"
        f" {resumo.falhas} falhas, {resumo.falhas_lista} páginas de lista com erro,"
        f" {resumo.requisicoes} requisições"
        + (" (teto atingido)" if resumo.teto_atingido else "")
        + "; alvos: "
        + ", ".join(f"{k} {v}" for k, v in resumo.alvos.items())
    )
    _sair_sem_resultado(resumo.falhas + resumo.falhas_lista)


# --- 7b.2: planilhas orçamentárias do PNCP ---

TRAVA_PLANILHAS = "planilhas"
DURACAO_TRAVA_PLANILHAS = timedelta(minutes=30)
FALHAS_SEGUIDAS_PLANILHAS = 5


class _Rodada:
    """Contagens da rodada de `planilhas atualizar` (para a última linha da saída)."""

    def __init__(self) -> None:
        self.contagem: dict[str, int] = {}
        self.linhas_gravadas = 0
        self.custo_usd = Decimal(0)

    def contar(self, desfecho: str) -> None:
        self.contagem[desfecho] = self.contagem.get(desfecho, 0) + 1

    def de(self, desfecho: str) -> int:
        return self.contagem.get(desfecho, 0)


def _edital_planilha(alvo: AlvoPlanilha) -> EditalPlanilha | None:
    if not alvo.uf:
        return None
    return EditalPlanilha(
        id_pncp=alvo.id_na_fonte,
        uf=alvo.uf,
        municipio=alvo.municipio,
        orgao_nome=alvo.orgao_nome,
        orgao_cnpj=alvo.orgao_cnpj,
        objeto=alvo.objeto,
        data=alvo.data_publicacao.date() if alvo.data_publicacao else None,
    )


def _melhor(
    documentos: list["DocumentoPlanilha"], so_paginas_com_precos: bool, minimo_rs: int
) -> tuple["DocumentoPlanilha | None", list[LinhaPlanilha]]:
    """O documento com mais linhas coerentes (uma planilha por edital) e as linhas dele."""
    from radar.analise import paginas_com_precos

    escolhido: DocumentoPlanilha | None = None
    linhas: list[LinhaPlanilha] = []
    for documento in documentos:
        paginas = documento.paginas
        if so_paginas_com_precos:
            paginas = [paginas[i] for i in paginas_com_precos(paginas, minimo_rs)]
        lidas = ler_planilha(paginas)
        if len(lidas) > len(linhas):
            escolhido, linhas = documento, lidas
    return escolhido, linhas


def _texto_ia(
    busca_planilhas: list["DocumentoPlanilha"],
    editais: list["DocumentoPlanilha"],
    config: "ConfigPlanilhas",
) -> tuple["DocumentoPlanilha | None", str]:
    """Documento e texto para a IA: a planilha pelo nome (todas as páginas, até o corte) ou,
    sem ela, o documento do edital com mais páginas de preço (só essas páginas)."""
    from radar.analise import paginas_com_precos, texto_para_ia

    if busca_planilhas:
        documento = busca_planilhas[0]
        return documento, "\n".join(documento.paginas)[: config.max_caracteres]
    if not editais:
        return None, ""
    documento = max(
        editais, key=lambda d: len(paginas_com_precos(d.paginas, config.minimo_rs_por_pagina))
    )
    return documento, texto_para_ia(documento.paginas, config)


type _Lida = tuple[
    list["DocumentoPlanilha"],
    list["DocumentoPlanilha"],
    "DocumentoPlanilha | None",
    list[LinhaPlanilha],
]


def _ler_documentos(
    cliente: "ClienteArquivosPNCP", config: "ConfigPlanilhas", alvo: AlvoPlanilha
) -> _Lida:
    """Baixa e lê sem IA: as planilhas pelo nome e, se não bastarem, o edital e o TR.

    Devolve (planilhas pelo nome, documentos do edital, melhor documento, linhas dele).
    """
    from radar.analise import documentos_do_edital
    from radar.analise import procurar_planilhas as procurar

    arquivos = cliente.listar(alvo.cnpj, alvo.ano, alvo.sequencial)

    def baixar(url: str, limite: int) -> bytes:
        return cliente.baixar(url, limite)

    busca = procurar(arquivos, baixar, config)
    documento, linhas = _melhor(busca.planilhas, False, config.minimo_rs_por_pagina)
    editais: list[DocumentoPlanilha] = []
    if len(linhas) < config.minimo_linhas:
        editais = documentos_do_edital(arquivos, baixar, config, busca)
        doc_edital, linhas_edital = _melhor(editais, True, config.minimo_rs_por_pagina)
        if len(linhas_edital) > len(linhas):
            documento, linhas = doc_edital, linhas_edital
    return busca.planilhas, editais, documento, linhas


def _gravar_planilha_inteira(
    sessao: Session,
    id_pncp: str,
    objeto: str,
    documento: "DocumentoPlanilha",
    metodo: Literal["deterministico", "ia"],
    linhas: list[LinhaPlanilha],
    total_ia: Decimal | None,
) -> int:
    """`planilha_linha` e o rodapé (total declarado e BDI fora das linhas), sem commit.

    No da IA, o total é o que ela leu (a soma já foi conferida contra ele); senão, o
    "TOTAL GERAL" do texto do documento.
    """
    return gravar_linhas(
        sessao,
        id_pncp,
        documento=documento.nome,
        sha256=documento.sha256,
        metodo=metodo,
        linhas=linhas_completas(objeto, linhas),
        total_declarado=total_ia if metodo == "ia" else total_declarado(documento.paginas),
        bdi_rodape=bdi_do_rodape(documento.paginas),
    )


def _planilha_de_um_edital(
    sessao: Session,
    cliente: "ClienteArquivosPNCP",
    provedor: "ProvedorComCache | None",
    config_ia: "ConfigIA",
    config: "ConfigPlanilhas",
    alvo: AlvoPlanilha,
    gasto_mes: Decimal,
    rodada: _Rodada,
) -> str:
    """Acha, lê e grava a planilha de um edital; commita e devolve o desfecho."""
    from radar.analise import PlanilhaIAInvalida, PuladoTeto, extrair_planilha_ia

    edital = _edital_planilha(alvo)
    if edital is None:
        registrar_planilha(sessao, alvo.id_na_fonte, "falhou", motivo="edital sem UF")
        sessao.commit()
        return "falhou"
    busca_planilhas, editais, documento, linhas = _ler_documentos(cliente, config, alvo)
    metodo: Literal["deterministico", "ia"] = "deterministico"
    custo = Decimal(0)
    total_ia: Decimal | None = None
    if len(linhas) < config.minimo_linhas:
        alvo_ia, texto = _texto_ia(busca_planilhas, editais, config)
        if alvo_ia is not None and texto.strip() and provedor is not None:
            try:
                resposta = extrair_planilha_ia(
                    texto, provedor, config_ia.modelo_padrao, config_ia, config, gasto_mes
                )
            except PuladoTeto:
                registrar_planilha(
                    sessao,
                    edital.id_pncp,
                    "pulado_teto",
                    sha256=alvo_ia.sha256,
                    documento=alvo_ia.nome,
                    orgao_cnpj=edital.orgao_cnpj,
                )
                sessao.commit()
                return "pulado_teto"
            except PlanilhaIAInvalida as erro:
                # Paga e inútil (inválida ou cortada em max_tokens): estado final, para não
                # comprar a mesma resposta de novo toda semana. Só o tipo no motivo.
                registrar_planilha(
                    sessao,
                    edital.id_pncp,
                    "ia_invalida",
                    metodo="ia",
                    sha256=alvo_ia.sha256,
                    documento=alvo_ia.nome,
                    orgao_cnpj=edital.orgao_cnpj,
                    custo_usd=erro.custo_usd,
                    motivo="resposta da IA inválida ou cortada",
                )
                sessao.commit()
                return "ia_invalida"
            custo = resposta.custo_usd
            linhas_ia = linhas_da_ia(resposta.linhas, texto, resposta.total_planilha)
            if len(linhas_ia) > len(linhas):
                documento, linhas, metodo = alvo_ia, linhas_ia, "ia"
                total_ia = total_da_ia(resposta.total_planilha)
            elif not linhas:
                registrar_planilha(
                    sessao,
                    edital.id_pncp,
                    "sem_planilha",
                    metodo="ia",
                    sha256=alvo_ia.sha256,
                    documento=alvo_ia.nome,
                    orgao_cnpj=edital.orgao_cnpj,
                    custo_usd=custo,
                    motivo=f"IA: {len(resposta.linhas)} linhas, nenhuma passou na conta",
                )
                sessao.commit()
                return "sem_planilha"
        elif alvo_ia is not None and texto.strip() and not linhas:
            # Pede IA e ela está desligada: volta quando a IA for ligada (`aguarda_ia`).
            registrar_planilha(sessao, edital.id_pncp, "aguarda_ia", orgao_cnpj=edital.orgao_cnpj)
            sessao.commit()
            return "aguarda_ia"
    if documento is None or not linhas:
        registrar_planilha(sessao, edital.id_pncp, "sem_planilha", orgao_cnpj=edital.orgao_cnpj)
        sessao.commit()
        return "sem_planilha"
    itens = itens_da_planilha(edital, documento.sha256, linhas)
    gravacao = gravar_planilha(
        sessao,
        edital,
        documento.sha256,
        itens,
        metodo=metodo,
        documento=documento.nome,
        linhas_lidas=len(linhas),
        custo_usd=custo,
    )
    # A planilha inteira (todas as linhas lidas) e o rodapé dela, na mesma transação.
    _gravar_planilha_inteira(
        sessao, edital.id_pncp, edital.objeto, documento, metodo, linhas, total_ia
    )
    sessao.commit()
    rodada.linhas_gravadas += gravacao.gravadas
    logger.info(
        "planilha_extraida",
        extra={
            "id_pncp": edital.id_pncp,
            "metodo": metodo,
            "linhas_lidas": len(linhas),
            "linhas_gravadas": gravacao.gravadas,
            "republicadas": len(gravacao.republicadas),
        },
    )
    return f"extraida_{metodo}"


def _pago(provedor: "ProvedorComCache | None", antes: Decimal) -> Decimal:
    return Decimal(0) if provedor is None else provedor.custo_usd - antes


def _anotar_gasto(sessao: Session, id_pncp: str, custo: Decimal, rodada: _Rodada) -> None:
    """Anota a chamada paga no teto mensal da 7b.2 (transação própria, depois do edital)."""
    if custo <= 0:
        return
    rodada.custo_usd += custo
    try:
        registrar_gasto_planilha(sessao, id_pncp, custo)
        sessao.commit()
    except Exception:
        sessao.rollback()
        logger.exception("planilha_gasto_nao_anotado", extra={"id_pncp": id_pncp})


def _alvos_planilhas(
    sessao: Session,
    criterios: Criterios,
    config: "ConfigPlanilhas",
    edital: str | None,
    limite: int | None,
    refazer: bool,
    ia_ligada: bool,
) -> list[AlvoPlanilha]:
    if edital is not None:
        unico = alvo_planilha(sessao, edital)
        if unico is None:
            typer.echo(f"edital do PNCP não encontrado: {edital}", err=True)
            raise typer.Exit(code=2)
        if unico.uf in UFS_FORA_PLANILHAS:
            typer.echo(f"edital de {unico.uf}: o preço vem do TCE-PE (7b.1)", err=True)
            raise typer.Exit(code=2)
        return [unico]
    ignorar = set() if refazer else planilhas_a_ignorar(sessao, _agora(), ia_ligada)
    return alvos_planilha(
        sessao,
        criterios,
        _agora(),
        config.janela_dias,
        limite or config.max_editais_por_rodada,
        ignorar,
    )


@app_planilhas.command("atualizar")
def planilhas_atualizar(
    limite: Annotated[
        int | None, typer.Option(min=1, help="Máximo de editais (padrão: config/ia.toml).")
    ] = None,
    edital: Annotated[
        str | None, typer.Option(help="Só este id_publico (pncp~...), mesmo já processado.")
    ] = None,
    refazer: Annotated[bool, typer.Option("--refazer", help="Ignora o estado gravado.")] = False,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Lê as planilhas orçamentárias dos editais do PNCP (redes e perdas) e grava os preços."""
    from radar.analise import (
        CacheBanco,
        ErroArquivos,
        ProvedorComCache,
        TetoAtingido,
        carregar_config_ia,
        carregar_config_planilhas,
        guarda_teto,
    )

    configurar_logs()
    ambiente = obter_config()
    config_ia = carregar_config_ia(ambiente.config_ia)
    config_planilhas = carregar_config_planilhas(ambiente.config_ia)
    criterios = carregar_criterios(config)
    rodada = _Rodada()
    alvos: list[AlvoPlanilha] = []
    falhas = seguidas = 0
    interrompida = teto = False
    dono = uuid4()
    with telemetria_do_processo("radar-planilhas"), _criar_sessao() as sessao:
        if not obter_trava(sessao, TRAVA_PLANILHAS, dono, DURACAO_TRAVA_PLANILHAS):
            # Não é falha: a outra rodada está fazendo o trabalho.
            typer.echo("planilhas: outra rodada em andamento; nada feito")
            return
        try:
            ia_ligada = ambiente.ia_provedor != "desligado"
            alvos = _alvos_planilhas(
                sessao, criterios, config_planilhas, edital, limite, refazer, ia_ligada
            )
            gasto_mes = gasto_planilhas_do_mes(sessao, _agora())
            sessao.rollback()  # só leitura: nada aberto durante a rede e o Bedrock
            provedor = None
            if ambiente.ia_provedor != "desligado":
                # O cache no banco commita cada resposta paga na hora: entra no gasto do mês.
                provedor = ProvedorComCache(
                    _criar_provedor_ia(config_ia),
                    CacheBanco(sessao),
                    "gravar",
                    config_ia,
                    guarda_teto(sessao, config_ia, _agora, lambda: Decimal(0)),
                )
            cliente = _criar_cliente_arquivos()
            try:
                for alvo in alvos:
                    if not obter_trava(sessao, TRAVA_PLANILHAS, dono, DURACAO_TRAVA_PLANILHAS):
                        typer.echo("trava das planilhas perdida: rodada interrompida", err=True)
                        falhas += 1
                        break
                    # Gasto medido no provedor: chamada paga válida, inválida ou de um edital
                    # que falhou depois conta; acerto de cache (--refazer, --edital) não.
                    antes = provedor.custo_usd if provedor is not None else Decimal(0)
                    try:
                        desfecho = _planilha_de_um_edital(
                            sessao,
                            cliente,
                            provedor,
                            config_ia,
                            config_planilhas,
                            alvo,
                            gasto_mes + rodada.custo_usd,
                            rodada,
                        )
                    except TetoAtingido:
                        sessao.rollback()
                        _anotar_gasto(sessao, alvo.id_na_fonte, _pago(provedor, antes), rodada)
                        teto = True
                        typer.echo("teto mensal da IA atingido: rodada interrompida")
                        break
                    except Exception as erro:  # um edital ruim não para a rodada
                        sessao.rollback()
                        logger.exception("planilha_falhou", extra={"id_pncp": alvo.id_na_fonte})
                        falhas += 1
                        try:
                            # Só o tipo: a mensagem pode trazer texto do edital ou do modelo.
                            registrar_planilha(
                                sessao,
                                alvo.id_na_fonte,
                                "falhou",
                                motivo=type(erro).__name__,
                                custo_usd=_pago(provedor, antes),
                            )
                            sessao.commit()
                        except Exception:
                            sessao.rollback()
                        _anotar_gasto(sessao, alvo.id_na_fonte, _pago(provedor, antes), rodada)
                        seguidas = seguidas + 1 if isinstance(erro, ErroArquivos) else 0
                        if seguidas >= FALHAS_SEGUIDAS_PLANILHAS:
                            interrompida = True
                            break
                        continue
                    _anotar_gasto(sessao, alvo.id_na_fonte, _pago(provedor, antes), rodada)
                    seguidas = 0
                    rodada.contar(desfecho)
            finally:
                cliente.fechar()
        finally:
            liberar_trava(sessao, TRAVA_PLANILHAS, dono)
    # A última linha da saída. Nunca "resultado:": roda na task do analisar, no log group do
    # coletor, e essa linha calaria o alarme "não rodou".
    typer.echo(
        f"planilhas: {len(alvos)} editais, {rodada.de('extraida_deterministico')} lidas sem IA, "
        f"{rodada.de('extraida_ia')} com IA, {rodada.de('sem_planilha')} sem planilha, "
        f"{rodada.de('pulado_teto')} puladas pelo teto, {rodada.de('ia_invalida')} IA inválida, "
        f"{rodada.de('aguarda_ia')} aguardando IA, {falhas + rodada.de('falhou')} falhas, "
        f"{rodada.linhas_gravadas} linhas gravadas, US$ {rodada.custo_usd:.4f}"
        + (
            f" (interrompida após {FALHAS_SEGUIDAS_PLANILHAS} falhas seguidas do PNCP)"
            if interrompida
            else ""
        )
    )
    _sair_sem_resultado(falhas + int(teto))


LIMITE_REGRAVAR = 20


def _alvos_regravar(sessao: Session, edital: str | None, todas: bool, limite: int) -> list[str]:
    id_pncp = None
    if edital is not None:
        chave = separar_id_publico(edital)
        if chave is None or chave[0] != "pncp":
            typer.echo(f"só editais do PNCP: {edital}", err=True)
            raise typer.Exit(code=2)
        id_pncp = chave[1]
    return planilhas_para_regravar(sessao, id_pncp, todas, limite)


# Nova leitura com menos que isso das linhas da atual não troca a planilha gravada.
PROPORCAO_MINIMA_REGRAVAR = Decimal("0.8")
LIMITE_MAXIMO_REGRAVAR = 50


def _regravar_um(
    sessao: Session,
    cliente: "ClienteArquivosPNCP",
    replay: "ProvedorComCache | None",
    config_ia: "ConfigIA",
    config: "ConfigPlanilhas",
    id_pncp: str,
) -> tuple[str, int]:
    """Lê de novo a planilha de um edital e troca as linhas dele em `planilha_linha`.

    A IA só pelo cache (`replay`): nunca uma chamada paga. Não troca nada quando:
    - a 7b.2 leu pela IA e o replay falhou (`sem_cache`): o determinístico parcial não serve;
    - o documento baixado não é o da 7b.2 (`documento_mudou`: outro sha256, reanalisar);
    - a nova leitura tem menos de 80% das linhas da atual (`menor`): as gravadas em
      `planilha_linha` ou, sem elas, as `linhas_lidas` da 7b.2.
    Devolve (desfecho, linhas gravadas).
    """
    from radar.analise import PlanilhaIAInvalida, PuladoTeto, RespostaAusente, extrair_planilha_ia

    alvo = alvo_planilha(sessao, f"pncp~{id_pncp}")
    estado = sessao.get(PlanilhaEdital, id_pncp)
    atual = linhas_gravadas(sessao, id_pncp) or (0 if estado is None else estado.linhas_lidas)
    sha_7b2 = None if estado is None else estado.sha256
    pela_ia = estado is not None and estado.metodo == "ia"
    sessao.rollback()  # nada aberto durante a rede
    if alvo is None:
        return "sem_edital", 0
    busca_planilhas, editais, documento, linhas = _ler_documentos(cliente, config, alvo)
    metodo: Literal["deterministico", "ia"] = "deterministico"
    total_ia: Decimal | None = None
    if (len(linhas) < config.minimo_linhas or pela_ia) and replay is not None:
        alvo_ia, texto = _texto_ia(busca_planilhas, editais, config)
        if alvo_ia is not None and texto.strip():
            try:
                resposta = extrair_planilha_ia(
                    texto, replay, config_ia.modelo_padrao, config_ia, config, Decimal(0)
                )
            except (RespostaAusente, PuladoTeto, PlanilhaIAInvalida):
                if not linhas or pela_ia:
                    return "sem_cache", 0
            else:
                linhas_ia = linhas_da_ia(resposta.linhas, texto, resposta.total_planilha)
                if len(linhas_ia) > len(linhas):
                    documento, linhas, metodo = alvo_ia, linhas_ia, "ia"
                    total_ia = total_da_ia(resposta.total_planilha)
        elif pela_ia:
            return "sem_cache", 0
    if documento is None or not linhas:
        return "sem_linhas", 0
    if sha_7b2 is not None and documento.sha256 != sha_7b2:
        logger.warning(
            "planilha_regravar_documento_mudou",
            extra={"id_pncp": id_pncp, "documento": documento.nome},
        )
        return "documento_mudou", 0
    if Decimal(len(linhas)) < PROPORCAO_MINIMA_REGRAVAR * atual:
        logger.warning(
            "planilha_regravar_menor",
            extra={"id_pncp": id_pncp, "linhas_atuais": atual, "linhas_novas": len(linhas)},
        )
        return "menor", 0
    gravadas = _gravar_planilha_inteira(
        sessao, id_pncp, alvo.objeto, documento, metodo, linhas, total_ia
    )
    sessao.commit()
    return "regravada", gravadas


def _anotar_tentativa(sessao: Session, id_pncp: str, desfecho: str) -> None:
    """Marca a tentativa (transação própria): a rodada padrão não tenta de novo."""
    try:
        marcar_tentativa(sessao, id_pncp, desfecho, _agora())
        sessao.commit()
    except Exception:
        sessao.rollback()
        logger.exception("planilha_regravar_tentativa_nao_anotada", extra={"id_pncp": id_pncp})


@app_planilhas.command("regravar")
def planilhas_regravar(
    limite: Annotated[
        int,
        typer.Option(
            min=1,
            max=LIMITE_MAXIMO_REGRAVAR,
            help="Máximo de editais (cada um baixa de novo do PNCP; até 50).",
        ),
    ] = LIMITE_REGRAVAR,
    edital: Annotated[
        str | None, typer.Option(help="Só este id_publico (pncp~...), mesmo já regravado.")
    ] = None,
    todas: Annotated[
        bool,
        typer.Option("--todas", help="Inclui os que já têm a planilha inteira e os já tentados."),
    ] = False,
) -> None:
    """Grava a planilha inteira (`planilha_linha`) dos editais que a 7b.2 já leu.

    Os PDFs não ficam guardados: baixa de novo do PNCP e lê sem IA. Planilha que só a IA leu
    vem do cache das respostas (modo replay, custo zero); sem a resposta no cache, o edital é
    pulado (`sem cache`), nunca há chamada paga. Documento diferente do da 7b.2 (sha256) ou
    leitura com menos de 80% das linhas atuais não troca nada. Cada tentativa fica anotada e a
    rodada padrão não tenta o mesmo edital de novo. Não mexe em `preco_item` nem no estado da
    7b.2.
    """
    from radar.analise import (
        CacheBanco,
        ErroArquivos,
        ProvedorComCache,
        carregar_config_ia,
        carregar_config_planilhas,
    )

    configurar_logs()
    ambiente = obter_config()
    config_ia = carregar_config_ia(ambiente.config_ia)
    config_planilhas = carregar_config_planilhas(ambiente.config_ia)
    contagem: dict[str, int] = {}
    alvos: list[str] = []
    linhas_total = falhas = seguidas = 0
    interrompida = False
    dono = uuid4()
    with _criar_sessao() as sessao:
        if not obter_trava(sessao, TRAVA_PLANILHAS, dono, DURACAO_TRAVA_PLANILHAS):
            typer.echo("planilhas regravar: outra rodada em andamento; nada feito")
            return
        try:
            alvos = _alvos_regravar(sessao, edital, todas, limite)
            sessao.rollback()
            replay = ProvedorComCache(None, CacheBanco(sessao), "replay", config_ia)
            cliente = _criar_cliente_arquivos()
            try:
                for id_pncp in alvos:
                    if not obter_trava(sessao, TRAVA_PLANILHAS, dono, DURACAO_TRAVA_PLANILHAS):
                        typer.echo("trava das planilhas perdida: rodada interrompida", err=True)
                        falhas += 1
                        break
                    try:
                        desfecho, gravadas = _regravar_um(
                            sessao, cliente, replay, config_ia, config_planilhas, id_pncp
                        )
                    except Exception as erro:  # um edital ruim não para a rodada
                        sessao.rollback()
                        logger.exception("planilha_regravar_falhou", extra={"id_pncp": id_pncp})
                        _anotar_tentativa(sessao, id_pncp, f"falhou: {type(erro).__name__}")
                        falhas += 1
                        seguidas = seguidas + 1 if isinstance(erro, ErroArquivos) else 0
                        if seguidas >= FALHAS_SEGUIDAS_PLANILHAS:
                            interrompida = True
                            break
                        continue
                    _anotar_tentativa(sessao, id_pncp, desfecho)
                    if desfecho == "documento_mudou":
                        typer.echo(f"pncp~{id_pncp}: documento mudou, reanalisar")
                    seguidas = 0
                    contagem[desfecho] = contagem.get(desfecho, 0) + 1
                    linhas_total += gravadas
            finally:
                cliente.fechar()
        finally:
            liberar_trava(sessao, TRAVA_PLANILHAS, dono)
    typer.echo(
        f"planilhas regravar: {len(alvos)} editais, {contagem.get('regravada', 0)} regravados, "
        f"{contagem.get('sem_cache', 0)} sem cache da IA, "
        f"{contagem.get('sem_linhas', 0) + contagem.get('sem_edital', 0)} sem linhas, "
        f"{contagem.get('documento_mudou', 0)} com documento mudado (reanalisar), "
        f"{contagem.get('menor', 0)} mantidos (leitura menor), "
        f"{falhas} falhas, {linhas_total} linhas gravadas"
        + (
            f" (interrompida após {FALHAS_SEGUIDAS_PLANILHAS} falhas seguidas do PNCP)"
            if interrompida
            else ""
        )
    )
    _sair_sem_resultado(falhas)


OpcaoRaizEvals = Annotated[Path, typer.Option("--raiz", help="Pasta do corpus de evals.")]
RAIZ_EVALS = RAIZ_REPOSITORIO / "evals"


@app_avaliar.command("preparar")
def avaliar_preparar(
    ids: Annotated[
        list[str] | None,
        typer.Argument(help="Ex.: pncp~78200482000110-1-000298/2026 sanepar~12345"),
    ] = None,
    lista: Annotated[
        Path | None, typer.Option(help="Arquivo com um id_publico por linha (# comenta).")
    ] = None,
    refazer: Annotated[
        bool, typer.Option("--refazer", help="Baixa de novo quem já tem textos/<slug>.json.")
    ] = False,
    raiz: OpcaoRaizEvals = RAIZ_EVALS,
) -> None:
    """Baixa os documentos de cada edital e grava as páginas em textos/<slug>.json.

    PNCP pela API pública; Sanepar pelos anexos que a coleta guardou (lê o banco). Mesma
    leitura e preparo das páginas do pipeline. CPF e RG de pessoas citadas são mascarados: o
    texto vai para o repositório.
    """
    from radar.analise import (
        DocumentosSanepar,
        TextoEval,
        chave_pncp,
        escolher_documentos,
        preparar_texto,
        slug,
    )

    configurar_logs()
    alvos = list(ids or []) + (_ler_lista(lista) if lista is not None else [])
    if not alvos:
        typer.echo("informe ids ou --lista", err=True)
        raise typer.Exit(code=2)
    falhas = 0
    for id_publico in alvos:
        destino = raiz / "textos" / f"{slug(id_publico)}.json"
        if destino.is_file() and not refazer:
            typer.echo(f"{destino.name}: já existe (use --refazer)")
            continue
        fonte, _, id_na_fonte = id_publico.partition("~")
        corpo: TextoEval
        try:
            if fonte == "pncp":
                chave = chave_pncp(id_na_fonte)
                if chave is None:
                    raise ValueError(f"id do PNCP fora do formato: {id_publico}")
                cliente = _criar_cliente_arquivos()
                try:
                    valor = cliente.compra(*chave).get("valorTotalEstimado")
                    arquivos = escolher_documentos(cliente.listar(*chave))
                    corpo = preparar_texto(
                        id_publico,
                        cliente,
                        arquivos,
                        None if valor is None else Decimal(str(valor)),
                    )
                finally:
                    cliente.fechar()
            elif fonte == "sanepar":
                with _criar_sessao() as sessao:
                    bruto = bruto_do_edital(sessao, fonte, id_na_fonte)
                if bruto is None:
                    raise ValueError(f"edital da Sanepar sem registro no banco: {id_publico}")
                documentos = DocumentosSanepar(_criar_cliente_sanepar())
                try:
                    corpo = preparar_texto(id_publico, documentos, documentos.listar(bruto), None)
                finally:
                    documentos.fechar()
            else:
                raise ValueError(f"só PNCP e Sanepar: {id_publico}")
        except Exception as erro:  # um edital ruim não para o lote
            falhas += 1
            typer.echo(f"{id_publico}: falhou ({type(erro).__name__}: {erro})", err=True)
            continue
        destino.parent.mkdir(parents=True, exist_ok=True)
        texto_json = json.dumps(corpo.model_dump(mode="json"), ensure_ascii=False, indent=2)
        destino.write_text(texto_json + "\n", encoding="utf-8", newline="\n")
        typer.echo(f"{destino}: {len(corpo.documentos)} documentos, {len(corpo.paginas)} páginas")
    _sair_sem_resultado(falhas)


def _ler_lista(caminho: Path) -> list[str]:
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    return [linha.split("#")[0].strip() for linha in linhas if linha.split("#")[0].strip()]


@app_avaliar.command("selecionar")
def avaliar_selecionar(
    n: Annotated[int, typer.Option(min=1, help="Quantos editais.")] = 18,
    minimo_sanepar: Annotated[
        int, typer.Option("--minimo-sanepar", min=0, help="Vagas reservadas à Sanepar.")
    ] = 6,
    saida: Annotated[Path | None, typer.Option(help="Grava a lista (um id por linha).")] = None,
    raiz: OpcaoRaizEvals = RAIZ_EVALS,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Escolhe editais abertos e variados (PNCP e Sanepar, órgãos diferentes, cobrindo os
    campos novos pela análise gravada) que ainda não estão em evals/textos/. Só lê o banco."""
    from radar.analise import Candidato, carregar_config_ia, obter_analise, selecionar_variados
    from radar.analise import Exigencias as ExigenciasAnalise

    configurar_logs("WARNING")
    ambiente = obter_config()
    modelo = carregar_config_ia(ambiente.config_ia).modelo_padrao
    criterios = carregar_criterios(config)
    existentes = {c.stem for c in (raiz / "textos").glob("*.json")}
    candidatos: list[Candidato] = []
    with _criar_sessao() as sessao:
        abertos = filtrar_editais(
            sessao,
            criterios,
            _agora(),
            somente_abertos=True,
            limite=CANDIDATOS_ANALISE,
            modelo_analise=modelo,
        )
        for edital in abertos:
            if edital.fonte not in ("pncp", "sanepar") or edital.veredito is None:
                continue
            lida = obter_analise(sessao, edital.fonte, edital.id_na_fonte, modelo)
            if lida is None:
                continue
            exigencias = ExigenciasAnalise.model_validate(lida.analise.exigencias)
            candidatos.append(
                Candidato(
                    id_publico=edital.id_publico,
                    fonte=edital.fonte,
                    orgao=edital.orgao_nome,
                    metricas=_metricas_presentes(exigencias),
                )
            )
    excluir = {c.id_publico for c in candidatos if _slug_eval(c.id_publico) in existentes}
    escolhidos = selecionar_variados(candidatos, n, excluir, {"sanepar": minimo_sanepar})
    linhas = [
        f"{c.id_publico}  # {c.fonte}, {c.orgao[:40]}, {len(c.metricas)} campos" for c in escolhidos
    ]
    for linha in linhas:
        typer.echo(linha)
    typer.echo(f"{len(escolhidos)} de {len(candidatos)} candidatos com análise", err=True)
    if saida is not None:
        saida.parent.mkdir(parents=True, exist_ok=True)
        saida.write_text("\n".join(linhas) + "\n", encoding="utf-8", newline="\n")


def _slug_eval(id_publico: str) -> str:
    from radar.analise import slug

    return slug(id_publico)


def _metricas_presentes(exigencias: Any) -> frozenset[str]:
    from radar.analise import metricas_presentes

    return metricas_presentes(exigencias)


@app_avaliar.command("referencia")
def avaliar_referencia(
    ids: Annotated[
        list[str] | None, typer.Argument(help="id_publico (padrão: todos de evals/textos/).")
    ] = None,
    lista: Annotated[Path | None, typer.Option(help="Arquivo com um id por linha.")] = None,
    modo: Annotated[str, typer.Option(help="gravar (chama o modelo) ou replay.")] = "replay",
    teto_usd: Annotated[float, typer.Option("--teto-usd", help="Teto desta rodada.")] = 1.0,
    raiz: OpcaoRaizEvals = RAIZ_EVALS,
) -> None:
    """Gabarito de referência: o modelo de `[referencia]` (config/ia.toml) lê cada texto com o
    prompt professor e grava um rascunho `conferido: false` em evals/referencia/. Nunca toca
    em evals/gabarito/ nem sobrescreve referência que um humano começou a conferir."""
    from radar.analise import (
        CacheArquivos,
        Pedido,
        ProvedorComCache,
        RespostaAusente,
        TetoAtingido,
        carregar_config_ia,
        carregar_config_referencia,
        conjunto_do_edital,
        estimar,
        extrair_referencia,
        gabarito_de_referencia,
        gravar_referencia,
        ler_texto,
        slug,
    )

    if modo not in ("replay", "gravar"):
        typer.echo("use --modo replay|gravar", err=True)
        raise typer.Exit(code=2)
    configurar_logs("WARNING")
    ambiente = obter_config()
    config_ia = carregar_config_ia(ambiente.config_ia)
    ref = carregar_config_referencia(ambiente.config_ia, config_ia)
    alvos = list(ids or []) + (_ler_lista(lista) if lista is not None else [])
    if not alvos:
        alvos = [
            json.loads(c.read_text(encoding="utf-8"))["edital"]
            for c in sorted((raiz / "textos").glob("*.json"))
        ]
    cache = CacheArquivos(raiz / "respostas")
    if modo == "replay":
        provedor = ProvedorComCache(None, cache, "replay", config_ia)
    else:
        if ambiente.ia_provedor != "bedrock":
            typer.echo("modo gravar chama o modelo: defina RADAR_IA_PROVEDOR=bedrock", err=True)
            raise typer.Exit(code=2)
        teto = Decimal(str(teto_usd))

        def teto_da_rodada(pedido: Pedido) -> None:
            previsto = provedor.custo_usd + estimar(pedido, config_ia.preco(pedido.modelo))
            if previsto > teto:
                raise TetoAtingido(f"teto da rodada: US$ {previsto:.4f} > US$ {teto}")

        provedor = ProvedorComCache(
            _criar_provedor_ia(config_ia), cache, "gravar", config_ia, teto_da_rodada
        )
    falhas = 0
    for edital in alvos:
        try:
            texto = ler_texto(raiz, edital)
        except FileNotFoundError:
            typer.echo(f"{edital}: sem textos/{slug(edital)}.json (rode avaliar preparar)")
            falhas += 1
            continue
        antes = provedor.custo_usd
        try:
            extracao = extrair_referencia(texto, provedor, config_ia, ref)
        except RespostaAusente:
            typer.echo(f"{edital}: resposta ausente no cache (use --modo gravar)")
            falhas += 1
            continue
        except TetoAtingido as erro:
            typer.echo(f"{erro}; o que já foi gravado fica em {raiz / 'referencia'}")
            raise typer.Exit(code=1) from erro
        gasto = provedor.custo_usd - antes
        gabarito = gabarito_de_referencia(
            texto,
            extracao,
            ref.modelo,
            _agora().date(),
            conjunto_do_edital(raiz, edital),
            gasto if modo == "gravar" else None,
        )
        desfecho = gravar_referencia(raiz, gabarito)
        typer.echo(
            f"{edital}: {desfecho} ({extracao.trechos} trechos, {extracao.trechos_invalidos} "
            f"inválidos, {extracao.achados_descartados} descartados, US$ {gasto:.4f})"
        )
        falhas += extracao.trechos_invalidos > 0
    typer.echo(f"referência: {len(alvos)} editais, US$ {provedor.custo_usd:.4f} nesta rodada")
    _sair_sem_resultado(falhas)


@app_avaliar.command("auditar")
def avaliar_auditar(
    aplicar: Annotated[
        Path, typer.Option(help="Pasta com um <slug>.json de auditoria por edital.")
    ],
    fora_da_metrica: Annotated[
        list[str] | None,
        typer.Option(
            "--fora-da-metrica", help="`id_publico=motivo`: o edital fica fora da métrica."
        ),
    ] = None,
    relatorio: Annotated[
        Path | None, typer.Option(help="Grava totais, ajustes e dúvidas em markdown.")
    ] = None,
    raiz: OpcaoRaizEvals = RAIZ_EVALS,
) -> None:
    """Aplica a auditoria independente aos gabaritos de evals/referencia/ (confirma, corrige,
    remove, dúvida e faltantes, na convenção de unidades e tipos do pipeline)."""
    from radar.analise import (
        AuditoriaEdital,
        Gabarito,
        ResultadoAuditoria,
        aplicar_auditoria,
        escrever_gabarito,
        relatorio_auditoria,
    )

    fora: dict[str, str] = {}
    for par in fora_da_metrica or []:
        edital, _, motivo = par.partition("=")
        if not motivo.strip():
            typer.echo(f"use --fora-da-metrica id_publico=motivo: {par}", err=True)
            raise typer.Exit(code=2)
        fora[edital.strip()] = motivo.strip()
    resultados: list[ResultadoAuditoria] = []
    falhas = 0
    for arquivo in sorted(aplicar.glob("*.json")):
        destino = raiz / "referencia" / arquivo.name
        if not destino.is_file():
            typer.echo(f"{arquivo.name}: sem gabarito de referência", err=True)
            falhas += 1
            continue
        gabarito = Gabarito.model_validate_json(destino.read_text(encoding="utf-8"))
        if gabarito.auditoria:
            typer.echo(f"{arquivo.name}: já auditado; nada feito")
            continue
        auditoria = AuditoriaEdital.model_validate_json(arquivo.read_text(encoding="utf-8"))
        try:
            novo, resultado = aplicar_auditoria(gabarito, auditoria)
        except ValueError as erro:
            typer.echo(str(erro), err=True)
            falhas += 1
            continue
        escrever_gabarito(destino, novo)
        resultados.append(resultado)
        typer.echo(f"{gabarito.edital}: {dict(resultado.vereditos)}")
    for edital, motivo in fora.items():
        destino = raiz / "referencia" / f"{_slug_eval(edital)}.json"
        if not destino.is_file():
            typer.echo(f"{edital}: sem gabarito de referência", err=True)
            falhas += 1
            continue
        gabarito = Gabarito.model_validate_json(destino.read_text(encoding="utf-8"))
        escrever_gabarito(destino, gabarito.model_copy(update={"fora_da_metrica": motivo}))
    if relatorio is not None:
        relatorio.parent.mkdir(parents=True, exist_ok=True)
        texto = relatorio_auditoria(resultados, fora)
        relatorio.write_text(texto, encoding="utf-8")
    typer.echo(f"auditoria: {len(resultados)} editais aplicados; rode `radar avaliar validar`")
    _sair_sem_resultado(falhas)


@app_avaliar.command("validar")
def avaliar_validar(raiz: OpcaoRaizEvals = RAIZ_EVALS) -> None:
    """Confere esquema dos gabaritos (à mão e de referência) e que todo trecho existe na página
    indicada."""
    from radar.analise import validar_gabaritos

    erros = validar_gabaritos(raiz)
    for erro in erros:
        typer.echo(erro)
    typer.echo(f"{len(erros)} erros")
    _sair_sem_resultado(len(erros))


def _rodar_avaliacao(
    raiz: Path,
    modelo: str,
    modo: str,
    conjunto: str,
    teto_usd: float,
    contra: str,
    estrategia: str,
) -> "Relatorio":
    """Uma rodada do `avaliar`, com os mesmos cheques de `rodar` e `comparar`."""
    from radar.analise import (
        CacheArquivos,
        Pedido,
        ProvedorComCache,
        TetoAtingido,
        avaliar,
        carregar_config_ia,
        chamadas_divididas,
        estimar,
    )

    if (
        modo not in ("replay", "gravar")
        or conjunto not in ("ajuste", "teste", "todos", "casos")
        or contra not in ("gabarito", "referencia")
        or estrategia not in ("unica", "dividida")
    ):
        typer.echo(
            "use --modo replay|gravar, --conjunto ajuste|teste|todos|casos, --contra "
            "gabarito|referencia e --estrategia unica|dividida",
            err=True,
        )
        raise typer.Exit(code=2)
    ambiente = obter_config()
    config_ia = carregar_config_ia(ambiente.config_ia)
    if modelo not in config_ia.modelos:
        typer.echo(f"modelo fora de config/ia.toml: {modelo}", err=True)
        raise typer.Exit(code=2)
    chamadas = None
    if estrategia == "dividida":
        if not config_ia.grupos_divididos:
            typer.echo("sem [extracao_dividida] em config/ia.toml", err=True)
            raise typer.Exit(code=2)
        chamadas = chamadas_divididas(config_ia.grupos_divididos)
    cache = CacheArquivos(raiz / "respostas")
    if modo == "replay":
        provedor = ProvedorComCache(None, cache, "replay", config_ia)
    else:
        if ambiente.ia_provedor != "bedrock":
            typer.echo("modo gravar chama o modelo: defina RADAR_IA_PROVEDOR=bedrock", err=True)
            raise typer.Exit(code=2)
        teto = Decimal(str(teto_usd))

        def teto_da_rodada(pedido: Pedido) -> None:
            previsto = provedor.custo_usd + estimar(pedido, config_ia.preco(pedido.modelo))
            if previsto > teto:
                raise TetoAtingido(f"teto da rodada: US$ {previsto:.4f} > US$ {teto}")

        provedor = ProvedorComCache(
            _criar_provedor_ia(config_ia), cache, "gravar", config_ia, teto_da_rodada
        )
    try:
        return avaliar(
            raiz,
            provedor,
            modelo,
            config_ia,
            conjunto,  # type: ignore[arg-type]  # validado acima
            replay=modo == "replay",
            contra=contra,  # type: ignore[arg-type]  # validado acima
            chamadas=chamadas,
            estrategia=estrategia,
        )
    except TetoAtingido as erro:
        typer.echo(f"{erro}; as respostas já gravadas ficam em {raiz / 'respostas'}")
        raise typer.Exit(code=1) from erro


@app_avaliar.command("rodar")
def avaliar_rodar(
    modelo: Annotated[str | None, typer.Option(help="Padrão: modelo_padrao.")] = None,
    modo: Annotated[str, typer.Option(help="replay (sem custo) ou gravar.")] = "replay",
    conjunto: Annotated[
        str, typer.Option(help="ajuste, teste, todos ou casos (só a bateria de evals/casos).")
    ] = "todos",
    teto_usd: Annotated[float, typer.Option("--teto-usd", help="Teto desta rodada.")] = 1.0,
    contra: Annotated[
        str, typer.Option(help="gabarito (feitos à mão) ou referencia (evals/referencia/).")
    ] = "gabarito",
    estrategia: Annotated[
        str, typer.Option(help="unica (produção) ou dividida (uma chamada por grupo).")
    ] = "unica",
    saida: Annotated[Path | None, typer.Option(help="Grava o relatório em markdown.")] = None,
    raiz: OpcaoRaizEvals = RAIZ_EVALS,
) -> None:
    """Roda a extração sobre o corpus e imprime a tabela de precisão e recall por campo."""
    from radar.analise import INSTRUCAO_GRAVAR, carregar_config_ia, para_markdown

    configurar_logs("WARNING")
    modelo = modelo or carregar_config_ia(obter_config().config_ia).modelo_padrao
    relatorio = _rodar_avaliacao(raiz, modelo, modo, conjunto, teto_usd, contra, estrategia)
    texto = para_markdown(relatorio)
    typer.echo(texto)
    if saida is not None:
        saida.parent.mkdir(parents=True, exist_ok=True)
        saida.write_text(texto, encoding="utf-8", newline="\n")
    if relatorio.ausentes:
        faltam = len(relatorio.ausentes)
        typer.echo(f"{faltam} respostas ausentes: {INSTRUCAO_GRAVAR} --modelo {modelo}")
        raise typer.Exit(code=1)
    if relatorio.casos_falhos:
        typer.echo(f"casos que falharam: {', '.join(relatorio.casos_falhos)}")
        raise typer.Exit(code=1)


@app_avaliar.command("comparar")
def avaliar_comparar(
    modelos: Annotated[
        str,
        typer.Option(
            help="Separados por vírgula; `modelo@dividida` mede a extração dividida desse modelo."
        ),
    ],
    contra: Annotated[str, typer.Option(help="gabarito ou referencia.")] = "referencia",
    conjunto: Annotated[str, typer.Option(help="ajuste, teste ou todos.")] = "todos",
    saida: Annotated[Path | None, typer.Option(help="Grava o comparativo em markdown.")] = None,
    raiz: OpcaoRaizEvals = RAIZ_EVALS,
) -> None:
    """Comparativo por campo (precisão, recall, F1, alucinação, custo por edital e latência)
    das respostas já gravadas (replay, sem custo). Grave antes com `rodar --modo gravar`."""
    from radar.analise import carregar_pesos, comparativo_para_markdown

    configurar_logs("WARNING")
    pesos = carregar_pesos(obter_config().config_ia)
    relatorios = []
    for item in (m.strip() for m in modelos.split(",") if m.strip()):
        modelo, _, estrategia = item.partition("@")
        relatorios.append(
            _rodar_avaliacao(raiz, modelo, "replay", conjunto, 0.0, contra, estrategia or "unica")
        )
    texto = comparativo_para_markdown(relatorios, pesos)
    typer.echo(texto)
    if saida is not None:
        saida.parent.mkdir(parents=True, exist_ok=True)
        saida.write_text(texto, encoding="utf-8", newline="\n")


@app_avaliar.command("conferencia")
def avaliar_conferencia(
    lote: Annotated[str, typer.Option(help="Nome do lote (vira o nome do arquivo).")],
    editais: Annotated[
        str | None, typer.Option(help="id_publico separados por vírgula (padrão: todos).")
    ] = None,
    amostra: Annotated[
        int | None, typer.Option(min=1, help="Quantos cartões (sorteio por campo).")
    ] = None,
    semente: Annotated[int, typer.Option(help="Semente do sorteio.")] = 1,
    auditoria: Annotated[
        int | None,
        typer.Option(
            min=0,
            help="Só a auditoria: todo item em dúvida mais N corrigidos ou acrescentados nos "
            "campos que decidem a participação.",
        ),
    ] = None,
    incluir_conferidos: Annotated[
        bool, typer.Option("--incluir-conferidos", help="Mostra de novo o que já foi conferido.")
    ] = False,
    saida: Annotated[
        Path | None, typer.Option(help="Padrão: evals/conferencia/<lote>.html (fora do git).")
    ] = None,
    raiz: OpcaoRaizEvals = RAIZ_EVALS,
) -> None:
    """Página HTML local para conferir os gabaritos de referência no celular: certo, errado ou
    corrigir em cada item, e um botão que baixa o JSON das respostas (`avaliar aplicar`)."""
    from radar.analise import cartoes_da_auditoria, cartoes_do_lote, pagina_html

    lista = None if editais is None else [e.strip() for e in editais.split(",") if e.strip()]
    if auditoria is not None:
        cartoes = cartoes_da_auditoria(raiz, auditoria, semente)
    else:
        cartoes = cartoes_do_lote(raiz, lista, amostra, semente, incluir_conferidos)
    if not cartoes:
        typer.echo("nenhum cartão: sem gabarito de referência (ou tudo já conferido)", err=True)
        raise typer.Exit(code=1)
    destino = saida or (raiz / "conferencia" / f"{lote}.html")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(pagina_html(lote, cartoes, _agora().date()), encoding="utf-8")
    typer.echo(f"{destino}: {len(cartoes)} cartões")


@app_avaliar.command("aplicar")
def avaliar_aplicar(
    respostas: Annotated[Path, typer.Argument(help="JSON baixado da página de conferência.")],
    por: Annotated[str, typer.Option(help="Quem conferiu (padrão: o nome da página).")] = "",
    raiz: OpcaoRaizEvals = RAIZ_EVALS,
) -> None:
    """Aplica as respostas aos gabaritos de evals/referencia/ (por item e por campo)."""
    from radar.analise import Respostas, aplicar_respostas, escrever_gabarito

    dados = Respostas.model_validate_json(respostas.read_text(encoding="utf-8"))
    resultado = aplicar_respostas(raiz, dados, _agora().date(), escrever_gabarito, por)
    for erro in resultado.erros:
        typer.echo(erro, err=True)
    typer.echo(
        f"{resultado.aplicadas} respostas aplicadas em {len(resultado.arquivos)} gabaritos; "
        f"{len(resultado.completos)} ficaram conferidos por inteiro; "
        f"{len(resultado.erros)} erros. Rode `radar avaliar validar`."
    )
    _sair_sem_resultado(len(resultado.erros))


@app_avaliar.command("amostra")
def avaliar_amostra(
    n: Annotated[int, typer.Option(min=1, help="Quantos editais.")] = 10,
    modelo: Annotated[str | None, typer.Option(help="Padrão: modelo_padrao.")] = None,
    todas_versoes: Annotated[
        bool, typer.Option("--todas-versoes", help="Inclui análises de versões antigas do prompt.")
    ] = False,
    saida: Annotated[Path | None, typer.Option(help="Grava o markdown (para colar no PR).")] = None,
) -> None:
    """As análises mais novas de `n` editais reais, campo a campo, em markdown para revisão
    humana num PR (lê o banco, sem IA)."""
    from radar.analise import (
        AnaliseAmostra,
        amostra_para_markdown,
        analises_recentes,
        carregar_config_ia,
    )
    from radar.analise import Exigencias as ExigenciasAnalise

    configurar_logs("WARNING")
    caminho_ia = obter_config().config_ia
    config_ia = carregar_config_ia(caminho_ia)
    modelo = modelo or config_ia.modelo_padrao
    versao = None if todas_versoes else _versao_configurada(caminho_ia, config_ia)
    with _criar_sessao() as sessao:
        analises = [
            AnaliseAmostra(
                id_publico=f"{a.fonte}~{a.id_na_fonte}",
                modelo=a.modelo,
                veredito=a.veredito,
                incompleta=a.incompleta,
                criada_em=a.criada_em.date().isoformat(),
                custo_usd=a.custo_usd,
                exigencias=ExigenciasAnalise.model_validate(a.exigencias),
            )
            for a in analises_recentes(sessao, modelo, n, versao)
        ]
    titulo = f"Amostra de {len(analises)} análises ({modelo}, prompt {versao or 'todas'})"
    texto = amostra_para_markdown(analises, titulo)
    typer.echo(texto)
    if saida is not None:
        saida.parent.mkdir(parents=True, exist_ok=True)
        saida.write_text(texto, encoding="utf-8", newline="\n")


@app.command()
def recomparar() -> None:
    """Refaz o veredito de todas as análises com o perfil atual (sem IA, sem custo).

    O perfil é o do banco, se há; senão o de `RADAR_CONFIG_PERFIL`. Análise que não recompara
    é pulada e contada; a pendência de recálculo do perfil fecha mesmo assim.
    """
    from radar.analise import recomparar_com_perfil_vigente

    configurar_logs()
    sessao = _criar_sessao()
    try:
        resultado = recomparar_com_perfil_vigente(sessao, obter_config().config_perfil, _agora())
    finally:
        sessao.close()
    # Pulada: análise que não recompara (exigências num formato antigo); fica como estava e o
    # log diz qual (`recomparacao_pulada`, com o id e o tipo do erro).
    puladas = f", {resultado.puladas} puladas" if resultado.puladas else ""
    typer.echo(
        f"recomparar: {resultado.analises} análises, {resultado.mudaram} mudaram de veredito"
        f"{puladas}"
    )


# ---------- Resumo diário por e-mail ----------

app_resumo = typer.Typer(help="Resumo diário por e-mail (dias úteis).", no_args_is_help=True)
app.add_typer(app_resumo, name="resumo")


def _criar_correio() -> Correio:
    from radar.comum.config import regiao_aws

    return CorreioSES(regiao_aws())


def _modelo_e_perfil(sessao: Session) -> tuple[str | None, bool]:
    """O modelo padrão de config/ia.toml (None sem o arquivo) e se o perfil é real."""
    from radar.analise import carregar_config_ia, ler_perfil_resumo

    try:
        modelo: str | None = carregar_config_ia(obter_config().config_ia).modelo_padrao
    except FileNotFoundError:
        modelo = None
    perfil = ler_perfil_resumo(sessao)
    return modelo, perfil is not None and not perfil.exemplo


def _base_do_resumo(
    sessao: Session, criterios: Criterios, agora: datetime, modelo: str | None
) -> list[EditalResumo]:
    """A base do `GET /api/painel`: todos os abertos, com os "Não vamos", sem corte."""
    return filtrar_editais(
        sessao,
        criterios,
        agora,
        limite=None,
        modelo_analise=modelo,
        recorte=Recorte(incluir_nao_vamos=True),
    )


@app_resumo.command("enviar")
def resumo_enviar(
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Imprime o e-mail; não envia nem grava.")
    ] = False,
    para: Annotated[
        list[str] | None,
        typer.Option(
            "--para",
            help="Destinatário (repetível); padrão: RADAR_RESUMO_DESTINATARIOS.",
        ),
    ] = None,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Envia o resumo do dia (prazos críticos, novos, alterados) com a agenda .ics anexa.

    Um envio por destinatário e dia (tabela `resumo_enviado`): a segunda execução do dia não
    envia e sai com 0. Falha do SES não grava a linha (a próxima execução reenvia) e sai com 1.
    """
    configurar_logs()
    ambiente = obter_config()
    destinatarios = [p.strip().lower() for p in para or [] if p.strip()] or (
        ambiente.destinatarios_do_resumo()
    )
    if not dry_run and (not destinatarios or not ambiente.resumo_remetente):
        typer.echo("resumo: falta RADAR_RESUMO_DESTINATARIOS ou RADAR_RESUMO_REMETENTE", err=True)
        raise typer.Exit(code=2)
    if dry_run and not destinatarios:
        typer.echo("aviso: nenhum destinatário configurado; o envio sairia com 2", err=True)
    criterios = carregar_criterios(config)
    agora = _agora()
    dia = agora.astimezone(FUSO).date()
    falhas_envio = 0
    from radar.analise import campos_medidos, medido

    # Prazos lidos pela IA sem acerto medido saem na agenda como "a conferir".
    prazos_medidos = medido("prazo_processo", campos_medidos())
    with _criar_sessao() as sessao:
        modelo, considerar = _modelo_e_perfil(sessao)
        editais = _base_do_resumo(sessao, criterios, agora, modelo)
        falhas = [
            (falha.fonte, falha.motivo)
            for falha in falhas_de_coleta(sessao, agora, [fonte.value for fonte in Fonte])
        ]
        # Triado que saiu dos abertos por situação anormal: entra em "Alterados" e na
        # agenda como evento cancelado.
        fora = acompanhados_fora_dos_abertos(sessao, criterios, agora, modelo)
        conhecidos = [(e.fonte, e.id_na_fonte) for e in [*editais, *fora]]
        alvos: list[str | None] = list(destinatarios) if destinatarios else [None]
        # Desde quando e as mudanças de cada destinatário; os editais das mudanças saem numa
        # consulta só (a união), fora do laço.
        desdes = {d: ultimo_envio(sessao, d) for d in alvos}
        mudancas_de = {d: mudancas_desde(sessao, desdes[d] or inicio_padrao(agora)) for d in alvos}
        todas = [m for lista in mudancas_de.values() for m in lista or []]
        extras = editais_das_mudancas(sessao, criterios, todas, conhecidos, modelo, agora)
        sessao.rollback()
        correio = None if dry_run else _criar_correio()
        for destinatario in alvos:
            desde = desdes[destinatario]
            resumo = montar_resumo(
                editais,
                agora,
                desde=desde,
                considerar_veredito=considerar,
                url_painel=ambiente.url_painel,
                falhas=falhas,
                mudancas=mudancas_de[destinatario],
                editais_fora=[*fora, *extras],
            )
            eventos = eventos_da_agenda(
                sessao,
                [*resumo.acompanhados, *fora],
                modelo,
                ambiente.url_painel,
                prazos_medidos=prazos_medidos,
            )
            ics = gerar_ics(eventos, agora)
            if dry_run or correio is None or destinatario is None:
                sessao.rollback()
                typer.echo(f"Assunto: {resumo.assunto}\n")
                typer.echo(resumo.texto)
                typer.echo(f"(anexo radar.ics: {len(eventos)} eventos; dry-run, nada enviado)")
                continue
            if not reservar_envio(sessao, dia, destinatario, agora):
                sessao.rollback()
                typer.echo(f"resumo: já enviado hoje ({dia.isoformat()}); nada a fazer")
                continue
            mensagem = MensagemEmail(
                remetente=ambiente.resumo_remetente or "",
                destinatario=destinatario,
                assunto=resumo.assunto,
                texto=resumo.texto,
                html=resumo.html,
                anexos=(
                    Anexo(
                        "radar.ics",
                        "text/calendar",
                        ics.encode("utf-8"),
                        (("method", "PUBLISH"),),
                    ),
                ),
            )
            try:
                id_mensagem = correio.enviar(mensagem)
            except ErroCorreio as erro:
                sessao.rollback()
                falhas_envio += 1
                # Sem o destinatário no log: só a contagem e o tipo do erro.
                logger.error("resumo_falhou", extra={"erro": str(erro)})
                continue
            marcar_id_mensagem(sessao, dia, destinatario, id_mensagem)
            sessao.commit()
            logger.info(
                "resumo_enviado",
                extra={
                    "prazos": resumo.prazos,
                    "novos": resumo.novos,
                    "alterados": resumo.alterados,
                    "eventos": len(eventos),
                },
            )
            typer.echo(f"resumo: enviado ({resumo.assunto})")
    if falhas_envio:
        typer.echo(f"resumo: {falhas_envio} envio(s) falharam", err=True)
        raise typer.Exit(code=1)


@app.command()
def api(
    porta: Annotated[int, typer.Option(min=1, max=65535, help="Porta local da API.")] = 8000,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Sobe a API JSON local em 127.0.0.1; a triagem gravada aqui fica como `local`."""
    from radar.api.app import criar_app
    from radar.api.identidade import IDENTIDADE_LOCAL

    configurar_logs()
    app_local = criar_app(config_filtro=config, identidade_fixa=IDENTIDADE_LOCAL)
    uvicorn.run(app_local, host="127.0.0.1", port=porta)


@app_ia.command("saude")
def ia_saude(
    modelo: Annotated[str | None, typer.Option(help="Padrão: modelo_padrao.")] = None,
    como_json: Annotated[bool, typer.Option("--json", help="Saída em JSON (a da API).")] = False,
) -> None:
    """Saúde da IA nos últimos 7 e 30 dias, por fonte, tirada das análises gravadas."""
    from radar.analise import (
        carregar_config_ia,
        saude_da_ia,
        saude_para_texto,
    )
    from radar.api.modelos import saude_ia_out

    configurar_logs("WARNING")
    caminho_ia = obter_config().config_ia
    config_ia = carregar_config_ia(caminho_ia)
    modelo = modelo or config_ia.modelo_padrao
    versao = _versao_configurada(caminho_ia, config_ia)
    sessao = _criar_sessao()
    try:
        saude = saude_da_ia(sessao, _agora(), modelo, versao)
    finally:
        sessao.close()
    if como_json:
        typer.echo(saude_ia_out(saude).model_dump_json(indent=2))
    else:
        typer.echo(saude_para_texto(saude), nl=False)


@app_evals.command("relatorio")
def evals_relatorio(
    modelo: Annotated[str | None, typer.Option(help="Padrão: modelo_padrao.")] = None,
    conjunto: Annotated[
        str, typer.Option(help="ajuste (padrão) ou teste: o teste só no fim, uma vez.")
    ] = "ajuste",
    raiz: OpcaoRaizEvals = RAIZ_EVALS,
) -> None:
    """Recall por campo, precisão do lastro e falso apto das análises gravadas (sem IA).

    Usa só os gabaritos conferidos do conjunto; sem nenhum, diz isso e sai sem abrir o banco.
    Análise em outra versão do prompt ou sobre outros documentos sai como incomparável.
    """
    from radar.analise import (
        AnaliseParaEval,
        Exigencias,
        RelatorioGravadas,
        carregar_config_ia,
        gabaritos_conferidos,
        gravadas_para_texto,
        obter_analise,
        perfil_vigente,
        relatorio_gravadas,
    )

    if conjunto not in ("ajuste", "teste"):
        typer.echo("use --conjunto ajuste|teste", err=True)
        raise typer.Exit(code=2)
    configurar_logs("WARNING")
    ambiente = obter_config()
    config_ia = carregar_config_ia(ambiente.config_ia)
    modelo = modelo or config_ia.modelo_padrao
    gabaritos = [g for g in gabaritos_conferidos(raiz) if g.conjunto == conjunto]
    if not gabaritos:
        typer.echo(gravadas_para_texto(RelatorioGravadas(conjunto=conjunto), modelo), nl=False)
        return
    analises: dict[str, AnaliseParaEval] = {}
    sessao = _criar_sessao()
    try:
        # O mesmo perfil das análises gravadas: o do banco, se há; senão a origem configurada.
        perfil = perfil_vigente(sessao, ambiente.config_perfil)
        for gabarito in gabaritos:
            chave = separar_id_publico(gabarito.edital)
            lida = None if chave is None else obter_analise(sessao, *chave, modelo)
            if lida is not None:
                a = lida.analise
                analises[gabarito.edital] = AnaliseParaEval(
                    exigencias=Exigencias.model_validate(a.exigencias),
                    incompleta=a.incompleta,
                    versao_prompt=a.versao_prompt,
                    hash_documentos=a.hash_documentos,
                    veredito=a.veredito,
                )
    finally:
        sessao.close()
    relatorio = relatorio_gravadas(
        raiz,
        gabaritos,
        analises,
        perfil,
        # A versão da rodada de produção (com a verificação e a arbitragem do ia.toml): com a
        # de sempre, toda análise feita com a arbitragem ligada saía "incomparável".
        _versao_configurada(ambiente.config_ia, config_ia),
        conjunto,  # type: ignore[arg-type]  # validado acima
    )
    typer.echo(gravadas_para_texto(relatorio, modelo))


def _criar_provedor_embedding(config: "ConfigEmbeddings") -> "ProvedorEmbedding":
    from radar.analise import ProvedorTitan

    return ProvedorTitan(config)


@app_talvez.command("calcular")
def talvez_calcular(
    dias: Annotated[
        int | None, typer.Option(min=1, max=365, help="Janela em dias (padrão: config/ia.toml).")
    ] = None,
    limite: Annotated[
        int | None,
        typer.Option(min=0, help="Máximo de embeddings novos (padrão: config/ia.toml)."),
    ] = None,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Embeda os objetos que faltam (triados, sementes e fora do filtro) e refaz a lista.

    Com `RADAR_IA_PROVEDOR=desligado` (ou `--limite 0`) não chama o Bedrock: só recalcula com
    os vetores já gravados. O gasto entra no teto mensal da IA e no teto próprio.
    """
    from radar.analise import ObjetoParaEmbedar, carregar_config_embeddings, embedar_objetos

    configurar_logs()
    ambiente = obter_config()
    config_emb = carregar_config_embeddings(ambiente.config_ia)
    criterios = carregar_criterios(config)
    janela = dias or config_emb.janela_dias
    maximo = config_emb.max_por_rodada if limite is None else min(limite, config_emb.max_por_rodada)
    agora = _agora()
    with telemetria_do_processo("radar-talvez"), _criar_sessao() as sessao:
        if ambiente.ia_provedor == "desligado" or maximo == 0:
            typer.echo("talvez: embeddings desligados; só recalcula com os vetores gravados")
        else:
            alvos = alvos_embedding(
                sessao,
                criterios,
                agora,
                janela,
                config_emb.modelo,
                maximo,
                config_emb.max_caracteres,
            )
            sessao.commit()
            resultado = embedar_objetos(
                sessao,
                [ObjetoParaEmbedar(a.fonte, a.id_na_fonte, a.objeto) for a in alvos],
                _criar_provedor_embedding(config_emb),
                config_emb,
                _agora,
                limite=maximo,
            )
            typer.echo(
                f"embeddings: {resultado.novos} novos, {resultado.reaproveitados} reaproveitados, "
                f"{resultado.ja_atuais} já atuais, {resultado.falhas} falhas, "
                f"{resultado.pendentes} pendentes, {resultado.tokens} tokens, "
                f"US$ {resultado.custo_usd:.6f}"
            )
            if resultado.motivo_parada:
                typer.echo(f"embeddings: parou por {resultado.motivo_parada}")
        resumo = calcular_talvez(
            sessao,
            criterios,
            agora,
            janela,
            config_emb.modelo,
            ParametrosTalvez(
                k_vizinhos=config_emb.k_vizinhos,
                peso_sementes=config_emb.peso_sementes,
                minimo_por_classe=config_emb.minimo_por_classe,
            ),
        )
        sessao.commit()
    if resumo.metodo is None:
        typer.echo("talvez: nenhum edital triado nem semente com vetor; lista vazia")
        return
    typer.echo(
        f"talvez: {resumo.candidatos} candidatos ({resumo.metodo}; "
        f"{resumo.positivos} positivos, {resumo.negativos} não vamos, {resumo.sementes} sementes)"
    )


@app_mercado.command("carregar")
def mercado_carregar(
    arquivo: Annotated[
        Path,
        typer.Option(
            exists=True,
            dir_okay=False,
            help="CSV de indicadores (scripts/sinisa_para_csv.py gera a partir do SINISA).",
        ),
    ],
    fonte: Annotated[
        str | None, typer.Option(help='Rótulo da origem quando o CSV não traz ("SINISA 2023").')
    ] = None,
    ano: Annotated[
        int | None, typer.Option(min=1990, max=2100, help="Ano quando o CSV não traz.")
    ] = None,
    todas_ufs: Annotated[
        bool, typer.Option("--todas-ufs", help="Grava todas as UFs, não só as do filtro.")
    ] = False,
    config: OpcaoConfig = ARQUIVO_CONFIG,
) -> None:
    """Carrega indicadores de água por município e ano em `indicador_municipio` (upsert)."""
    configurar_logs()
    try:
        linhas = ler_arquivo(arquivo, fonte_padrao=fonte, ano_padrao=ano)
    except ErroCsv as erro:
        typer.echo(f"mercado: {erro}", err=True)
        raise typer.Exit(code=2) from None
    lidas = len(linhas)
    if lidas == 0:
        # Código IBGE fora de 7 dígitos (o SNIS antigo usa 6), ano, UF ou nome faltando.
        typer.echo(
            "mercado: nenhuma linha válida (código IBGE de 7 dígitos, ano, UF e município são "
            "obrigatórios em cada linha)",
            err=True,
        )
        raise typer.Exit(code=2)
    if not todas_ufs:
        ufs = set(carregar_criterios(config).ufs)
        linhas = [linha for linha in linhas if linha.uf in ufs]
    with _criar_sessao() as sessao:
        gravadas = gravar_indicadores(sessao, linhas)
        sessao.commit()
    typer.echo(f"mercado: {lidas} linhas válidas, {gravadas} gravadas")
