# Etapa 8: painel (08a leitura, 08b triagem, 08c prioridade)

A Lista de editais é exaustiva e não responde "o que eu preciso decidir hoje?". A 08a põe na frente dela um **Painel** só de leitura: o que ainda dá tempo de decidir, o que vem mais adiante e se a coleta está em dia. Desenho (revisado por três revisões adversariais): `docs/superpowers/specs/2026-11-28-painel-design.md`; plano: `docs/superpowers/plans/2026-11-28-etapa-08a-painel.md`. A 08b acrescenta a triagem compartilhada (Avaliando, Vamos participar, Não vamos), com escrita autenticada; a 08c deixa cada usuário escolher a prioridade dos critérios.

## Por que

- É a tela que o Augusto mostra ao tio: o que ainda dá tempo de decidir, sem repetir o que já foi descartado.
- Pela Lei 14.133 (art. 55) a obra tem de 10 a 60 dias úteis até a proposta, e atestado, CAT, garantia e visita técnica levam semanas. Decidir "na reta final de 7 dias" é tarde; a janela de decisão é de **20 dias**.
- Na 08a, sem triagem, o painel separava só por prazo; a partir da 08b o que já foi triado sai de Decidir e o "Não vamos" sai dos abertos.

## O que foi feito (08a)

- **`primeiro_visto_em`** (`migrations/versions/0015_painel.py`, `src/radar/editais/registro.py`): marca quando o radar viu o edital pela primeira vez. Só a inserção a grava; o upsert comum a exclui do `SET`, então conteúdo novo, versão mais nova do PNCP e reconciliação de retrato não a renovam. O backfill usa o menor entre `visto_em`, a publicação (convertida de Brasília) e 30 dias atrás: nada que já existia aparece como novo (o PNCP não grava `visto_em` e a Compesa não tem data de publicação, por isso a data-sentinela).
- **Veredito no resumo** (`src/radar/editais/filtro.py`): `LEFT JOIN LATERAL` com a análise mais recente do modelo padrão (`criada_em desc, id desc limit 1`, o critério de `obter_analise`) e o índice `ix_analise_edital_ultima`. `editais` lê `analise_edital` por `table(...)`, sem importar `analise`. O resumo ganha `veredito`, `motivo_verificar` e `primeiro_visto_em`.
- **`perfil_resumo`** (`src/radar/analise/perfil_resumo.py`): uma linha com `exemplo`, `uf_sede`, `valor_maximo_obra`, gravada por `analisar` e `recomparar`. Sem linha, ou com `exemplo = true`, é perfil de exemplo.
- **`GET /api/painel`** (`src/radar/api/app.py`, `src/radar/editais/painel.py`): uma consulta-base dos abertos (a mesma definição `_aberto` da Lista, em Brasília), seções Decidir e Mais adiante separadas em Python e contadores da **mesma base**, nunca de uma lista cortada. Devolve também `perfil_exemplo` e as falhas de coleta.
- **Faixa de coleta** (`src/radar/coleta/frescor.py`, `frontend/src/componentes/AvisoColeta.tsx`): por fonte, aparece só se a fonte está parada há mais de 36 h, nunca rodou ou a última leitura falhou. Fonte fresca com última leitura ok não aparece. A API nunca devolve o texto cru do erro.
- **Rotas e recorte da Lista** (`frontend/src/rotas.tsx`): `/` é o Painel (primeiro no menu), `/editais` é a Lista. A Lista aceita `encerra_em_dias`, `novos` e `veredito` na URL; os contadores do Painel são links para ela. Link antigo `#/?linha=redes&uf=SP` redireciona para `/editais` com os mesmos filtros. Voltar do detalhe e links do 404 e do login apontam para `/editais`.
- **Fila de análise por prazo**: a fila de editais a analisar já sai por prazo de encerramento (`order_by` em `filtro.py`), então o teto mensal de IA vai primeiro para o que vence antes. Não precisou de mudança.
- **E2E** (`frontend/e2e/painel.spec.ts`, `navegacao.spec.ts`): Painel em `/`, contador que leva à Lista filtrada, link antigo, largura do Painel e da Lista no celular. Screenshots do shell regerados no container Linux do CI (o menu ganhou "Painel").

## Decisões da 08a

