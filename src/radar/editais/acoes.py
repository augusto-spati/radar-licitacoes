"""Ações no edital: "ver depois", anotações e "a análise está errada". Sem commit.

Tudo aqui é da empresa (como a triagem), em tabelas sem FK para `edital`.

Ver depois × triagem: o adiamento é de quem ainda não decidiu. Só se adia edital sem triagem
(`EditalTriado`), e triar apaga o adiamento na mesma transação (`gravar_triagem`): quem desfaz
a triagem depois recebe o edital de volta na fila, sem uma data esquecida escondendo-o. Quem
esconde é a consulta (`fora_da_fila` e `_na_fila`, em `filtro.py`), nunca um job: passado o dia
`ate`, ou faltando `DIAS_RETA_FINAL` dias ou menos para o encerramento, o edital volta sozinho.
A linha vencida fica na tabela sem efeito, até o próximo adiamento ou a triagem. (Duas
gravações ao mesmo tempo podem deixar um adiamento num edital triado; ele não vale: o triado
não está em Decidir, em Mais adiante nem em `triagem=sem`.)
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from radar.comum.texto_livre import recusar_caractere_invalido
from radar.editais.filtro import FUSO
from radar.editais.modelos import (
    ANOTACAO_MAX,
    CAMPO_CONTESTACAO_MAX,
    TEXTO_CONTESTACAO_MAX,
    TIPOS_CONTESTACAO,
    TRECHO_CONTESTACAO_MAX,
    AnaliseContestacao,
    EditalAdiado,
    EditalAnotacao,
    Triagem,
)
from radar.editais.triagem import edital_existe

# Até quando dá para adiar, em dias de calendário de Brasília a partir de hoje.
DIAS_ADIAR_MAX = 60
# Tetos por edital: anotação e contestação são texto livre, mas não são depósito. O da anotação
# é por autor (só quem escreveu apaga: um teto do edital inteiro travaria quem chega depois, que
# não tem o que apagar); o total do edital é folgado e só segura o abuso.
ANOTACOES_POR_AUTOR_MAX = 50
ANOTACOES_MAX = 300
# O `id` da anotação é `bigint`: fora desta faixa não existe linha (e o banco recusaria o valor).
_ID_MAX = 2**63 - 1
CONTESTACOES_MAX = 100


class EditalTriado(Exception):
    """Só se adia edital sem triagem (a regra está no cabeçalho do módulo)."""


class AnotacoesCheias(Exception):
    """Quem escreve já tem `ANOTACOES_POR_AUTOR_MAX` anotações no edital (pode apagar das suas)."""


class AnotacoesDoEditalCheias(Exception):
    """O edital já tem `ANOTACOES_MAX` anotações, somadas as de todo mundo."""


class AnotacaoDeOutro(Exception):
    """Só quem escreveu a anotação a apaga (o `sub` não é o do autor)."""


class ContestacoesCheias(Exception):
    """O edital já tem `CONTESTACOES_MAX` contestações da análise."""


@dataclass(frozen=True)
class Adiamento:
    ate: date
    por: str
    em: datetime


@dataclass(frozen=True)
class Anotacao:
    id: int
    texto: str
    por: str
    por_sub: str
    em: datetime


@dataclass(frozen=True)
class Contestacao:
    campo: str
    trecho: str
    tipo: str
    texto: str | None
    por: str
    em: datetime


# ---------- ver depois ----------


def adiar(
    sessao: Session, fonte: str, id_na_fonte: str, ate: date, por: str, agora: datetime
) -> Adiamento | None:
    """Adia o edital até o dia `ate` (nesse dia ele volta); o último a gravar vence. Sem commit.

    None se o edital não existe. ValueError se `ate` não é de amanhã até `DIAS_ADIAR_MAX` dias à
    frente (Brasília). `EditalTriado` se o edital já tem triagem. O edital que encerra em até
    `DIAS_RETA_FINAL` dias aceita o adiamento, mas não sai da fila (`fora_da_fila`).
    """
    hoje = agora.astimezone(FUSO).date()
    if ate <= hoje:
        raise ValueError("a data de volta tem de ser depois de hoje")
    if ate > hoje + timedelta(days=DIAS_ADIAR_MAX):
        raise ValueError(f"a data de volta passa de {DIAS_ADIAR_MAX} dias")
    if not edital_existe(sessao, fonte, id_na_fonte):
        return None
    triado = sessao.scalar(
        select(Triagem.estado).where(Triagem.fonte == fonte, Triagem.id_na_fonte == id_na_fonte)
    )
    if triado is not None:
        raise EditalTriado
    valores = {"ate": ate, "por": por, "em": agora}
    sessao.execute(
        insert(EditalAdiado)
        .values(fonte=fonte, id_na_fonte=id_na_fonte, **valores)
        .on_conflict_do_update(index_elements=["fonte", "id_na_fonte"], set_=valores)
    )
    return Adiamento(ate, por, agora)


def desfazer_adiamento(sessao: Session, fonte: str, id_na_fonte: str) -> bool:
    """O edital volta para a fila agora (idempotente). False se o edital não existe; sem
    commit."""
    if not edital_existe(sessao, fonte, id_na_fonte):
        return False
    sessao.execute(
        delete(EditalAdiado).where(
            EditalAdiado.fonte == fonte, EditalAdiado.id_na_fonte == id_na_fonte
        )
    )
    return True


# ---------- anotações ----------


def anotacoes(sessao: Session, fonte: str, id_na_fonte: str) -> list[Anotacao] | None:
    """As anotações do edital, da mais antiga para a mais nova. None se o edital não existe."""
    if not edital_existe(sessao, fonte, id_na_fonte):
        return None
    consulta = (
        select(EditalAnotacao)
        .where(EditalAnotacao.fonte == fonte, EditalAnotacao.id_na_fonte == id_na_fonte)
        .order_by(EditalAnotacao.em, EditalAnotacao.id)
    )
    return [Anotacao(a.id, a.texto, a.por, a.por_sub, a.em) for a in sessao.scalars(consulta)]


def anotar(
    sessao: Session,
    fonte: str,
    id_na_fonte: str,
    texto: str,
    por: str,
    por_sub: str,
    agora: datetime,
) -> Anotacao | None:
    """Acrescenta uma anotação ao edital. Sem commit.

    None se o edital não existe. ValueError para texto vazio, acima de `ANOTACAO_MAX` ou com
    caractere inválido. `AnotacoesCheias` se quem escreve já tem `ANOTACOES_POR_AUTOR_MAX` no
    edital; `AnotacoesDoEditalCheias` se o edital já tem `ANOTACOES_MAX` no total.
    """
    limpo = recusar_caractere_invalido(texto.strip())
    if not limpo:
        raise ValueError("anotação vazia")
    if len(limpo) > ANOTACAO_MAX:
        raise ValueError(f"anotação acima de {ANOTACAO_MAX} caracteres")
    if not edital_existe(sessao, fonte, id_na_fonte):
        return None
    total, do_autor = sessao.execute(
        select(func.count(), func.count().filter(EditalAnotacao.por_sub == por_sub))
        .select_from(EditalAnotacao)
        .where(EditalAnotacao.fonte == fonte, EditalAnotacao.id_na_fonte == id_na_fonte)
    ).one()
    if do_autor >= ANOTACOES_POR_AUTOR_MAX:
        raise AnotacoesCheias
    if total >= ANOTACOES_MAX:
        raise AnotacoesDoEditalCheias
    nova = EditalAnotacao(
        fonte=fonte, id_na_fonte=id_na_fonte, texto=limpo, por=por, por_sub=por_sub, em=agora
    )
    sessao.add(nova)
    sessao.flush()
    return Anotacao(nova.id, limpo, por, por_sub, agora)


def apagar_anotacao(
    sessao: Session, fonte: str, id_na_fonte: str, id_anotacao: int, por_sub: str
) -> bool:
    """Apaga a anotação do edital; a que não existe (ou é de outro edital, ou tem `id` que
    nem cabe na coluna) não é erro.

    False se o edital não existe. `AnotacaoDeOutro` se quem pede não é quem escreveu. Sem
    commit.
    """
    if not edital_existe(sessao, fonte, id_na_fonte):
        return False
    if not 1 <= id_anotacao <= _ID_MAX:
        return True
    da_chave = and_(
        EditalAnotacao.id == id_anotacao,
        EditalAnotacao.fonte == fonte,
        EditalAnotacao.id_na_fonte == id_na_fonte,
    )
    autor = sessao.scalar(select(EditalAnotacao.por_sub).where(da_chave))
    if autor is None:
        return True
    if autor != por_sub:
        raise AnotacaoDeOutro
    sessao.execute(delete(EditalAnotacao).where(da_chave))
    return True


# ---------- a análise está errada ----------


def contestar(
    sessao: Session,
    fonte: str,
    id_na_fonte: str,
    campo: str,
    trecho: str,
    tipo: str,
    texto: str | None,
    por: str,
    por_sub: str,
    agora: datetime,
) -> Contestacao | None:
    """Registra que a análise errou (`errado`) ou deixou passar (`faltou`) um ponto do edital.

    Ancorada em `campo` e `trecho`, não no id da análise; não muda veredito. A mesma pessoa
    contestando de novo o mesmo ponto (campo, trecho e tipo) só troca o texto e a hora: toque
    repetido não duplica. Sem commit.

    None se o edital não existe. ValueError para campo vazio ou longo, tipo fora da lista,
    trecho ou texto acima do limite ou com caractere inválido, ou `faltou` sem trecho nem texto.
    `ContestacoesCheias` se o edital já está no teto.
    """
    campo_limpo = campo.strip()
    trecho_limpo = trecho.strip()
    texto_limpo = (texto or "").strip() or None
    for parte in (campo_limpo, trecho_limpo, texto_limpo or ""):
        recusar_caractere_invalido(parte)
    if not campo_limpo:
        raise ValueError("campo vazio")
    if len(campo_limpo) > CAMPO_CONTESTACAO_MAX:
        raise ValueError(f"campo acima de {CAMPO_CONTESTACAO_MAX} caracteres")
    if tipo not in TIPOS_CONTESTACAO:
        raise ValueError(f"tipo inválido: {tipo!r}")
    if len(trecho_limpo) > TRECHO_CONTESTACAO_MAX:
        raise ValueError(f"trecho acima de {TRECHO_CONTESTACAO_MAX} caracteres")
    if texto_limpo is not None and len(texto_limpo) > TEXTO_CONTESTACAO_MAX:
        raise ValueError(f"texto acima de {TEXTO_CONTESTACAO_MAX} caracteres")
    if tipo == "faltou" and not trecho_limpo and texto_limpo is None:
        raise ValueError("diga o que faltou: o trecho do edital ou um texto")
    if not edital_existe(sessao, fonte, id_na_fonte):
        return None
    do_edital = and_(
        AnaliseContestacao.fonte == fonte, AnaliseContestacao.id_na_fonte == id_na_fonte
    )
    existente = sessao.scalar(
        select(AnaliseContestacao).where(
            do_edital,
            AnaliseContestacao.campo == campo_limpo,
            AnaliseContestacao.trecho == trecho_limpo,
            AnaliseContestacao.tipo == tipo,
            AnaliseContestacao.por_sub == por_sub,
        )
    )
    if existente is not None:
        existente.texto = texto_limpo
        existente.por = por
        existente.em = agora
        sessao.flush()
        return Contestacao(campo_limpo, trecho_limpo, tipo, texto_limpo, por, agora)
    total = sessao.scalar(select(func.count()).select_from(AnaliseContestacao).where(do_edital))
    if (total or 0) >= CONTESTACOES_MAX:
        raise ContestacoesCheias
    sessao.add(
        AnaliseContestacao(
            fonte=fonte,
            id_na_fonte=id_na_fonte,
            campo=campo_limpo,
            trecho=trecho_limpo,
            tipo=tipo,
            texto=texto_limpo,
            por=por,
            por_sub=por_sub,
            em=agora,
        )
    )
    sessao.flush()
    return Contestacao(campo_limpo, trecho_limpo, tipo, texto_limpo, por, agora)


def contestacoes(sessao: Session, fonte: str, id_na_fonte: str) -> list[Contestacao]:
    """As contestações da análise do edital, da mais antiga para a mais nova (vazia se não há,
    ou se o edital não existe)."""
    consulta = (
        select(AnaliseContestacao)
        .where(AnaliseContestacao.fonte == fonte, AnaliseContestacao.id_na_fonte == id_na_fonte)
        .order_by(AnaliseContestacao.em, AnaliseContestacao.id)
    )
    return [
        Contestacao(c.campo, c.trecho, c.tipo, c.texto, c.por, c.em)
        for c in sessao.scalars(consulta)
    ]
