"""O perfil da empresa no banco (`perfil_empresa`, migração 0035) e qual perfil vale.

**Qual perfil vale (um lugar só: `perfil_vigente`).** As tarefas que comparam edital com perfil
(`radar analisar`, `radar recomparar`, `radar evals relatorio`) usam, nesta ordem:

1. a linha de `perfil_empresa`, se existe (gravada pela tela ou pela carga inicial);
2. senão, a origem de `RADAR_CONFIG_PERFIL` (arquivo ou `s3://...`), como antes da 0035.

Com perfil no banco a origem configurada nem é lida: mudar o arquivo deixa de ter efeito.

**Carga inicial (`importar_perfil_da_origem`, só o `radar analisar` chama).** Com a tabela
vazia e o perfil da origem diferente do de exemplo (`exemplo = false`), ele é gravado no banco,
com autor "importado do arquivo". Nunca passa por cima de uma linha que já existe (o INSERT é
`ON CONFLICT DO NOTHING`), e o perfil de exemplo do repositório nunca é importado.

**Recalcular.** Gravar o perfil zera `recomparado_em`. A Lambda da API não recompara (15 s de
limite e nenhum UPDATE em `analise_edital`): quem recompara é a tarefa, que conecta como dono do
banco (`preparar_perfil_da_rodada` no começo do `radar analisar`, ou `radar recomparar`), e ao
terminar grava `recomparado_em` e o `perfil_resumo`.

As funções recebem `Session`. As da API (`ler_perfil_gravado`, `gravar_perfil`,
`historico_do_perfil`, `pendencias_do_perfil`) não fazem commit; as das tarefas fazem, porque a
recomparação commita por lote.
"""

import logging
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select, tuple_, update
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.orm import Session

from radar.analise.comparacao import (
    MARCA_PERFIL_NAO_LISTA,
    MOTIVO_SEM_DADO_NO_PERFIL,
    PERFIL_SEM_ATESTADO_QUE_CASE,
)
from radar.analise.modelos import AnaliseEdital, PerfilEmpresa, PerfilEmpresaHistorico
from radar.analise.perfil import DadosPerfil, Perfil, carregar_perfil_de, validar_perfil_lido
from radar.analise.perfil_resumo import gravar_perfil_resumo
from radar.analise.pipeline import Recomparacao, recomparar
from radar.comum.rotulos import rotulo_campo_analise

logger = logging.getLogger(__name__)

AUTOR_IMPORTACAO = "importado do arquivo"
SUB_IMPORTACAO = "importacao"
HISTORICO_MAX = 20
# Chaves de edital por consulta nas pendências (o `IN` de tuplas não cresce sem limite).
_LOTE_PENDENCIAS = 500


@dataclass(frozen=True)
class PerfilGravado:
    dados: DadosPerfil
    # E-mail de quem gravou, ou `AUTOR_IMPORTACAO`.
    alterado_por: str
    alterado_em: datetime
    # Os vereditos gravados ainda são do perfil anterior (o `radar analisar` recompara).
    recalculo_pendente: bool


@dataclass(frozen=True)
class AlteracaoPerfil:
    por: str
    em: datetime


@dataclass(frozen=True)
class Pendencia:
    campo: str
    rotulo: str
    # Quantos editais têm o campo em `verificar` na análise mais nova.
    editais: int


def _pendente(linha: PerfilEmpresa) -> bool:
    return linha.recomparado_em is None or linha.recomparado_em < linha.alterado_em


def _gravado(linha: PerfilEmpresa) -> PerfilGravado:
    return PerfilGravado(
        dados=validar_perfil_lido(DadosPerfil, linha.dados, "banco"),
        alterado_por=linha.alterado_por,
        alterado_em=linha.alterado_em,
        recalculo_pendente=_pendente(linha),
    )


def _linha(sessao: Session, travar: bool = False) -> PerfilEmpresa | None:
    consulta = select(PerfilEmpresa)
    if travar:
        consulta = consulta.with_for_update()
    # `populate_existing`: outra transação pode ter gravado desde a última leitura da sessão.
    return sessao.scalars(consulta.execution_options(populate_existing=True)).one_or_none()


def _em_json(dados: DadosPerfil) -> dict[str, Any]:
    """O que vai para a coluna `dados`: o `Perfil` inteiro, sempre com `exemplo = false`."""
    return Perfil.real(dados).model_dump(mode="json")


