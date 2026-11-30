"""Retenção de `pagina_bruta` do PNCP e tamanho do banco (o Neon grátis tem 0,5 GB).

As páginas de retrato já têm limpeza própria (`retratos.limpar_brutos`, depois de cada
processamento). As do PNCP (uma por página de janela) só cresciam. Aqui fica o que é seguro
apagar, lido do código que usa as páginas:

- **Página não processada** (`processada_em` nulo) fica sempre: o consumidor ainda vai lê-la,
  e o frescor do PNCP e o alarme de páginas paradas contam com ela.
- **Janela que não está `concluida`** (pendente, em andamento, em falha) fica inteira: a
  checagem de completude (`fatias._concluir`, consulta `_CONTAGEM`) conta no banco as
  páginas de todas as fatias, e uma falha sem recomeço continua de `proxima_pagina`.
  `janelas_paradas` usa a página mais nova de janela em andamento.
- **Janela com lease vivo** fica: alguém está coletando agora.
- O resto (página processada, coletada antes do corte, de janela concluída e sem lease) não
  é lido por ninguém. A idempotência do consumidor não depende da página: mensagem repetida
  de página apagada sai `pagina_inexistente` e é confirmada; a do edital é o upsert por
  chave com `hash_conteudo`. Janela concluída que o planejador reabre (`_concluida_cedo`)
  recomeça da página 1 e regrava tudo pelo upsert.

O que se perde depois de `dias`: `edital.bruto` guarda só a versão vencedora de cada edital
**válido**. O registro que falhou na validação (log `registro_invalido`) e as versões antigas
de um edital existiam só na página; depois do corte, refazê-los exige chamar o PNCP de novo.
Com `registro_invalido` no log, desligue a limpeza (ou aumente `dias`) até corrigir e
reprocessar (o procedimento está em `docs/etapas/01-carga-incremental.md`).

Invariante de que a limpeza depende: **toda janela que sai de `concluida` recomeça da
página 1** (`_reabrir`; `_reivindicar` não aceita `concluida`). O `EXISTS` lê a janela sem
trava, então uma reabertura que commita durante o `DELETE` ainda perde as páginas velhas;
isso é inofensivo só porque a coleta reaberta regrava 1..T antes da completude. Quem mudar
isso (retomar do meio) precisa travar a janela aqui (`FOR SHARE`).

Cada lote é um `DELETE` curto com commit próprio; as condições da página são repetidas no
`DELETE` (não só na subconsulta), então uma página regravada no meio do caminho
(`processada_em` volta a nulo, `coletada_em` vira agora) é pulada na rechecagem do Postgres.

`DELETE` não encolhe o arquivo: o espaço volta para o próprio Postgres (autovacuum) e é
reusado pelas páginas novas, então o tamanho para de crescer em vez de cair. Para devolver
de vez é preciso `VACUUM FULL pagina_bruta` (trava a tabela; à mão, fora da coleta).
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

RETENCAO_PADRAO_DIAS = 30
LOTE_PADRAO = 5000
# Aviso no log, sem métrica nova: o catálogo do CloudWatch está em 10/10.
AVISO_BANCO_BYTES = 400 * 1024 * 1024
MAIORES_TABELAS = 5

# A janela da página: concluída e sem lease vivo (o mesmo `lease_livre` das fatias).
_APAGAVEL = """
    p.janela_id IS NOT NULL
    AND p.processada_em IS NOT NULL
    AND p.coletada_em < :corte
    AND EXISTS (
        SELECT 1 FROM coleta_janela j
         WHERE j.id = p.janela_id
           AND j.status = 'concluida'
           AND (j.travada_ate IS NULL OR j.travada_ate < now())
    )
