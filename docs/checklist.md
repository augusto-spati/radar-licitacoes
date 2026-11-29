# Checklist da trilha

Cada item marcado aponta para o arquivo e o commit onde está implementado e para o vídeo em que será mostrado. Itens sem marca são futuros. Ao fechar o tema 2, decidir se este checklist vira repositório próprio.

## Sistemas de dados

- [x] Carga idempotente: planejar janelas, gravar página e registrar edital podem ser repetidos sem duplicar. `src/radar/coleta/janelas.py`, `src/radar/editais/registro.py` (commits `ef44208`, `1246d23`). Vídeo: a gravar (`docs/videos/01-carga-incremental.md`).
- [x] Versão mais nova vence: `ON CONFLICT DO UPDATE ... WHERE data_atualizacao < excluded.data_atualizacao`. `src/radar/editais/registro.py` (commit `1246d23`). Vídeo: a gravar.
- [x] Janelas com checkpoint e retomada: página gravada com commit, janela `em_andamento` órfã volta a `pendente`, um coletor por vez com advisory lock. `src/radar/coleta/janelas.py` (commits `ef44208`, `b44e49f`). Vídeo: a gravar.
- [x] Falha que não vira vazio: 200 malformado, total inconsistente e contagem incompleta derrubam a janela para `falha`. `src/radar/coleta/pncp.py`, `src/radar/coleta/janelas.py` (commits `469d4fb`, `b44e49f`). Vídeo: a gravar.
- [x] Retry com espera exponencial, jitter e espera maior no 429. `src/radar/coleta/pncp.py` (commits `4065ace`, `469d4fb`). Vídeo: a gravar.
- [x] Lookback na atualização diária: `radar atualizar --lookback 10`, com janelas de atualização reabertas quando concluídas antes do fim do dia. `src/radar/cli.py`, `src/radar/coleta/janelas.py` (commits `5dca21a`, `b44e49f`). Vídeo: a gravar.
- [x] Dado bruto separado do tratado: `pagina_bruta` (JSONB) e `edital` derivado. `migrations/versions/0001_esquema_inicial.py`, `src/radar/editais/registro.py` (commits `d895343`, `1246d23`). Vídeo: a gravar.
- [x] Busca de texto em português: coluna gerada, `unaccent` com função `IMMUTABLE` e índice GIN. `migrations/versions/0002_busca_texto.py`, `src/radar/editais/filtro.py` (commit `09ab90b`). Vídeo: a gravar.
- [x] Índice medido por `EXPLAIN (ANALYZE, BUFFERS)`, com e sem o GIN: 14 ms contra 81 ms e ~9 vezes menos blocos lidos, em 58.825 editais. `docs/etapas/01-carga-incremental.md`.
- [x] Filtro validado olhando os resultados: termo solto trocado por frases específicas (36 para 24 abertos). `config/filtro.toml` (commit `a2d5723`). Vídeo: a gravar.
- [x] Auditoria de cobertura, separada da coleta, com código de saída. `src/radar/coleta/janelas.py` (função `auditar`), `src/radar/cli.py` (commits `ef44208`, `5dca21a`, `24bc7a6`). Vídeo: a gravar.
- [x] Logs JSON estruturados na coleta. `src/radar/comum/logs.py` (commit `b80006d`). Vídeo: a gravar.
- [x] Contrato de API versionado e conferido por teste. `src/radar/api/`, `frontend/openapi.json`, `tests/unit/test_openapi_atualizado.py` (commits `7d380eb`, `72581ec`, `12a954b`). Vídeo: a gravar.
- [x] ~~Agendamento diário da atualização no Agendador de Tarefas (`scripts/agendar-atualizacao.ps1`).~~ Superado: a coleta diária roda na AWS (EventBridge Scheduler + Fargate/Lambda, `infra/prod/coletor.tf` e `janelas.tf`).

## Eventos e AWS

