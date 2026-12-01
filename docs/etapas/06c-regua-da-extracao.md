# Etapa 6c: régua por campo e escolha do modelo com números (30/11/2026)

A extração errava campos sem que nada medisse quais. Os 12 gabaritos feitos à mão cobrem só os
10 campos originais e ninguém conferiu ainda; os 12 campos novos de 29/11 não tinham régua.
Esta etapa monta a régua e o processo para que campo novo não entre sem ela.

## Régua

- **Métrica por campo para os 24 campos.** `CAMPOS_EVAL` (`radar/analise/evals.py`) mede valor
  estimado, município, subcontratação, qualificação do profissional, índices contábeis, cada
  campo da ficha de risco (`riscos.<campo>`) e os prazos do processo, além dos 10 originais.
  Gabarito sem a lista `campos` só é medido nos 10 originais: o modelo que acerta um campo
  novo não conta como alucinação contra um gabarito que não o anotou.
- **Gabarito de referência.** `radar avaliar referencia` faz o Claude Sonnet 4.6 ler o texto do
  eval com o prompt "professor" (`prompts/referencia.md`: análise antes dos achados, trechos de
  150 mil caracteres, saída até 12 mil tokens) e passa a resposta pela mesma ancoragem literal e
  pela mesma junção da produção. Grava em `evals/referencia/`, com `conferido: false` e
  `origem: "referencia:<modelo>"`. Nunca escreve em `evals/gabarito/` e nunca sobrescreve uma
  referência que alguém já começou a conferir.
- **Conferência rápida por amostragem.** `radar avaliar conferencia --lote X --amostra 40` gera
  uma página HTML local (em `evals/conferencia/`, fora do git) com um cartão por item: valor,
  trecho, página e link do PDF, e os botões certo, errado e corrigir; campo vazio pergunta "não
  exige mesmo?". O botão do fim baixa um JSON; `radar avaliar aplicar respostas.json` o aplica
  e marca o que foi conferido por item e por campo (`itens_conferidos`, `campos_conferidos`).
  Com todos os campos conferidos, o gabarito inteiro fica `conferido`.
- **Rótulo honesto.** Contra referência, a métrica de campo não conferido sai na seção "contra
  referência, não conferido": serve para comparar modelos entre si, não como acerto absoluto,
  e o modelo da própria referência leva vantagem.

## Comparar modelos

`radar avaliar rodar --modelo X --contra referencia --modo gravar --teto-usd N` grava as
respostas de um modelo; `--estrategia dividida` mede a extração em 3 chamadas focadas por
trecho (grupos em `[extracao_dividida]` de `config/ia.toml`). `radar avaliar comparar --modelos
a,b,c@dividida --contra referencia --saida comparativo.md` junta tudo em replay, sem custo:
precisão, recall, F1 e alucinação por campo, custo por edital e latência por chamada.

Os modelos de avaliação (Sonnet 4.6, Haiku 4.5, Nova Pro, Nova 2 Lite e Nova Lite pelo perfil
`us.`) têm `so_avaliacao = true`: só `radar avaliar` os aceita. Produção continua presa a
foundation model in-region; trocar o modelo de produção é outra decisão, com o comparativo na
mão e a role do analisador ajustada.

## Processo para campo novo

1. Campo novo em `exigencias.Campo` precisa de métrica (`METRICA_DO_CAMPO` e `CAMPOS_EVAL`) e de
   um exemplo no corpus (gabarito ou referência com valor nele, ou um caso). O teste
   `tests/unit/test_cobertura_evals.py` falha sem isso. A lista `PENDENTES` dele só encolhe.
2. Antes do PR que muda prompt ou esquema: `radar avaliar amostra --n 10 --saida amostra.md`
   (lê as análises reais do banco) e cole o markdown no PR para a revisão campo a campo.
3. Mudou o prompt: grave as respostas (`rodar --modo gravar`) e rode `comparar` contra a
   referência antes do merge.

## Teto

`teto_mensal_usd` da IA de produção subiu de US$ 10 para US$ 40 (decisão do Augusto em
30/11/2026: não economizar na qualidade). Os comandos de avaliação têm o próprio `--teto-usd`
por rodada e não entram no teto mensal (rodam com o cache em arquivo, fora do banco).