- **Decidir = sem triagem, encerra em até 20 dias, qualquer veredito exceto inapto**; "sem análise" entra com selo "conferir edital". Inapto não some por engano: fica na Lista com o selo.
- **Dias de calendário em Brasília**: o edital que encerra às 23:59 do 20º dia entra; o de 00:00 do 21º não. Contador e Lista filtrada dão o mesmo número porque usam a mesma consulta.
- **Selo "novo" sem carimbo de visita**: visto pela primeira vez há até 3 dias. Carimbo por pessoa quebrava com dois usuários e dois aparelhos.
- **Perfil de exemplo ignora veredito**: sem aderência verdadeira, o link do contador não filtra por veredito, nenhum selo de aderência aparece e o Painel diz "Aderência indisponível: perfil não carregado" (uma frase, não um aviso por cartão).
- **A faixa só aparece quando algo falhou**, para não virar paisagem.
- **Voltar do detalhe vai para a Lista** (`/editais?...`, com os filtros), e **Entrar cai no Painel**.
- **Índice ascendente** em `analise_edital`: o Postgres o percorre de trás para frente para `criada_em desc, id desc`.
- Cada edital aparece numa seção só; seção vazia vira uma linha de texto; "Mais adiante" vem recolhida.

## O que foi feito (08b)

Desenho: `docs/superpowers/specs/2026-11-28-painel-design.md`; plano: `docs/superpowers/plans/2026-11-28-etapa-08b-triagem.md`.

- **Tabela `triagem`** (`migrations/versions/0016_triagem.py`, `src/radar/editais/triagem.py`): uma linha por edital, sem FK para `edital` (a triagem sobrevive a uma reimportação do edital). Guarda estado, motivo, quem e quando.
- **Papel `radar_api` no banco**: a 0016 cria só o grupo `radar_api` (NOLOGIN) e os grants mínimos. O login e a senha ficam fora do repositório.
- **Login e SSM pelo controlador**: o login `radar_api_lambda` e o parâmetro `database_url_api` são criados no Runbook, com a senha gerada na hora.
- **Identidade pelas claims**: a identidade vem de `requestContext.authorizer.jwt.claims` (`sub`, `email`), lida via Mangum, nunca de cabeçalho. Com `RADAR_EXIGIR_IDENTIDADE=true`, escrita sem claims é 401. A identidade fixa `local` só existe no `radar api` (127.0.0.1).
- **`PUT` e `DELETE /api/triagem`** (`src/radar/api/app.py`, `src/radar/api/identidade.py`): gravação curta e `commit` na mesma requisição (o Neon derruba sessão ociosa em transação). Decisão em `docs/decisoes/0008-api-com-escrita.md`.
- **Cinco seções no painel**: Reta final, Decidir, Acompanhando, Mais adiante e Não vamos. Filtros `triagem` e `nao_vamos` na Lista e na API; os contadores levam à Lista com o mesmo recorte.
- **`TriagemEdital`** (`frontend/src/componentes/TriagemEdital.tsx`): fica fora do link do cartão. Avaliando, Participar (nome acessível "Vamos participar") e Não vamos ficam numa linha só, em três colunas iguais de ponta a ponta, contornadas; o marcado tem fundo e borda de destaque, e "Não vamos" fica em tom de erro, a 12 px do grupo. Quem triou vai na linha de baixo. Todos com 44 px de altura; ver "Alvo de toque" e "Uma linha no celular" nas decisões.
- **`useTriagem` otimista**: aplica o toque na hora e descarta a resposta velha quando um toque mais novo já saiu (respostas fora de ordem não revertem o estado).
- **`Toast` com Desfazer**: aviso de 10 s por edital; falha ou 429 devolve o cartão ao estado anterior e avisa.
- **E2E** (`frontend/e2e/triagem.spec.ts`): marcar e ver quem, Não vamos some e Desfazer volta, Lista com "Mostrar os que não vamos", botões fora do link, aviso em português e, depois de triar (Avaliando num cartão, Não vamos em outro), cada contador com o mesmo número da Lista. No projeto celular, com toque emulado (`hasTouch`, `isMobile`), o teste confere que `(pointer: coarse)` vale e que Avaliando, Vamos participar e Não vamos têm pelo menos 44 x 44 px na caixa do próprio botão e ficam na mesma linha (mesmo topo, 1 px de folga) em 390 e 360 px, no Painel e na Lista, sem rolagem lateral (`frontend/e2e/linha.ts`). Rodado no container Linux do CI.

## Decisões da 08b