Filas ficam como futuro, no tema 2: outbox + SQS (etapa 4a; o pgmq não existe no Neon) e depois a coleta do PNCP por janela em Lambda (4b). A etapa "2b-brutos" (páginas brutas no S3) foi descartada: a retenção de brutos da etapa 3 (`limpar_brutos`) mantém o banco em cerca de 120 MB. O S3 volta no tema 4, para os PDFs dos editais.

- [x] Coleta, fila e processamento: outbox + SQS com consumidor idempotente (etapa 4a). `docs/etapas/04a-filas.md`. Vídeo: a gravar (`docs/videos/04a-filas.md`).
- [x] Padrão outbox e SQS (tema 2), com DLQ, alarme e `radar reprocessar-falhas`. `docs/etapas/04a-filas.md`. Vídeo: a gravar.
- [x] Coleta do PNCP por janela em Lambda, com fatias, lease com fencing e cortesia. `docs/etapas/04b-coleta-por-janela.md`. Vídeo: a gravar (`docs/videos/04b-coleta-por-janela.md`).
- [ ] Tempo total e custo da primeira rodada da 4b. A medir em 2026-12-03.
- [x] Infraestrutura como código (Terraform): S3, CloudFront, Lambda, API Gateway, ECS Fargate, EventBridge Scheduler, Cognito, SES, SSM, alarmes e orçamento. `infra/bootstrap/`, `infra/prod/*.tf`, `infra/README.md`. Vídeo: a gravar (`docs/videos/02b-aws.md`).
- [x] IAM com papel por função e deploy sem chave fixa (OIDC do GitHub Actions, trust com `sub` imutável e `job_workflow_ref`). `infra/prod/github_oidc.tf`, `.github/workflows/deploy.yml` (commits `80ec1d9`, `c34b14f`). Vídeo: a gravar.
- [x] Custos sob controle: sem NAT Gateway, load balancer, RDS, EC2 e EIP (teste `tests/unit/test_infra_estatico.py`) e orçamento de US$ 5 com alertas. `infra/prod/orcamento.tf`. Vídeo: a gravar.
- [ ] Custo real da primeira semana. A medir em 2026-12-03 (`docs/etapas/02b-aws.md`).
- [x] Coleta agendada na nuvem (Fargate pelo EventBridge Scheduler) e alarme "coleta não rodou". `infra/prod/coletor.tf`. Vídeo: a gravar.
- [x] Login por código (Cognito e SES em sandbox) com JWT no API Gateway. `infra/prod/auth.tf`, `infra/prod/api.tf`. Vídeo: a gravar.
- [x] Coletores Sanepar e Compesa no modelo multi-fonte. `docs/etapas/03-coletores.md`. Vídeo: a gravar (`docs/videos/03-coletores.md`).
- [x] Coletor da DAE S/A Jundiaí (Compra Eletrônica, postback de leitura do ASP.NET aprovado pelo Augusto). `src/radar/coleta/dae_jundiai.py`, migração `0012`, `docs/etapas/03-coletores.md`.
- [x] DAE Jundiaí: data da sessão dos modos de disputa (só no PDF do edital, baixado por postback) para o edital aberto aparecer no filtro de abertos. POST de download e o "Fazer download sem cadastro" da identificação do requerente aprovados pelo Augusto em 28/11/2026 (só esse botão, nunca CPF/CNPJ, até 5 PDFs por rodada). Validado no site real (MDF 017/26: PDF de 985 KB, sessão 11/12/2026 09:30) e ligado (`BAIXAR_EDITAIS_PDF = True`). `src/radar/coleta/dae_jundiai.py`, nota da fonte, seção 7.
- [x] DAE Jundiaí: adiamento ou suspensão publicado só em aviso (sem edital novo) manda sobre a data da capa: a nova data do título do aviso (uma só, com a hora presa a ela), ou prazo nulo com "data a confirmar" (o edital continua na lista de abertos e em "Mais adiante"; sinal na situação original, `radar.comum.prazos`; campo `prazo_a_confirmar` na API) e o log `dae_jundiai_adiamento_sem_data`. Retomada/revogação da suspensão posterior desfaz; prazos de impugnação, esclarecimento e recurso não contam. O PDF do aviso não é baixado (fora da exceção aprovada). `adiamento_no_detalhe` em `src/radar/coleta/dae_jundiai.py`, nota da fonte, seção 7.
- [ ] DAE Jundiaí: conferir a primeira rodada do Fargate com o download ligado (log `dae_jundiai_editais_pdf` com `baixados` e sem `identificacao: true`) depois do deploy.
- [x] Coletor da Caesb no Portal de Compras Públicas, só GET e sem o filtro `orgao=` (lista do DF recebendo propostas, filtrada pelo comprador; decisão do Augusto sobre o `robots.txt`). Detalhe pelo JSON do RSC, guardado sem nomes de servidores; ZIP do edital na análise. `src/radar/coleta/caesb.py`, `src/radar/analise/arquivos_caesb.py`, migração `0019`, `docs/etapas/03-coletores.md`.
- [x] Caesb: download do ZIP do edital na análise, exceção ao `robots.txt` do host dos arquivos (`Disallow: /`): o `robots.txt` do host dos arquivos proíbe tudo; o Augusto autorizou em 29/11/2026 pelo volume baixo (uns 15 a 25 editais relevantes por ano), com limite de 5 por rodada e 3 s entre downloads. Nunca de novo o que já foi baixado. `src/radar/analise/arquivos_caesb.py`, nota da fonte, seção 1.
- [x] DF em `config/filtro.toml` (aprovado pelo Augusto em 29/11/2026): Caesb e PNCP do DF na lista, no painel e na análise.
- [ ] Caesb: rollout na ordem `0019` no Neon → merge/deploy → `terraform apply -var tag_coletor=<sha>`, e conferir a primeira rodada do Fargate (log `caesb_lista_lida`, retrato `caesb` concluído) e a primeira análise (log sem `caesb_edital_falhou`).
- [x] Etapa 2b-brutos (páginas brutas no S3): descartada, ver acima. Volta no tema 4.

