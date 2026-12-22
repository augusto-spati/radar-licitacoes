# Etapa 11: UI nova, fase 2 (API nova e telas)

A fase 1 (etapa 10) trocou a moldura e as telas principais usando só a API que existia. Faltava o que pedia dado novo: acompanhar um edital depois de decidir participar, anotar, adiar, apontar erro da análise e ver se a coleta está em dia sem abrir o CloudWatch. Esta etapa entrega isso na mesma branch e no mesmo PR da fase 1, para subir de uma vez. Plano em `docs/superpowers/plans/2026-12-20-ui-nova-fase2.md`.

## O que foi feito

### Banco (três migrations, só `CREATE TABLE`)

| Migration | Tabelas | Para quê |
|---|---|---|
| `0032_acompanhamento` | `acompanhamento`, `checklist_item` | etapa depois de "Vamos participar" e checklist do edital |
| `0033_acoes_do_edital` | `edital_adiado`, `edital_anotacao`, `analise_contestacao` | ver depois, anotações e "a análise está errada" |
| `0034_visao_salva` | `visao_salva` | visões salvas da lista, por usuário |

Nenhuma tem FK para `edital` (sobrevivem à reimportação, como a `triagem`). O grant a `radar_api` vai em cada migration e é o mínimo de cada rota: `edital_anotacao` sem UPDATE, `analise_contestacao` sem DELETE.

### API

- **`GET /api/saude-coletas`**: todas as fontes, com situação (`em_dia`, `atrasada`, `falhou`, `sem_leitura`), último dado, última execução e pendentes. O erro sai como categoria (`conexao`, `tempo_esgotado`, `resposta_invalida`, `outro`), nunca o texto.
- **Acompanhamento**: `GET /api/acompanhamento` (quadro em quatro etapas e os prazos dos próximos 7 dias), `PUT`/`DELETE /api/acompanhamento/{id}`, `GET`/`PUT`/`DELETE /api/checklist/{id}`. O detalhe e o resumo do edital ganharam `acompanhamento` e `etapa`.
- **Ações**: `PUT`/`DELETE /api/adiar/{id}`, `GET`/`POST`/`DELETE /api/anotacoes/{id}`, `POST /api/contestacoes/{id}` (a análise devolve `contestacoes`), `GET /api/agenda/{id}.ics`. A lista ganhou `adiados=true` e o resumo, `adiado_ate`.
- **Visões**: `GET /api/visoes`, `PUT`/`DELETE /api/visoes/{nome}`.

### Telas

- **Saúde das coletas** (`/saude`, seção "Sistema" do menu): tabela por fonte e a saúde da IA, que a API já tinha e o front não usava. O selo "atualizado às…" do menu leva até ela, e a faixa de aviso do Hoje também.
- **Acompanhamento** (`/acompanhamento`): faixa dos próximos 7 dias e quatro colunas (Avaliando, Vamos participar, Proposta enviada, Resultado), com visão em lista. Mover de etapa é por menu no cartão.
- **Edital**: bloco "Etapa" depois da triagem, "Ver depois", anotações, "Pôr na agenda", aba "Checklist" e "Está errado" em cada exigência da análise.
- **Hoje**: "Ver depois" na prévia e na tecla `D`; selo "adiado até" na fila.
- **Editais**: aba "Adiados", visões salvas como abas e "Salvar visão".
- **Paleta de comandos** (`Ctrl K`): páginas do menu e editais abertos por objeto ou órgão.

## Regras que a etapa fixou

- **A triagem não ganhou estado.** "Proposta enviada" e "Resultado" moram em `acompanhamento`. Gravar etapa exige triagem `participar`; com etapa gravada, mudar ou limpar a triagem dá 409 e a tela trava os botões. Assim nenhum toque na triagem apaga um resultado.
- **No quadro a linha de etapa manda.** O edital fica na coluna da etapa, mesmo fora dos abertos e fora das UFs do filtro. "Vamos participar" encerrado fica 7 dias (é quando falta registrar a proposta); resultado sai depois de 90 dias e continua no edital.
- **Ver depois não esconde prazo.** O adiado sai de Decidir, de Mais adiante, dos contadores `decidir` e `novos` e do filtro `triagem=sem`, salvo se encerra em até 7 dias. Volta sozinho no dia marcado: a regra é da consulta, sem job. Triar apaga o adiamento; não se adia edital triado.
- **A contestação não muda o veredito.** Fica ancorada em campo e trecho, para sobreviver à reanálise, e alimenta a conferência.
- **Visão salva é do usuário e guarda só filtros.** Ordenação e página ficam de fora; maiúsculas não distinguem nomes, acento distingue; no máximo 10.
- **Tetos**: 100 itens de checklist, 50 anotações por autor (300 por edital), 100 contestações por edital.