"""
_BYTES = "coalesce(pg_column_size(p.conteudo), 0) + coalesce(pg_column_size(p.conteudo_texto), 0)"

_CONTAR = text(
    f"SELECT count(*) AS linhas, coalesce(sum({_BYTES}), 0) AS bytes"
    f" FROM pagina_bruta p WHERE {_APAGAVEL}"
)

_APAGAR_LOTE = text(
    f"""
    WITH alvo AS (
        SELECT p.id FROM pagina_bruta p WHERE {_APAGAVEL} ORDER BY p.id LIMIT :lote
    ), apagadas AS (
        DELETE FROM pagina_bruta p
         USING alvo
         WHERE p.id = alvo.id
           AND p.processada_em IS NOT NULL
           AND p.coletada_em < :corte
        RETURNING {_BYTES} AS bytes
    )
    SELECT count(*) AS linhas, coalesce(sum(bytes), 0) AS bytes FROM apagadas
    """
)


@dataclass(frozen=True)
class ResumoLimpeza:
    linhas: int
    bytes_estimados: int  # conteúdo guardado (já comprimido pelo TOAST), sem cabeçalhos
    lotes: int
    simulado: bool


def limpar_paginas(
    sessao: Session,
    agora: datetime,
    dias: int = RETENCAO_PADRAO_DIAS,
    lote: int = LOTE_PADRAO,
    simular: bool = False,
) -> ResumoLimpeza:
    """Apaga, em lotes com commit próprio, as páginas do PNCP que ninguém mais lê.

    Fica tudo o que foi coletado nos últimos `dias`. `simular` só conta (nenhuma escrita).
    """
    if dias < 1 or lote < 1:
        raise ValueError("dias e lote precisam ser positivos")
    corte = agora - timedelta(days=dias)
    if simular:
        linha = sessao.execute(_CONTAR, {"corte": corte}).one()
        sessao.rollback()  # só leitura: não deixa transação aberta
        resumo = ResumoLimpeza(int(linha.linhas), int(linha.bytes), 0, simulado=True)
    else:
        linhas = bytes_ = lotes = 0
        while True:
            linha = sessao.execute(_APAGAR_LOTE, {"corte": corte, "lote": lote}).one()
            sessao.commit()
            if not linha.linhas:
                break
            lotes += 1
            linhas += int(linha.linhas)
            bytes_ += int(linha.bytes)
            if linha.linhas < lote:
                break
        resumo = ResumoLimpeza(linhas, bytes_, lotes, simulado=False)
    logger.info(
        "paginas_limpas",
        extra={
            "dias": dias,
            "linhas": resumo.linhas,
            "bytes_estimados": resumo.bytes_estimados,
            "lotes": resumo.lotes,
            "simulado": resumo.simulado,
        },
    )
    return resumo


@dataclass(frozen=True)
class TamanhoBanco:
    total_bytes: int
    # (tabela, bytes com índices e TOAST), da maior para a menor
    tabelas: list[tuple[str, int]] = field(default_factory=list)

    @property
    def perto_do_limite(self) -> bool:
        return self.total_bytes > AVISO_BANCO_BYTES


def medir_banco(sessao: Session, maiores: int = MAIORES_TABELAS) -> TamanhoBanco:
    """`pg_database_size` e as maiores tabelas; loga, e avisa acima de 400 MB. Só leitura."""
    total = int(sessao.scalar(text("SELECT pg_database_size(current_database())")) or 0)
    linhas = sessao.execute(
        text(
            "SELECT relname, pg_total_relation_size(relid) AS bytes FROM pg_stat_user_tables"
            " ORDER BY bytes DESC, relname LIMIT :n"
        ),
        {"n": maiores},
    ).all()
    sessao.rollback()
    tamanho = TamanhoBanco(total, [(nome, int(bytes_)) for nome, bytes_ in linhas])
    dados = {
        "total_bytes": tamanho.total_bytes,
        "total_mb": round(tamanho.total_bytes / 1024 / 1024, 1),
        "tabelas": {nome: bytes_ for nome, bytes_ in tamanho.tabelas},
    }
    logger.info("banco_tamanho", extra=dados)
    if tamanho.perto_do_limite:
        logger.warning(
            "banco_perto_do_limite",
            extra={**dados, "limite_aviso_mb": AVISO_BANCO_BYTES // 1024 // 1024},
        )
    return tamanho