- **`alterado_por` só antes do `@`**: a API nunca devolve o e-mail inteiro; sem identidade, `local`. O log leva `sub`, nunca o e-mail.
- **Motivo só em "Não vamos" e só no Detalhe**: o toque no cartão não pede texto.
- **Cartão triado não muda de seção até recarregar**: só o "Não vamos" some na hora (fora da seção Não vamos).
- **Não vamos recentes só dos abertos**: a seção mostra os últimos 5 descartados que ainda estão abertos.
- **Abertos sem "Não vamos"**: o contador de abertos e a Lista escondem os descartados, salvo "Mostrar os que não vamos".
- **Novos só sem triagem**: quem já foi triado deixou de ser novidade.
- **Mesmas janelas de dias**: Reta final = `encerra_em_dias=7&triagem=participar&triagem=avaliando`; seção, contador e Lista usam `limite_encerra_em` (dias de calendário de Brasília) e dão o mesmo número.
- **Sem `DROP ROLE` no downgrade**: o papel pode ser dono de objetos fora da migração; o downgrade tira só a tabela e os grants.
- **Alvo de toque: 44 px no botão desenhado** (revê a decisão anterior, de 36 px visíveis com `size="lg"`): o Astryx 0.7.17 para em 36 px (`--size-element-lg`) e a faixa invisível que ele desenha sob `(pointer: coarse)` depende do vão até o vizinho, o que o e2e não provava. Os botões de triagem e de prioridade continuam `size="lg"` e ganham `xstyle` com `minHeight: spacingVars['--spacing-11']` (2,75rem = 44 px), token da escala de espaçamento; é o caminho que `astryx docs tokens` mostra para altura de botão (`stylex.create` com o token), sem HTML cru, `style`, `className` nem dependência nova. `minHeight` e não `height`: o botão ainda cresce com a fonte grande. Trocar `--size-element-lg` no tema mudaria todo controle `lg` do app, por isso não. Com 44 px a faixa invisível não tem o que crescer. Medido a 390 px (build com `VITE_FONTE=exemplo`): Avaliando e Vamos participar 169 x 44, Não vamos 107 x 44, Prazo/Valor/Local cerca de 75 x 44.
- **Linha de triagem com cara de controle**: antes os três botões eram `ghost` sem contorno e liam como texto solto embaixo do cartão. Agora Avaliando e Vamos participar têm contorno na cor `--color-text-secondary` (o `--color-border-emphasized` dava cerca de 1,5:1 contra o fundo, abaixo dos 3:1 de borda de componente), dividem a largura por igual (`flexBasis: 0`, sem encolher abaixo do rótulo, então um cartão de 280 px não corta "Vamos participar") e o marcado fica com `--color-accent-muted` e borda `--color-accent`, além do negrito do Astryx; em cores forçadas continua Highlight. "Não vamos" fica fora do grupo, com texto e borda de erro; marcado, fica cheio (`--color-error` com `--color-on-error`), não só com um tom claro. Ele está na mesma linha do grupo desde "Uma linha no celular", abaixo; quem triou fica na linha de baixo. O `xstyle` troca as propriedades de cor inteiras, então a opção marcada e o "Não vamos" perdem o leve tom de hover do Astryx; o estado marcado não depende dele. `aria-pressed`, o grupo "Triagem", o aviso de 10 s com Desfazer e a posição fora do link não mudaram.
- **Papel próprio com Terraform em dois passos**: a Lambda nunca aponta para parâmetro sem valor nem para papel inexistente.

## Deploy da 08b

Ordem e conferências no Runbook do plano (`docs/superpowers/plans/2026-11-28-etapa-08b-triagem.md`): 0016 no Neon antes do merge, login `radar_api_lambda`, SSM `database_url_api`, merge e `terraform apply` em dois passos (`api_papel_proprio`).

## O que foi feito (08c)

Desenho: `docs/superpowers/specs/2026-11-28-painel-design.md`; plano: `docs/superpowers/plans/2026-11-28-etapa-08c-prioridade.md`.