## Trocas

- **Tabela nova em vez de estado novo na triagem.** O resumo diário, a agenda e o "talvez" tratam os três estados como lista fechada. O custo é a regra de 409 entre as duas tabelas.
- **Saúde sem migration.** Lê `coleta_janela`, `coleta_retrato` e `pagina_bruta`. O que continua só no CloudWatch: tarefa que nem começou, fila de falhas e métricas.
- **Mover de etapa por menu, não por arrastar.** Funciona no teclado e no celular e não pede biblioteca.
- **Paleta só pelo atalho.** A moldura é fixa e não ganhou botão; quem não conhece o `Ctrl K` não a descobre.
- **Folga de tempo nos testes do front.** As esperas do Testing Library foram de 1 s para 5 s e o limite por teste, de 5 s para 20 s: a suíte falhava por tempo com a máquina ocupada. Um teste quebrado demora mais para acusar.

## O que ficou de fora

- **Perfil da empresa.** Dependia de decidir onde o perfil passa a morar; entrou depois (veja a seção "Perfil da empresa").
- **Preferência "receber o resumo".** O e-mail da manhã (etapa 9) continua ligado por variável do Terraform.
- **Teste em telefone de verdade.** O projeto "celular" do e2e é um navegador de desktop a 390 px, sem toque: o menu do cartão e o campo de data não são exercitados como num telefone.
- **NUL no id do edital na URL** ainda dá 500 nas rotas antigas (`separar_id_publico`).
- **Índice em `pagina_bruta.processada_em`.** A Saúde conta as páginas pendentes; sem índice pode ficar lenta em produção. Medir com `EXPLAIN ANALYZE` antes de decidir.

## Perfil da empresa (acrescentado em 21/12/2026)

Era o item que ficou de fora: dependia de decidir onde o perfil mora. A decisão foi o banco (Task 7 do plano).

- **A tela** (`/perfil`, seção "Sistema", antes da Saúde). No topo, o que os editais abertos pedem e a FR ainda não informou (`GET /api/perfil/pendencias`): cada linha com o campo, quantos editais e o atalho para a seção do formulário onde o dado é preenchido, mais a barra de quanto do perfil já está informado. Abaixo, o formulário em seis seções: dados gerais, índices contábeis, atestados técnicos, qualificações e documentos, garantia e condições, encaixe (valor máximo de obra e bases). O rodapé, preso à janela, diz quem alterou por último, abre o histórico e tem o "Salvar".
- **Salvar grava o perfil inteiro** (`PUT /api/perfil`). O que a tela não edita (pesos, linhas, ajustes, faixas de valor e tipos de cliente da aderência, coordenadas de uma base) sai exatamente como veio, e só o campo cujo texto mudou é convertido. Dinheiro e decimais aparecem com vírgula e vão em texto, sem passar por número de ponto flutuante.
- **Os vereditos não mudam na hora.** A Lambda não recompara: gravar marca o recálculo como pendente e a tela avisa que ele acontece na próxima análise, às 09:00.
- **Recusas.** O 422 vem como `"<campo>: <motivo>"` e aparece junto do campo (ou num aviso, quando a tela não tem o campo). Quem não está em `RADAR_EDITORES_PERFIL` (ou recebe 403) vê o formulário só para leitura.
- **Banco × arquivo.** Com linha em `perfil_empresa`, vale o banco e o `perfil.toml` do S3 deixa de ser lido. Com a tabela vazia, vale o arquivo de `RADAR_CONFIG_PERFIL`, como antes. O perfil de exemplo do repositório nunca é importado.
- **Subida.** A migration `0035` vai ao Neon antes do merge, com aval (a API nova lê `perfil_empresa`). Depois do merge, a primeira rodada das 09:00 importa o perfil do S3 para o banco e recompara tudo. Até essa rodada a tela mostra o perfil em branco: quem salvar antes dela cria a linha e o arquivo não é mais importado, por isso a tela pede para esperar. A variável dos editores é opcional e exige `terraform apply`, também com aval.
- **Sair com alteração por salvar pede confirmação.** O `HashRouter` não bloqueia navegação, então a guarda fica no `App`: a página avisa que tem rascunho (`RascunhoContext`, em `src/dados/rascunho.ts`) e, quando o endereço muda (menu, paleta, link ou botão voltar), o `App` mantém a página desenhada no endereço anterior e pergunta "Sair sem salvar?". Ficar devolve o endereço; sair solta a navegação. Fechar ou recarregar a aba continua com o aviso do navegador. Enquanto o diálogo está aberto, o menu já marca a página de destino.
- **Gravação.** Durante o `PUT` o formulário fica travado e um segundo clique não grava de novo. A tela manda o `alterado_em` do perfil que carregou: se outra pessoa gravou no meio, a API responde 409 e a tela oferece "Recarregar o perfil", sem descartar o rascunho sozinha.
- **Limites.** As listas de qualificações e de documentos não saem como enum no OpenAPI; o front as repete em `src/dados/perfil.ts` e um teste as compara com `exigencias.py`.