def ler_perfil_gravado(sessao: Session) -> PerfilGravado | None:
    """O perfil do banco; None se a tabela está vazia."""
    linha = _linha(sessao)
    return None if linha is None else _gravado(linha)


def _campos_alterados(antes: dict[str, Any], depois: dict[str, Any]) -> list[str]:
    """Os nomes (nunca os valores) dos campos de primeiro nível que mudaram. `exemplo` não é
    campo da tela."""
    return sorted(
        campo for campo in depois if campo != "exemplo" and antes.get(campo) != depois[campo]
    )


def _inserir(sessao: Session, valores: dict[str, Any]) -> bool:
    """Insere a linha única se a tabela está vazia; False se já havia linha (nada muda)."""
    inserida = sessao.execute(
        insert(PerfilEmpresa)
        .values(id=True, **valores)
        .on_conflict_do_nothing(index_elements=["id"])
        .returning(PerfilEmpresa.id)
    ).first()
    return inserida is not None


class PerfilAlteradoPorOutro(Exception):
    """Quem grava partiu de uma versão do perfil que não é mais a gravada."""


def gravar_perfil(
    sessao: Session,
    dados: DadosPerfil,
    por: str,
    por_sub: str,
    agora: datetime,
    visto_em: datetime | None = None,
) -> tuple[PerfilGravado, list[str]]:
    """Grava o perfil inteiro e devolve o gravado e os nomes dos campos que mudaram. Sem commit.

    A versão anterior vai para `perfil_empresa_historico` na mesma transação (a primeira
    gravação não tem anterior) e `recomparado_em` é zerado. O último a gravar vence: a linha é
    travada (`FOR UPDATE`), então duas gravações simultâneas entram em fila e as duas ficam no
    histórico. Gravar o perfil igual ao que já está não muda nada (nem autor, nem histórico,
    nem pede recálculo).

    Com `visto_em` (o `alterado_em` da versão que a tela carregou), só grava se essa ainda é a
    versão gravada; senão `PerfilAlteradoPorOutro`, conferido com a linha já travada. Sem ele,
    vale o último a gravar.
    """
    novo = _em_json(dados)
    valores = {
        "dados": novo,
        "alterado_por": por,
        "alterado_por_sub": por_sub,
        "alterado_em": agora,
        "recomparado_em": None,
    }
    linha = _linha(sessao, travar=True)
    if linha is None:
        if visto_em is not None:
            raise PerfilAlteradoPorOutro  # a tela viu um perfil e a tabela está vazia
        if _inserir(sessao, valores):
            criada = _linha(sessao)
            assert criada is not None
            # Primeira gravação: "mudou" o que veio preenchido.
            return _gravado(criada), sorted(dados.model_fields_set)
        # Outra gravação criou a linha entre o SELECT e o INSERT: agora ela existe.
        linha = _linha(sessao, travar=True)
        assert linha is not None
    if visto_em is not None and linha.alterado_em != visto_em:
        raise PerfilAlteradoPorOutro
    alterados = _campos_alterados(linha.dados, novo)
    if not alterados:
        return _gravado(linha), []
    sessao.add(
        PerfilEmpresaHistorico(
            dados=linha.dados,
            alterado_por=linha.alterado_por,
            alterado_por_sub=linha.alterado_por_sub,
            alterado_em=linha.alterado_em,
        )
    )
    linha.dados = novo
    linha.alterado_por = por
    linha.alterado_por_sub = por_sub
    linha.alterado_em = agora
    linha.recomparado_em = None
    sessao.flush()
    return _gravado(linha), alterados


def historico_do_perfil(sessao: Session, limite: int = HISTORICO_MAX) -> list[AlteracaoPerfil]:
    """Quem gravou e quando, da alteração mais nova para a mais velha: a versão atual e as
    anteriores (`perfil_empresa_historico`), até `limite`. Nunca os dados."""
    alteracoes: list[AlteracaoPerfil] = []
    atual = sessao.execute(select(PerfilEmpresa.alterado_por, PerfilEmpresa.alterado_em)).first()
    if atual is not None:
        alteracoes.append(AlteracaoPerfil(atual.alterado_por, atual.alterado_em))
    anteriores = sessao.execute(
        select(PerfilEmpresaHistorico.alterado_por, PerfilEmpresaHistorico.alterado_em)
        .order_by(PerfilEmpresaHistorico.alterado_em.desc(), PerfilEmpresaHistorico.id.desc())
        .limit(limite)
    )
    alteracoes.extend(AlteracaoPerfil(por, em) for por, em in anteriores)
    return alteracoes[:limite]