- **Tabela `preferencia_usuario`** (`migrations/versions/0017_preferencia.py`): uma linha por `sub` do JWT, com a ordem dos quatro critérios. A 0017 só cria a tabela e dá `SELECT, INSERT, UPDATE` a `radar_api` (os grants da 0016 e o login `radar_api_lambda` não mudam).
- **`GET` e `PUT /api/preferencias`** (`src/radar/api/app.py`): devolvem a ordem e `disponiveis` (os critérios que o perfil sustenta). A gravação é curta, com `commit` na mesma requisição.
- **`ordem=` validada**: a Lista e o Painel aceitam `ordem=` repetido; critério fora da lista fechada ou repetido dá 422. O `ORDER BY` sai de um dicionário fixo de expressões (`_FAIXAS` em `src/radar/editais/filtro.py`), aplicado antes do `LIMIT`; UF e valor do perfil entram como parâmetros ligados.
- **Faixas em vez de valor exato**, menos no Prazo: Aderência (apto, verificar, sem análise, inapto), Valor (cabe, acima, sem valor) e Local (UF da sede, outras). Desempate: prazo exato, `fonte`, `id_na_fonte`.
- **Prazo é a data exata** (revisto em 02/12/2026, com aprovação do Augusto): com faixas (até 7, até 20, depois), "encerra amanhã" aparecia em 7º em Decidir, atrás de editais de 5 a 7 dias que ganhavam em valor ou local. Agora Prazo ordena pelo encerramento exato (nulo por último); os critérios depois dele só desempatam prazos idênticos.
- **`PrioridadeCriterios` e `usePrioridade`** (`frontend/src/componentes/PrioridadeCriterios.tsx`): a linha "Prioridade:" no Painel e na Lista; tocar num critério o põe em primeiro. O hook é otimista: aplica na hora, a resposta velha não sobrescreve um toque mais novo e a falha devolve a ordem anterior com aviso.
- **Casos compartilhados**: o `fonteExemplo` e o back leem o mesmo arquivo de casos, então o exemplo ordena como a API.
- **`api_papel_proprio`** é `true` por padrão, já que a 08b está em produção.
- **E2E** (`frontend/e2e/prioridade.spec.ts`): o Painel mostra Prazo, Valor e Local (sem Aderência no perfil de exemplo); Local em primeiro reordena botões e cartões de Decidir; tocar no primeiro não muda nada; a ordem vale na Lista depois de navegar; no celular, com toque emulado, os botões têm pelo menos 44 x 44 px e ficam numa linha só em 390 e 360 px, no Painel e na Lista. A linha cabe em 390 px: no celular, o e2e confere `document.documentElement.scrollWidth <= window.innerWidth` no Painel e na Lista, com os botões de prioridade visíveis e de novo depois de reordenar. Rodado no container Linux do CI, sem regerar screenshot.

## Decisões da 08c

- **A preferência guarda os quatro critérios**, mesmo os indisponíveis hoje; o front manda em `ordem` só os disponíveis.
- **`ordem` parcial é completada** pelo servidor com os critérios que faltam, na ordem padrão.
- **Sem `ordem` vale a ordem padrão disponível**, não a preferência: quem aplica a preferência é o front, que a lê em `/api/preferencias`.
- **`disponiveis` só em `/api/preferencias`**: a Lista e o Painel não o repetem.
- **A ordem fica fora da URL**: ela é do usuário e não de um link compartilhado.
- **A linha some** com menos de dois critérios disponíveis ou sem preferência carregada; falha ao carregar a preferência deixa a página na ordem padrão.
- **Sem "Desfazer"**: trocar a prioridade custa um toque, e o aviso só aparece na falha.
- **Perfil fictício do exemplo com UF e valor** (`PERFIL_EXEMPLO`), para Local e Valor aparecerem; Aderência fica de fora (sem análise).
- **Prazo vencido** cai na faixa de 7 dias quando a Lista usa `todos=true`.
- **Alvo de toque como na triagem**: `size="lg"` com `minHeight` de `--spacing-11` (44 px); o e2e mede 44 x 44 px.
- **Uma linha no celular** (pedido do Augusto, print do iPhone em modo escuro a cerca de 390 px):
  - **Prioridade**: os botões ficam numa linha só. Antes, "4 Local" e a dica desciam para uma segunda linha. São colunas de ponta a ponta (`flexGrow: 1`, `flexBasis: 0`, `minWidth: fit-content`) com padding lateral de 8 px (`--spacing-2`; o `lg` usa 12 px). "Prioridade:" e a dica viraram uma legenda acima: "Prioridade: toque num critério para pôr em primeiro". O número continua visível. Com quatro critérios a 360 px, "1 Aderência" fica com 100 px e os outros com cerca de 68 px, numa linha, sem rolagem. Medi isso clonando um quarto botão na página, porque o exemplo não tem Aderência. O e2e mede os três do exemplo.
  - **Triagem**: os três botões ficam numa linha. "Vamos participar" não cabia a 360 px, então o texto visível ficou "Participar", e o `label` (nome acessível) continua "Vamos participar" e contém o visível. O aviso e a linha de quem triou seguem com o nome inteiro.
    - As colunas são iguais: o grupo cresce o dobro do "Não vamos", e a base dele é `--spacing-10` (40 px). Esse valor é a parte fixa das duas opções: 2 x (16 de padding + 2 de borda) + 4 de vão, que o navegador soma à base de quem tem padding.
    - O vão até "Não vamos" é `gap={3}` (12 px), maior que os 4 px entre as opções do grupo.
    - Medido: 109 x 44 px cada uma a 390 px e 98 x 44 px a 360 px.
    - Num cartão da grade do desktop mais estreito que a soma dos rótulos (mínimo de 280 px), "Não vamos" desce de linha em vez de rolar.
