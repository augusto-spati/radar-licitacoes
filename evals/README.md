# Evals da extração de exigências

Mede se a extração com IA acerta as exigências de habilitação, campo a campo, contra um gabarito
feito à mão. O CI roda em replay (respostas commitadas, sem rede e sem custo).

## Arquivos

- `textos/<slug>.json`: páginas extraídas dos documentos do edital (dado público), o
  `valor_estimado` e os documentos usados. `slug` = `id_publico` com `~` e `/` trocados por `_`.
  Gerado por `radar avaliar preparar <id_publico>`, que mascara CPF (`***.***.***-**`) e RG
  (`**.***.***-*`) de pessoas citadas no edital.
- `gabarito/<slug>.json`: `{edital, documentos, conjunto, conferido, conferido_por, conferido_em,
  observacoes, exigencias}`. `exigencias` tem o mesmo formato que o pipeline grava, com o trecho
  literal e a página de cada valor. Campo ausente (`null` ou lista vazia) = o edital não exige.
- `casos/<nome>.json`: `{nome, origem, observacoes, edital, paginas, maximo, minimo, esperado}`
  (`esperado`: ver "Bateria de armadilhas"). Um trecho
  curto que fixa um erro conhecido: `maximo` diz quantos itens cada campo-lista de `Exigencias`
  pode ter (ex.: `{"atestados": 0}` na cláusula de segurança do cabo de aço) e `minimo`, quantos
  precisa ter (o atestado verdadeiro que uma regra nova não pode derrubar). Roda junto do
  conjunto `ajuste`, então texto real só de edital do `ajuste` (`edital` aponta de onde veio);
  caso fora dos limites faz o `rodar` sair com erro. `limite_conhecido` (texto com o motivo)
  marca a falha que já se sabe que é do modelo, não da normalização: o relatório a mostra como
  "falha conhecida" e o `rodar` não sai com erro por ela. Hoje só `cat-profissional` (o Nova
  Lite não devolve a CAT do profissional nessas páginas com nenhum dos prompts medidos).
- `referencia/<slug>.json`: rascunho de gabarito do modelo forte (`radar avaliar referencia`),
  mesmo formato, com `origem: "referencia:<modelo>"`, `campos` (as métricas que anota: todas) e,
  conforme a conferência anda, `itens_conferidos` e `campos_conferidos`. Nunca é gravado em
  `gabarito/`. Ver `docs/etapas/06c-regua-da-extracao.md`.
- `conferencia/<lote>.html`: página local de conferência (fora do git).
- `respostas/<modelo>/<chave>.json`: respostas do modelo em cache (geradas por `--modo gravar`).
- `linha_de_base.json`: F1 por campo do modelo padrão no conjunto `ajuste`; o CI falha se algum
  cair mais de 0,05, se a base for de outro modelo, se o conjunto `ajuste` sumir do relatório ou
  se um campo da base ficar sem F1. `{}` enquanto não houver gabarito conferido. O replay do CI
  roda com a rede bloqueada.

Conjuntos: `ajuste` (pode olhar ao mexer no prompt) e `teste` (só no fim, uma vez).

## Bateria de armadilhas (casos com `esperado`)

Casos pequenos (1 a 3 páginas reais de edital do conjunto `ajuste`), um por padrão de erro já
visto (auditoria de 2026-11-30): consórcio "permitido" lido do art. 14, vedação de consórcio
omitida, garantia de 5% omitida, garantia em reais lida como percentual, quantidade de atestado
zerada, "01 atestado" lido como quantidade, tabela de pontuação lida como habilitação, BDI máximo
lido como BDI de referência, índices com nome e limite em páginas separadas ou com operador
estrito, prazo de impugnação, hora da sessão, ME/EPP exclusiva no cabeçalho, orçamento sigiloso,
prazo de plano de trabalho lido como mobilização e pagamento repetido no termo. Rode a cada troca
de prompt ou de modelo; custa poucos centavos.

- Só os casos (nenhum edital do corpus): `uv run radar avaliar rodar --conjunto casos
  [--modelo <id>]`. Em replay, caso sem resposta gravada aparece como ausente: grave antes com
  `RADAR_IA_PROVEDOR=bedrock uv run radar avaliar rodar --conjunto casos --modo gravar --modelo
  <id> --teto-usd 0.2` (chama o modelo) e commite `respostas/`. O relatório lista cada caso como
  "ok", "FALHOU" (com a regra e o que voltou) ou "falha conhecida".