def marcar_recomparado(sessao: Session, alterado_em: datetime, agora: datetime) -> bool:
    """Grava `recomparado_em = agora` se o perfil ainda é o de `alterado_em` (o que a
    recomparação usou). False, sem gravar, se alguém salvou outro no meio: a pendência fica
    para a próxima rodada. Sem commit."""
    gravadas = sessao.execute(
        update(PerfilEmpresa)
        .where(PerfilEmpresa.alterado_em == alterado_em)
        .values(recomparado_em=agora)
        .returning(PerfilEmpresa.id)
    ).first()
    return gravadas is not None


def pendencias_do_perfil(
    sessao: Session, chaves: Collection[tuple[str, str]], modelo: str | None
) -> list[Pendencia]:
    """O que os editais de `chaves` pedem e falta no perfil: por `campo`, quantos editais têm, na
    análise mais nova do `modelo`, item com `situacao = 'verificar'` que seja falta do perfil
    (`_falta_no_perfil`). Do mais pedido para o menos (empate: ordem do nome do campo).

    `verificar` por outro motivo não é pendência do perfil: divergência entre documentos, trecho
    ambíguo, valor exigido sem número, atestado que casa só por termo. Quem chama escolhe os
    editais (a API passa os abertos: `analise` não conhece `edital`). Não depende de haver
    perfil no banco: vem das análises.
    """
    if modelo is None or not chaves:
        return []
    contagem: Counter[str] = Counter()
    ordenadas = sorted(set(chaves))
    for inicio in range(0, len(ordenadas), _LOTE_PENDENCIAS):
        lote = ordenadas[inicio : inicio + _LOTE_PENDENCIAS]
        mais_novas = (
            select(AnaliseEdital.comparacao["itens"])
            .where(
                AnaliseEdital.modelo == modelo,
                tuple_(AnaliseEdital.fonte, AnaliseEdital.id_na_fonte).in_(lote),
            )
            .ext(distinct_on(AnaliseEdital.fonte, AnaliseEdital.id_na_fonte))
            .order_by(
                AnaliseEdital.fonte,
                AnaliseEdital.id_na_fonte,
                AnaliseEdital.criada_em.desc(),
                AnaliseEdital.id.desc(),
            )
        )
        for itens in sessao.scalars(mais_novas):
            contagem.update(_campos_em_verificar(itens))
    return [
        Pendencia(campo, rotulo_campo_analise(campo), editais)
        for campo, editais in sorted(contagem.items(), key=lambda par: (-par[1], par[0]))
    ]


def _falta_no_perfil(item: dict[str, Any]) -> bool:
    """O item da comparação diz que falta algo no perfil. As três marcas são as constantes com
    que `comparacao.py` escreve o item:

    - o `motivo` começa com `MOTIVO_SEM_DADO_NO_PERFIL` (o perfil não tem o dado; o motivo pode
      ter sufixo: conflito, consórcio, campo não medido);
    - o `motivo` contém `MARCA_PERFIL_NAO_LISTA` (qualificação ou documento exigido que o perfil
      não lista; nos documentos a frase pode vir depois de outro motivo);
    - em `atestados`, o `perfil` do item é `PERFIL_SEM_ATESTADO_QUE_CASE`.
    """
    motivo = item.get("motivo")
    if isinstance(motivo, str) and (
        motivo.startswith(MOTIVO_SEM_DADO_NO_PERFIL) or MARCA_PERFIL_NAO_LISTA in motivo
    ):
        return True
    return item.get("campo") == "atestados" and item.get("perfil") == PERFIL_SEM_ATESTADO_QUE_CASE


def _campos_em_verificar(itens: Any) -> set[str]:
    """Os campos com algum item em `verificar` por falta no perfil (um edital conta uma vez por
    campo). O JSONB é lido com cuidado: item fora do formato é ignorado."""
    campos: set[str] = set()
    for item in itens if isinstance(itens, list) else []:
        if not isinstance(item, dict) or item.get("situacao") != "verificar":
            continue
        if not _falta_no_perfil(item):
            continue
        campo = item.get("campo")
        if isinstance(campo, str) and campo.strip():
            campos.add(campo.strip())
    return campos


# ---------- as tarefas (conectam como dono do banco) ----------