## Revisão

Duas revisões independentes (backend e front) antes da subida. Nenhuma achou bloqueio; os 18 achados foram corrigidos (`af18314`, `33923f0`). Os principais: etapa errada na tela quando dois toques se cruzavam com falha (o controle de ordem virou `useToques`, usado também pela triagem), contestação que sumia ao trocar de aba, "Adiado até" que reaparecia depois de triar e destriar, visão salva que sequestrava uma aba fixa, entradas malformadas respondendo 500 e o teto de anotações que podia travar quem chegava.

## Runbook da subida

A ordem não pode ser invertida: o código novo faz JOIN em `edital_adiado` e em `acompanhamento` em toda consulta de edital. Com o merge antes das migrations, caem o Hoje, a lista, o edital, a triagem e o resumo diário.

1. **Antes do merge**, com a URL do dono do banco: `alembic upgrade head` (aplica `0032`, `0033` e `0034`; só criam tabelas, não travam nenhuma existente). O código antigo segue funcionando.
2. **Conferir**: `alembic current` mostra `0034`; como `radar_api_lambda`, um `SELECT 1 ... LIMIT 1` em cada uma das seis tabelas; o site abre o painel e a lista normalmente.
3. **Merge** do PR. O deploy troca as imagens, as Lambdas e o front. Não há `terraform apply` nesta etapa: nenhuma rota nova no API Gateway (tudo passa por `ANY /api/{proxy+}`), nenhuma mudança de IAM, nenhum alarme.
4. **Depois do deploy**: abrir Hoje, Editais, um edital, Acompanhamento e Saúde; triar e destriar um edital; adiar e desfazer; salvar e apagar uma visão; conferir o resumo diário da manhã seguinte, se estiver ligado.
5. **Voltar atrás**: basta voltar o código. Não rodar `alembic downgrade` com o código novo no ar; o downgrade apaga etapas, checklists, anotações, contestações e visões.

## Testes

- **Backend** (`uv run pytest`): 4.675 testes. Cada tabela tem teste de esquema e de grants; cada rota nova está em `CHAMADAS` de `test_api_papel.py`, que roda tudo como `radar_api`.
- **Front** (`npm test`): 865 testes. Componentes e hooks novos, as regras de ordem dos toques (`useToques`), a fonte de exemplo com as mesmas regras da API.
- **E2E**: mover para "Proposta enviada" e ver no quadro, checklist, adiar e ver na aba "Adiados" (e desfazer), anotar e apagar reabrindo a tela, salvar visão e reabrir por ela, paleta por `Ctrl K`, Saúde pelo menu, e a prévia do Hoje em janela baixa. No container do CI, três rodadas seguidas sem falha nem intermitência (147 passam, 27 pulados por tamanho de tela).