## Observabilidade

- [x] Métricas da coleta: falhas, latência por página, atraso da atualização (frescor), com SLOs, dashboard e alarmes. `infra/prod/observabilidade.tf`, `docs/etapas/05-observabilidade.md`. Vídeo: a gravar (`docs/videos/05-observabilidade.md`).
- [x] OpenTelemetry: traços e logs correlacionados (X-Ray com Transaction Search, links pela fila). `docs/etapas/05-observabilidade.md`. Vídeo: a gravar.
- [x] Alerta quando a auditoria de cobertura falha: auditoria diária às 11:00, evento `auditoria_falhou` e alarme `radar-auditoria-falhou` (10º alarme). `infra/prod/coletor.tf`, `src/radar/cli.py`.

## IA aplicada

- [x] Extração de texto do PDF do edital com pypdf (sem torch; OCR fora do escopo), PDF e texto no armazém (S3). `src/radar/analise/`, `docs/etapas/06-ia-editais.md`. Vídeo: a gravar (`docs/videos/06-ia-editais.md`).
- [x] Extração das exigências com saída estruturada (Converse do Bedrock e Pydantic, sem instructor), ancoragem do trecho e junção entre trechos. `src/radar/analise/`, `docs/etapas/06-ia-editais.md`. Vídeo: a gravar.
- [x] Comparação com o perfil da empresa por regras determinísticas (sem pgvector; o LLM só extrai). `src/radar/analise/comparacao.py`, `config/perfil.toml`. Vídeo: a gravar.
- [x] Provedor de modelo trocável, cache por hash e teto de custo. `src/radar/analise/`, `config/ia.toml`. Vídeo: a gravar.
- [x] Harness de evals com precisão e recall por campo e replay sem rede no CI. `evals/`, `src/radar/analise/evals.py`. Vídeo: a gravar.
- [ ] Gabaritos conferidos pelo Augusto (12 rascunhos com `conferido: false` em `evals/gabarito/`), seguidos da rodada real comparando modelos.
- [x] Tela das exigências (etapa 6b).

## Histórico de resultados (etapa 7)