- **Ajustes pendentes das revisões da 08c**:
  - **Trocar a prioridade não esvazia a tela**: o `useCarga` ganhou a entrada `suave` (a ordem). Quando só ela muda, os dados atuais ficam na tela e a página marca `aria-busy` até a resposta nova chegar, no Painel (as seções, fora o controle de prioridade) e na Lista (a grade). Antes, cada toque voltava ao esqueleto: a página pulava, perdia a rolagem e desmontava os cartões. Filtro novo na Lista continua mostrando o esqueleto.
  - **Dois toques rápidos terminam na ordem do último**: os PUTs da prioridade saem um de cada vez. Com um PUT no ar, o toque seguinte espera ele terminar e manda a ordem mais nova; um toque superado nem sai (`obsoleto`). Antes, dois PUTs juntos podiam chegar fora de ordem no servidor e deixar gravada a ordem mais velha. A tela continua otimista; se o último PUT falha, ela volta à última ordem que o servidor confirmou (429 vira `limite`). O PUT tem prazo de 15 s (`PRAZO_PRIORIDADE_MS`, AbortController no `fonteApi`): pendurado, ele vira erro, a tela volta e avisa, e a fila anda.
  - **Opção marcada da triagem visível no modo escuro**: Avaliando ou Participar marcados ficam cheios em `--color-accent`, com texto em `--color-on-accent`, como o botão primário da prioridade. O `--color-accent-muted` de antes era, no escuro, um cinza quase igual ao da opção desmarcada. "Não vamos" segue no tom de erro e, marcado, cheio em `--color-error`. Conferido a 390 px no claro e no escuro, com 109 x 44 px por botão e sem rolagem lateral.

## Deploy da 08c

Ordem e conferências no Runbook do plano (`docs/superpowers/plans/2026-11-28-etapa-08c-prioridade.md`): 0017 no Neon antes do merge, grants conferidos como `radar_api_lambda`, merge e conferências no site.

## Deploy da 08a (histórico)

Migração 0015 no Neon e deploy da 08a, com o Augusto, nesta ordem:
  1. Aplicar a 0015 no Neon (`alembic upgrade head`) ANTES do merge e com nenhuma tarefa da coletora rodando: o backfill trava `edital`. O código antigo funciona com a 0015 aplicada.
  2. Conferir que a API antiga segue respondendo (`/api/editais` 200).
  3. Fazer o merge, para o deploy trocar as imagens, e conferir `/api/painel`.
  4. Logo depois, rodar `radar recomparar` com `RADAR_CONFIG_PERFIL` apontando para o perfil do S3 (ECS run-task com override de comando, como o `analisar`), para `perfil_resumo` refletir o perfil real antes do próximo `analisar` das 09:00. Confirmar `perfil_exemplo: false` em `/api/painel`.

## Perguntas de entrevista

1. Por que 20 dias e não 7 para decidir, e de onde vem esse número?
2. Como garantir que um edital que já existia antes da migração não apareça como "novo", e que um upsert não renove `primeiro_visto_em`?
3. Por que o contador e a Lista filtrada dão sempre o mesmo número, e que erro de fuso quebraria isso?
4. Por que o veredito entra por junção lateral com índice, e não por subconsulta por linha ou por uma cópia na tabela `edital`?
5. Por que, com perfil de exemplo, o Painel esconde a aderência em vez de mostrá-la com um aviso?

## Perguntas de entrevista (08b)

1. Por que um papel próprio no banco para a API, em vez de usar o do dono?
2. Por que a identidade de quem triou vem das claims do JWT e não de um cabeçalho?
3. Como o estado otimista não se perde quando as respostas chegam fora de ordem?
4. Por que a tabela `triagem` não tem chave estrangeira para `edital`?
5. Por que a migração cria só o grupo NOLOGIN e a senha do login fica fora do repositório?

## Perguntas de entrevista (08c)

1. Por que faixas e não o prazo exato primeiro?
2. Por que o `ORDER BY` sai de um dicionário e não do texto da requisição?
3. Por que a ordem vai na requisição e o servidor decide, em vez de o front reordenar a página?
4. Por que a preferência é por `sub` e não por e-mail?
5. Como o arquivo de casos mantém o exemplo igual ao back?