- `esperado` é uma lista de regras `{"campo": ..., <filtros>, "minimo"?, "maximo"?}`. `campo`:
  campo de `Exigencias` ou `riscos.<campo>`. Filtros: atributo do item = valor (texto sem acento
  e sem caixa; número com 1% de tolerância; `null`; lista = um dos valores) ou `<atributo>_min`
  / `_max`. Nos atestados, `quantidade` e `unidade` são comparadas na unidade canônica (m vira
  km). Sem `minimo` nem `maximo`, pelo menos 1 item casa; `"maximo": 0` = nenhum item assim.
  Exemplos: `{"campo": "consorcio", "valor": "vedado"}`, `{"campo": "consorcio", "valor":
  "permitido", "maximo": 0}`, `{"campo": "atestados", "quantidade": 530.4, "unidade": "m3"}`.
- Adicionar um: copie páginas inteiras de `textos/<slug>.json` (a validação exige cópia exata de
  uma página; edital do `teste`, no gabarito ou na referência, é recusado), escreva `origem`
  (edital, páginas, item) e `observacoes` (a armadilha), ponha a resposta ideal em `IDEAIS`
  (`tests/unit/test_evals_armadilhas.py`) e rode `uv run radar avaliar validar` e o pytest.
  Se nem a resposta ideal passa, a falha é do código: marque `limite_conhecido` começando com
  "código, não o modelo:" e registre em `LIMITES_DO_CODIGO`. Hoje são 5 casos, de 4 causas:
  art. 14 e soma condicional em consórcio (`sinais_do_texto`), hora colada (`horas_do_texto`)
  e "custo estimado ... sigiloso" (`_ORCAMENTO_SIGILOSO`).

## Conferir um gabarito (Augusto)

1. Abra o PDF pela `url` em `documentos` e o `gabarito/<slug>.json` lado a lado.
2. Para cada exigência: o valor está certo? O trecho é literal e está na página indicada? Falta
   alguma exigência? Há alguma que o edital não faz?
3. Corrija o arquivo, rode `uv run radar avaliar validar` (0 erros) e marque `"conferido": true`,
   `"conferido_por": "<nome>"`, `"conferido_em": "<AAAA-MM-DD>"`.
4. Uma semana depois, reanote 3 editais sem olhar o gabarito e anote a concordância em
   `observacoes` (consistência do anotador).

## Conferir por amostragem (referência)

1. `uv run radar avaliar conferencia --lote <nome> --amostra 40` e abra o HTML (no celular,
   copie o arquivo). Marque certo, errado ou corrigir; no campo vazio, "não exige mesmo" ou
   "faltou". O progresso fica no navegador.
2. "Baixar respostas (JSON)" e `uv run radar avaliar aplicar respostas-<nome>.json`.
3. `uv run radar avaliar validar` e commite `referencia/`.

## Rodar

- `uv run radar avaliar rodar` (replay, modelo padrão, todos os conjuntos).
- `RADAR_IA_PROVEDOR=bedrock uv run radar avaliar rodar --modo gravar --modelo <id> --teto-usd 1.0`
  (chama o Bedrock com o perfil AWS da máquina; commite `respostas/`).
- `uv run radar avaliar rodar --contra referencia [--estrategia dividida] [--modelo <id>]`:
  contra os gabaritos de referência (campo não conferido sai rotulado à parte).
- `uv run radar avaliar comparar --modelos a,b,c@dividida --contra referencia --saida x.md`:
  comparativo por campo, em replay.
- `uv run radar avaliar amostra --n 10 --saida amostra.md`: as análises reais mais novas, campo
  a campo, para revisão no PR (lê o banco).
- `uv run radar evals relatorio [--conjunto teste]` (sem IA): recall por campo, precisão do lastro e
  falso "apto" das análises gravadas no banco, contra os gabaritos conferidos (padrão: só `ajuste`).
  Análise de outra versão do prompt ou de outros documentos sai como incomparável. Sem nenhum
  conferido, diz isso.