- [x] Carga histórica de 12 meses do PNCP por UF, retomável por checkpoint, gravando só o que casa com o filtro (Neon de 0,5 GB). `src/radar/coleta/historico.py`, `radar historico carregar`. `docs/etapas/07-historico.md`. Vídeo: a gravar (`docs/videos/07-historico.md`).
- [x] Resultados por item do PNCP (vencedor, valores homologados), desconto calculado e resposta instável que não apaga dado bom. `src/radar/coleta/resultados_pncp.py`, `src/radar/editais/resultados.py`, agenda às 05:00. Vídeo: a gravar.
- [x] Histórico do órgão, vencedores e régua de desconto por linha, UF e faixa de valor na ficha do edital. `src/radar/editais/historico.py`, `GET /api/historicos/{id}`, `frontend/src/componentes/HistoricoOrgao.tsx`, `ReguaDesconto.tsx`. Vídeo: a gravar.
- [ ] Carga histórica rodada em produção e números reais na doc da etapa.
- [x] Preço unitário pelo TCE-PE (7b.1): estimado e contratado por item, serviços-padrão, referências na ficha do edital. `src/radar/precos/`, `src/radar/coleta/tcepe.py`, `docs/etapas/07b-precos.md`.
- [x] Preço unitário estimado das planilhas dos editais do PNCP (7b.2): planilha achada pelo nome (dentro de ZIP) ou pelas páginas com R$, leitura determinística com guarda aritmética, IA só no texto picotado com tetos próprios, contexto da obra na classificação, republicação. `src/radar/precos/planilha_leitura.py`, `src/radar/precos/planilhas.py`, `src/radar/analise/planilhas.py`, `radar planilhas atualizar` (10:00), `docs/etapas/07b-precos.md`.
- [ ] 7b.2 em produção: primeira rodada real, recall por formato e gabaritos das 6 planilhas conferidos pelo Augusto.
- [ ] "Estimado com desconto" (planilha × homologado ÷ estimado da 7a) na consulta.
- [ ] Resultados da Compesa pelo TCE-PE.

## Painel (etapa 8)

- [x] `primeiro_visto_em` protegido do upsert e backfill com data-sentinela, para nada antigo aparecer como novo. `migrations/versions/0015_painel.py`, `src/radar/editais/registro.py`, `docs/etapas/08-painel.md`. Vídeo: a gravar (`docs/videos/08-painel.md`).
- [x] Veredito no resumo por `LEFT JOIN LATERAL` com índice. `src/radar/editais/filtro.py`. Vídeo: a gravar (`docs/videos/08-painel.md`).
- [x] `GET /api/painel` com contadores da mesma base da Lista. `src/radar/api/app.py`, `src/radar/editais/painel.py`. Vídeo: a gravar (`docs/videos/08-painel.md`).
- [x] Faixa de coleta por fonte, só quando algo falhou. `src/radar/coleta/frescor.py`, `frontend/src/componentes/AvisoColeta.tsx`. Vídeo: a gravar (`docs/videos/08-painel.md`).
- [x] `/` = Painel e `/editais` = Lista, com redirecionamento de link antigo. `frontend/src/rotas.tsx`. Vídeo: a gravar (`docs/videos/08-painel.md`).
- [x] 08b: triagem compartilhada. `migrations/versions/0016_triagem.py`, `src/radar/editais/triagem.py`, `src/radar/api/app.py`, `frontend/src/componentes/TriagemEdital.tsx`. Vídeo: a gravar (`docs/videos/08-painel.md`).
- [x] Papel `radar_api` com grants mínimos. `migrations/versions/0016_triagem.py`, `tests/integration/test_api_papel.py`. Vídeo: a gravar (`docs/videos/08-painel.md`).
- [x] Identidade do token na escrita. `src/radar/api/identidade.py`. Vídeo: a gravar (`docs/videos/08-painel.md`).
- [x] Decisão 0008: API com escrita. `docs/decisoes/0008-api-com-escrita.md`. Vídeo: a gravar (`docs/videos/08-painel.md`).
- [x] 08c: prioridade configurável. `migrations/versions/0017_preferencia.py`, `src/radar/editais/prioridade.py`, `src/radar/api/app.py`, `frontend/src/componentes/PrioridadeCriterios.tsx`. Vídeo: a gravar (`docs/videos/08-painel.md`).
- [x] Deploy da 08b: 0016 no Neon, login `radar_api_lambda`, SSM `database_url_api`, apply em dois passos (Runbook do plano 08b). Em produção, com `api_papel_proprio = true`.
- [ ] Deploy da 08c: 0017 no Neon antes do merge, grants conferidos como `radar_api_lambda` (Runbook do plano 08c).
- [x] Alvo de toque de 44 px na triagem e na prioridade, provado por e2e (caixa do botão com 44 x 44 px no celular, Painel e Lista; triagem e prioridade numa linha só em 390 e 360 px). `frontend/src/componentes/TriagemEdital.tsx`, `frontend/src/componentes/PrioridadeCriterios.tsx`, `frontend/e2e/triagem.spec.ts`; decisão em `docs/etapas/08-painel.md`, "Decisões da 08b".
- [ ] Migração 0015 no Neon e deploy da 08a. Ordem: aplicar a 0015 no Neon ANTES do merge, sem tarefa da coletora rodando (o backfill trava `edital`); conferir `/api/editais` 200; merge e deploy; conferir `/api/painel`; em seguida `radar recomparar` contra o perfil do S3, para `perfil_resumo` refletir o perfil real antes do próximo `analisar` das 09:00 (`perfil_exemplo: false`).