def perfil_vigente(sessao: Session, origem: str) -> Perfil:
    """O perfil que vale: o do banco, se há; senão o de `origem` (`RADAR_CONFIG_PERFIL`). A
    ordem está no cabeçalho do módulo."""
    return _perfil_de(_linha(sessao), origem)


def importar_perfil_da_origem(sessao: Session, origem: str, agora: datetime) -> bool:
    """Carga inicial: com a tabela vazia, grava no banco o perfil de `origem`, salvo o de exemplo.
    True se importou. Nunca altera linha existente. Sem commit."""
    if _linha(sessao) is not None:
        return False
    perfil = carregar_perfil_de(origem)
    if perfil.exemplo:
        return False
    importou = _inserir(
        sessao,
        {
            "dados": perfil.model_dump(mode="json"),
            "alterado_por": AUTOR_IMPORTACAO,
            "alterado_por_sub": SUB_IMPORTACAO,
            "alterado_em": agora,
            "recomparado_em": None,
        },
    )
    if importou:
        # Só a contagem: nada do perfil vai para o log.
        logger.info("perfil_importado_da_origem", extra={"campos": len(perfil.model_fields_set)})
    return importou


def recomparar_com_perfil_vigente(sessao: Session, origem: str, agora: datetime) -> Recomparacao:
    """Refaz os vereditos de todas as análises com o perfil que vale, grava o `perfil_resumo` e,
    se o perfil é o do banco, `recomparado_em`. Devolve (análises, quantas mudaram, quantas
    foram puladas). Commita.

    Análise pulada (`pipeline.recomparar`) não segura a pendência: `recomparado_em` é gravado
    mesmo assim, senão a rodada recompararia tudo todo dia por causa de uma análise que nunca
    vai validar. O número de puladas vai no retorno e no log.
    """
    return _recomparar(sessao, _linha(sessao), origem, agora)[0]


def _do_banco(linha: PerfilEmpresa) -> Perfil:
    return Perfil.real(validar_perfil_lido(DadosPerfil, linha.dados, "banco"))


def _perfil_de(linha: PerfilEmpresa | None, origem: str) -> Perfil:
    return carregar_perfil_de(origem) if linha is None else _do_banco(linha)


def _recomparar(
    sessao: Session, linha: PerfilEmpresa | None, origem: str, agora: datetime
) -> tuple[Recomparacao, Perfil]:
    # Lidos antes da recomparação, que commita por lote e expira a linha: se alguém salvar
    # outro perfil no meio, `marcar_recomparado` não casa e a pendência continua.
    alterado_em = None if linha is None else linha.alterado_em
    perfil = _perfil_de(linha, origem)
    resultado = recomparar(sessao, perfil)
    if alterado_em is not None:
        marcar_recomparado(sessao, alterado_em, agora)
    gravar_perfil_resumo(sessao, perfil, agora)
    sessao.commit()
    return resultado, perfil


def preparar_perfil_da_rodada(sessao: Session, origem: str, agora: datetime) -> Perfil:
    """O começo do `radar analisar`: faz a carga inicial se couber, recompara se o perfil do
    banco mudou desde a última recomparação, grava o `perfil_resumo` e devolve o perfil da
    rodada. Commita.

    Perfil que não valida (`PerfilInvalido`) derruba a rodada: sem perfil não há o que comparar.
    Já a recomparação que falha por inteiro (banco, erro inesperado) não derruba: o tipo do erro
    vai para o log, a pendência fica aberta para a próxima rodada e esta segue com o perfil
    vigente. Análise pulada dentro da recomparação não é falha (`recomparar_com_perfil_vigente`).
    """
    if importar_perfil_da_origem(sessao, origem, agora):
        sessao.commit()
    linha = _linha(sessao)
    perfil = _perfil_de(linha, origem)
    if linha is not None and _pendente(linha):
        try:
            resultado, perfil = _recomparar(sessao, linha, origem, agora)
        except Exception as erro:
            sessao.rollback()
            # Só o tipo: a mensagem pode trazer dado do perfil ou texto do edital.
            logger.error("perfil_recomparacao_falhou", extra={"erro": type(erro).__name__})
        else:
            logger.info(
                "perfil_recomparado",
                extra={
                    "analises": resultado.analises,
                    "mudaram": resultado.mudaram,
                    "puladas": resultado.puladas,
                },
            )
            return perfil
    gravar_perfil_resumo(sessao, perfil, agora)
    sessao.commit()
    return perfil