## Front com IA

Exceção registrada em D7: o front é feito majoritariamente com IA e não conta como argumento de competência. O que se estuda aqui é como fazer a IA trabalhar dentro de limites que o CI faz valer.

- [x] Front em React, Vite e Astryx com camada de dados trocável (exemplo ou API). `frontend/src/dados/fonte.ts`, `frontend/src/paginas/` (commits `c2b71b4`, `44fb252`, `4caaa8e`). Vídeo: a gravar.
- [x] Rotas em lista fechada, num arquivo que também gera o menu. `frontend/src/rotas.tsx`, `frontend/src/rotas.test.ts` (commit `c2b71b4`). Vídeo: a gravar.
- [x] Fronteiras de importação e proibição de HTML cru, `style`/`className` e bibliotecas de UI paralelas. `frontend/eslint.config.js` (commits `c2b71b4`, `a66247a`). Vídeo: a gravar.
- [x] Regra que não se desliga por comentário e não escapa de `src/`. `frontend/eslint.config.js`, `frontend/scripts/verificar-contrato.mjs` (commit `3b13867`). Vídeo: a gravar.
- [x] Listas fechadas de componentes e de dependências, e teste das próprias regras do lint. `frontend/src/componentes.test.ts`, `frontend/src/dependencias.test.ts`, `frontend/src/eslint-contrato.test.ts` (commits `c2b71b4`, `a66247a`, `3b13867`). Vídeo: a gravar.
- [x] Detecção de código duplicado no CI (jscpd). `frontend/.jscpd.json` (commit `c2b71b4`). Vídeo: a gravar.
- [x] Tipos do front gerados do OpenAPI e conferidos no CI. `frontend/src/dados/api.d.ts`, `.github/workflows/ci.yml` (commits `44fb252`, `3ae340c`). Vídeo: a gravar.
- [x] Screenshot do shell em celular e desktop, gerado no CI Linux. `frontend/e2e/` (commits `b5ddb19`, `0198f00`). Vídeo: a gravar.
- [x] Guarda dos arquivos do contrato por trailer `Contrato-Front: aprovado` e `CODEOWNERS`. `frontend/scripts/contrato-guardado.mjs`, `.github/CODEOWNERS` (commit `3ae340c`). Vídeo: a gravar.
- [x] Guarda rodando o script da base via `pull_request_target` (job `guarda-base`). `.github/workflows/guarda-base.yml`. Vídeo: a gravar (`docs/videos/02a-prototipo.md`).
- [ ] Revisão pelo Front-End-Checklist (acessibilidade, segurança, performance).
- [ ] Storybook MCP, quando houver cerca de 5 componentes próprios.
