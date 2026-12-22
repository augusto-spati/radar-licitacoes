# UI nova, fase 2 (API nova + telas) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar as telas Acompanhamento, Saúde das coletas e Perfil da empresa e as ações no edital (ver depois, anotações, "a análise está errada", pôr na agenda, visões salvas), com a API e as tabelas que elas pedem, na mesma branch `ui-nova` e no mesmo PR #97 da fase 1 (uma subida só).

**Architecture:** Cada assunto ganha um módulo em `src/radar/editais/` (ou `coleta/`) com funções que recebem `Session` e não fazem commit, tabela ORM em `modelos.py`, migration linear com o grant a `radar_api`, rota em `api/app.py` com `IdentidadeDep`, e chega ao front por `openapi.json` → `api.d.ts` → `Fonte` (`fonteApi.ts` e `fonteExemplo.ts`). A triagem atual (`avaliando`, `participar`, `nao_vamos`) não muda: o que vem depois dela mora numa tabela nova.

**Tech Stack:** Python 3.13, FastAPI, SQLAlchemy, Alembic, Postgres 17 (testcontainers), Terraform; React 19, TypeScript, Astryx 0.7.30.

**Spec:** `docs/superpowers/specs/2026-12-20-ui-nova-design.md` (telas 4, 6 e 7 e a lista da fase 2) e o canvas que ela cita.

## Global Constraints

- Backend: lógica em `src/radar/<pacote>/<assunto>.py`, exportada pela raiz do pacote; `api` e `cli` só importam a raiz. Submódulo novo entra em `forbidden_modules` do terceiro contrato de `[tool.importlinter]` no `pyproject.toml`.
- Migrations: `migrations/versions/NNNN_nome.py`, cadeia linear a partir da `0031`. Cada uma traz o grant a `radar_api` dentro de `DO $$ IF EXISTS (pg_roles) ... $$` e o `REVOKE ALL` no downgrade (modelo: `0017_preferencia.py`). Atualize `tests/unit/test_cadeia_migracoes.py` e crie `tests/integration/test_<x>_esquema.py`.
- Tabela nova não tem FK para `edital` (sobrevive à reimportação), como `triagem`: chave `(fonte, id_na_fonte)`.
- Rota nova entra em `CHAMADAS` de `tests/integration/test_api_papel.py`.
- Escrita usa `IdentidadeDep`, commit na própria requisição, log só com o `sub`. A API nunca devolve e-mail inteiro (`nome_de_exibicao`) nem texto cru de erro de coleta.
- Nada de dado da empresa (anotação, motivo, perfil, e-mail) em log, no `exemplo.json` ou no repositório.
- Depois de mexer na API: `uv run python scripts/exportar_openapi.py` e, em `frontend/`, `npm run contrato`.
- Verificação do backend: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `uv run lint-imports`, `uv run pytest` (precisa do Docker). Do front: os seis comandos de `frontend/CLAUDE.md`.
- Front: contrato de `frontend/CLAUDE.md`. Rotas, páginas, itens de menu e componentes novos deste plano foram aprovados pelo Augusto em 20/12/2026 (canvas e "pode seguir com a fase 2"); os commits que tocam arquivo guardado levam `Contrato-Front: aprovado`.
- Texto da interface em pt-BR. Limite de taxa do stage: rajada 10, 5 req/s.
- Nenhum alarme nem métrica customizada novos (o teto de 10 está cheio).
- **Não executar em produção sem o aval do Augusto:** `alembic upgrade` no Neon, `terraform apply`, gravação no SSM ou no S3, ligar agenda. O plano deixa tudo pronto e listado na Task 9.

## Review Focus

- Edital que saiu dos abertos (encerrado) continua aparecendo em Acompanhamento nas etapas "Proposta enviada" e "Resultado".
- Edital adiado ("ver depois") volta sozinho para a fila quando faltam 7 dias ou menos para o encerramento, mesmo com a data de volta no futuro.
- Duas pessoas editando o mesmo checklist ou a mesma etapa: vale a última gravação, sem erro 500.
- Texto no limite e acima dele (anotação, motivo, nome de visão): acima dá 422 com mensagem em português, nunca 500.
- Fonte sem nenhuma rodada de coleta aparece em Saúde como "sem leitura", não some nem quebra a tela.

## Decisões deste plano

- **Etapas.** A triagem não ganha estado novo. Tabela `acompanhamento` guarda o que vem depois de "Vamos participar": `proposta_enviada` ou `resultado` (`vencemos` | `perdemos`, com `motivo` de lista fechada: `preco`, `inabilitacao`, `desclassificacao`, `prazo_perdido`, `cancelada`, `outro`, e `observacao` de até 200 caracteres). É por empresa, como a triagem.
- **Checklist.** Lista livre por edital (item de até 120 caracteres), com sugestões vindas das exigências da análise; por empresa.
- **Ver depois.** Por empresa, com data de volta. Não esconde quem encerra em até 7 dias.
- **Análise errada.** Registro ancorado em `campo` e `trecho` (não no id da análise), que não muda o veredito: alimenta a conferência.
- **Visões salvas.** Por usuário (`sub`), nome de até 40 caracteres e a consulta da URL validada no servidor; no máximo 10 por usuário.
- **Saúde.** Sem migration: lê `coleta_janela`, `coleta_retrato` e `pagina_bruta`, e devolve categoria do problema, nunca o texto do erro.
- **E-mail da manhã.** Já existe (etapa 9). Este plano não cria preferência por usuário: ligar é passo de produção (Task 9).
- **Paleta de comandos (Ctrl K).** Só front, sobre o que a lista já carregou.
- **Perfil da empresa.** Onde o perfil passa a morar (banco ou S3) é decisão do Augusto, porque muda quem lê dado privado. A Task 7 fica à espera dela; as outras não dependem.

---

### Task 1: Saúde das coletas (API)

**Files:** Create `src/radar/coleta/saude.py`, `tests/integration/test_saude_coletas.py`; modify `src/radar/coleta/__init__.py`, `src/radar/api/app.py`, `src/radar/api/modelos.py`, `tests/integration/test_api_papel.py`, `pyproject.toml`, `frontend/openapi.json`.

**Interfaces — Produces:** `GET /api/saude-coletas` → `SaudeColetasOut {fontes: SaudeFonteOut[]}`, com `SaudeFonteOut {fonte: Fonte, situacao: 'em_dia' | 'atrasada' | 'falhou' | 'sem_leitura', dados_de: datetime | null, ultima_execucao: datetime | null, ultimo_status: 'concluida' | 'falha' | 'em_andamento' | null, problema: 'conexao' | 'resposta_invalida' | 'tempo_esgotado' | 'outro' | null, registros: int | null, pendentes: int}`. `atrasada` usa o mesmo limite de 36 h de `falhas_de_coleta`. `pendentes` são as janelas ou páginas sem processar da fonte.

- [ ] **Step 1: Teste que falha** (`test_saude_coletas.py`): com uma janela do PNCP concluída há 2 h e um retrato da Sanepar em falha com erro `"ConnectTimeout em https://..."`, a resposta lista todas as fontes do enum `Fonte`; PNCP sai `em_dia`; Sanepar sai `falhou` com `problema == 'tempo_esgotado'` e a resposta inteira não contém `"https://"`; fonte sem rodada sai `sem_leitura` com `dados_de is None`; janela concluída há 40 h sai `atrasada`.
- [ ] **Step 2:** `uv run pytest tests/integration/test_saude_coletas.py -v`: FAIL.
- [ ] **Step 3:** Implemente `saude_das_coletas(sessao, agora) -> list[SaudeFonte]` em `coleta/saude.py`, reaproveitando `frescor_por_fonte`, `mais_novo`, `ultimo_retrato` e `janelas_paradas`; classifique o erro por palavra-chave (`Timeout` → `tempo_esgotado`; `Connect`, `SSL`, `DNS` → `conexao`; `JSON`, `HTML`, `parse`, `KeyError` → `resposta_invalida`; resto → `outro`). Rota com `IdentidadeDep`, linha em `CHAMADAS`.
- [ ] **Step 4:** Exporte o OpenAPI; verificação completa do backend.
- [ ] **Step 5:** Commit `api: saúde das coletas por fonte`.

### Task 2: Acompanhamento e checklist (banco e API)

**Files:** Create `migrations/versions/0032_acompanhamento.py`, `src/radar/editais/acompanhamento.py`, `tests/integration/test_acompanhamento.py`, `tests/integration/test_acompanhamento_esquema.py`; modify `src/radar/editais/modelos.py`, `src/radar/editais/__init__.py`, `src/radar/api/app.py`, `src/radar/api/modelos.py`, `tests/unit/test_cadeia_migracoes.py`, `tests/integration/test_api_papel.py`, `pyproject.toml`, `frontend/openapi.json`.

**Interfaces — Produces:**
- Tabelas `acompanhamento (fonte, id_na_fonte PK, etapa, resultado, motivo, observacao, alterado_por, alterado_em)` com CHECK `etapa = 'resultado'` ⇔ `resultado IS NOT NULL` e `motivo` só com `resultado = 'perdemos'`; `checklist_item (fonte, id_na_fonte, item PK, feito, alterado_por, alterado_em)`.
- `PUT /api/acompanhamento/{id_publico}` com `{etapa, resultado?, motivo?, observacao?}` → `AcompanhamentoOut`; `DELETE` volta a "Vamos participar".
- `GET /api/acompanhamento` → `QuadroOut {etapas: [{chave: 'avaliando' | 'participar' | 'proposta_enviada' | 'resultado', editais: CartaoAcompanhamentoOut[]}], semana: PrazoDaSemanaOut[]}`. `CartaoAcompanhamentoOut` = o resumo do edital + `acompanhamento`, `checklist_feitos`, `checklist_total`, `alterado` (edital mudou nos últimos 7 dias). `semana` = prazos dos próximos 7 dias dos acompanhados (encerramento e os de `eventos_do_edital`). As etapas `proposta_enviada` e `resultado` incluem editais já encerrados; `resultado` só os dos últimos 90 dias.
- `GET /api/checklist/{id_publico}` → `{itens: [{item, feito, por, em}], sugestoes: string[]}` (sugestões = `exigido` dos itens da análise que ainda não estão na lista, no máximo 20); `PUT /api/checklist/{id_publico}` com `{item, feito}`; `DELETE /api/checklist/{id_publico}?item=`.
- `EditalDetalheOut` ganha `acompanhamento: AcompanhamentoOut | null`.

- [ ] **Step 1: Testes que falham.** Esquema: as duas tabelas, os CHECKs e os grants de `radar_api`. Comportamento: PUT `proposta_enviada` num edital com triagem `participar` e o quadro o mostra nessa etapa; PUT `resultado` sem `resultado` dá 422; `perdemos` com `motivo='preco'` grava e `vencemos` com motivo dá 422; edital encerrado ontem com `proposta_enviada` continua no quadro; `resultado` de 100 dias atrás não aparece; duas gravações seguidas na mesma etapa: vale a última, 200 nas duas; checklist: PUT de item com 121 caracteres dá 422, PUT `feito=true` e GET devolve o item e tira-o das sugestões; DELETE de item inexistente dá 204.
- [ ] **Step 2:** `uv run pytest tests/integration/test_acompanhamento*.py -v`: FAIL.
- [ ] **Step 3:** Implemente migration, ORM, `acompanhamento.py` (`gravar_etapa`, `limpar_etapa`, `quadro`, `checklist`, `marcar_item`, `tirar_item`) e as rotas.
- [ ] **Step 4:** OpenAPI e verificação completa.
- [ ] **Step 5:** Commit `api: acompanhamento por etapa e checklist do edital`.

### Task 3: Ver depois, anotações, análise errada e agenda de um edital (banco e API)

**Files:** Create `migrations/versions/0033_acoes_do_edital.py`, `src/radar/editais/acoes.py`, `tests/integration/test_acoes_do_edital.py`, `tests/integration/test_acoes_do_edital_esquema.py`; modify os mesmos arquivos de registro da Task 2 e `src/radar/editais/filtro.py`, `src/radar/editais/painel.py`.

**Interfaces — Produces:**
- Tabelas `edital_adiado (fonte, id_na_fonte PK, ate date, por, em)`, `edital_anotacao (id, fonte, id_na_fonte, texto ≤ 1000, por, em)`, `analise_contestacao (id, fonte, id_na_fonte, campo, trecho ≤ 500, tipo 'errado' | 'faltou', texto ≤ 500, por, em)`.
- `PUT /api/adiar/{id_publico}` com `{ate}` (data futura, até 60 dias) e `DELETE`. `EditalResumoOut` ganha `adiado_ate: date | null`. Um edital adiado sai da seção `decidir` e `mais_adiante` do painel e do filtro `triagem=sem` até `ate`, **salvo** se encerra em até `DIAS_RETA_FINAL` dias; o contador `decidir` segue a mesma regra. Filtro novo da lista `adiados=true` traz só os adiados.
- `GET /api/anotacoes/{id_publico}` → `[{id, texto, por, em}]`; `POST` com `{texto}`; `DELETE /api/anotacoes/{id_publico}/{id}` (só quem escreveu apaga; outro usuário recebe 403).
- `POST /api/contestacoes/{id_publico}` com `{campo, trecho, tipo, texto?}` → 201; `AnaliseOut` ganha `contestacoes: [{campo, trecho, tipo, texto, por, em}]`.
- `GET /api/agenda/{id_publico}.ics` → `text/calendar` com `eventos_do_edital`; 404 se o edital não existe.

- [ ] **Step 1: Testes que falham.** Adiar até daqui a 10 dias tira o edital de `decidir` e do contador; o mesmo edital com encerramento em 5 dias continua em `decidir`; passada a data, volta; `ate` no passado ou a mais de 60 dias dá 422. Anotação de 1001 caracteres dá 422; outro `sub` apagando dá 403; a resposta mostra `por` sem o e-mail inteiro. Contestação aparece em `GET /api/analise/{id}` e a análise refeita (mesma chave) continua mostrando-a. Agenda de um edital sem prazo devolve calendário válido sem eventos.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implemente.
- [ ] **Step 4:** OpenAPI e verificação completa.
- [ ] **Step 5:** Commit `api: ver depois, anotações, contestação da análise e agenda do edital`.

### Task 4: Visões salvas (banco e API)

**Files:** Create `migrations/versions/0034_visao_salva.py`, `src/radar/editais/visoes.py`, testes de integração e de esquema; registros como na Task 2.

**Interfaces — Produces:** tabela `visao_salva (sub, nome PK, consulta ≤ 500, criada_em)`; `GET /api/visoes` → `[{nome, consulta}]` do usuário, por `criada_em`; `PUT /api/visoes/{nome}` com `{consulta}`; `DELETE /api/visoes/{nome}`. A `consulta` é uma query string só com as chaves `linha`, `uf`, `encerra_em_dias`, `novos`, `veredito`, `triagem`, `nao_vamos`, `adiados`, com valores dos enums; chave ou valor fora disso dá 422. A 11ª visão do usuário dá 409.

- [ ] **Step 1: Testes que falham**: salvar, listar só as do próprio `sub`, sobrescrever pelo nome, apagar, nome de 41 caracteres (422), `consulta=ordenar=valor` (422), 11ª visão (409).
- [ ] **Step 2–4:** FAIL, implementar, OpenAPI e verificação.
- [ ] **Step 5:** Commit `api: visões salvas da lista por usuário`.

### Task 5: Front — fonte de dados e tela Saúde das coletas

**Files:** Modify `frontend/src/dados/api.d.ts` (gerado), `tipos.ts`, `fonte.ts`, `fonteApi.ts`, `fonteExemplo.ts`, `fonte.test.ts`, `src/rotas.tsx`, `src/rotas.test.ts`, `src/componentes/Shell.tsx`, `Shell.test.tsx`, `frontend/CLAUDE.md`, `e2e/shell.spec.ts` e prints; create `src/paginas/Saude.tsx` (+ teste).

- Todos os métodos das Tasks 1 a 4 entram em `Fonte`, com implementação na API e na fonte de exemplo (estado em memória).
- Rotas novas: `/acompanhamento` ("Acompanhamento", no topo do menu, depois de "Editais"), `/saude` ("Saúde das coletas") e `/perfil` ("Perfil da empresa"), as duas últimas num grupo `sistema` no rodapé do menu. `/perfil` só entra quando a Task 7 for feita.
- `Saude.tsx`, a partir do template `dashboard-alert-rail`: `Banner` quando há fonte `falhou` ou `atrasada`, com a frase por `problema` ("O site não respondeu a tempo", "O site recusou a conexão", "O site respondeu de um jeito inesperado", "A leitura falhou"); `Table` com Fonte, Situação (`StatusDot` + texto), Último dado (`Timestamp` relativo), O que aconteceu e Pendentes; ao lado, a saúde da IA de `GET /api/saude-ia`, que o front ainda não usa. O selo do menu ("atualizado às…") vira link para `/saude`.
- Testes: fonte sem leitura aparece como "sem leitura"; fonte `falhou` mostra a frase e nunca um endereço; tudo em dia não mostra `Banner`.

- [ ] Passos TDD, verificação do front, prints no container, commit `front: fonte de dados da fase 2 e tela Saúde das coletas` com o trailer.

### Task 6: Front — Acompanhamento e ações no edital

**Files:** Create `src/paginas/Acompanhamento.tsx`, `src/componentes/QuadroEtapas.tsx`, `SemanaDePrazos.tsx`, `ChecklistEdital.tsx`, `AnotacoesEdital.tsx`, `EtapaDoEdital.tsx` (+ testes); modify `Detalhe.tsx`, `PreviaEdital.tsx`, `Aderencia.tsx`, `Painel.tsx`, `Lista.tsx`, `componentes.test.ts`, e2e.

- **Acompanhamento** (template `kanban-board`): faixa "Próximos 7 dias" e quatro colunas (Avaliando, Vamos participar, Proposta enviada, Resultado). Cartão: prazo, objeto, órgão, valor, progresso do checklist (`ProgressBar`) e selo "Edital alterado". `SegmentedControl` "Quadro | Lista" (a lista é a mesma informação em `Table` agrupada por etapa). Mover de etapa é por menu no cartão, não por arrastar.
- **Edital**: na coluna lateral, depois da triagem, `EtapaDoEdital` (aparece com triagem `participar`: "Proposta enviada", "Resultado" com vencemos/perdemos e motivo), "Ver depois" (`DateInput` com atalhos 3, 7 e 14 dias), "Pôr na agenda" (baixa o `.ics` com o token) e `AnotacoesEdital`. Aba nova "Checklist" com `ChecklistEdital` (itens, sugestões da análise com "Adicionar"). Na aba Análise, cada exigência ganha "A análise está errada" (abre `Dialog` com tipo e texto) e mostra as contestações já feitas.
- **Hoje**: a prévia ganha "Ver depois" (tecla `D`); a fila mostra o selo "adiado até dd/mm" para quem voltou pela regra dos 7 dias.
- **Editais**: aba "Adiados"; "Salvar visão" grava o recorte e os filtros atuais; as visões salvas aparecem como abas depois das fixas, com "Excluir" no menu da aba. Paleta de comandos no `Ctrl K` (`CommandPalette`): editais já carregados por objeto ou órgão e as páginas do menu.
- Testes de unidade por componente e e2e: mover para "Proposta enviada" e ver no quadro; marcar item do checklist; adiar e ver sumir da fila; anotar e apagar; salvar visão e reabrir por ela.

- [ ] Passos TDD, verificação, e2e no container, commit `front: Acompanhamento, checklist e ações no edital` com o trailer.

### Task 7: Perfil da empresa (decidido em 21/12/2026: o perfil passa a morar no banco)

O Augusto decidiu pelo banco. A API passa a ler e gravar o perfil, o que desfaz de propósito a regra "a API não lê o perfil" da migration `0026`. O arquivo `perfil/perfil.toml` do S3 deixa de ser a fonte assim que houver perfil no banco.

**Decisões**

- **Tabelas (migration `0035_perfil_empresa`)**: `perfil_empresa`, de uma linha só (`id boolean PRIMARY KEY DEFAULT true CHECK (id)`), com `dados jsonb`, `alterado_por`, `alterado_por_sub`, `alterado_em` e `recomparado_em`; e `perfil_empresa_historico (id identity, dados jsonb, alterado_por, alterado_por_sub, alterado_em)`, que recebe a versão anterior a cada gravação. Grants de `radar_api`: SELECT, INSERT e UPDATE na primeira; SELECT e INSERT na segunda (ninguém apaga histórico pela API).
- **Esquema**: o `dados` é validado pela classe `Perfil` de `src/radar/analise/perfil.py`, a mesma que lê o TOML. O campo `exemplo` nunca vem da requisição: gravar pela API sempre grava `exemplo = false`.
- **Quem edita**: variável `RADAR_EDITORES_PERFIL` (e-mails separados por vírgula, comparados sem diferenciar maiúsculas). Vazia ou ausente: qualquer usuário logado edita, como hoje todos são iguais. Com valor: só esses gravam; os outros leem e recebem 403 no `PUT`. O Terraform ganha a variável `emails_editores_perfil` (padrão lista vazia) ligada ao ambiente da Lambda; aplicar é passo de produção, com aval.
- **Rotas**: `GET /api/perfil` → `PerfilOut {dados | null, alterado_por, alterado_em, recalculo_pendente, pode_editar}`; `PUT /api/perfil` com `{dados}` → o mesmo `PerfilOut` (422 em português com o campo que falhou; 403 sem permissão); `GET /api/perfil/pendencias` → `[{campo, rotulo, editais}]`, o que os editais abertos pedem e o perfil não informa, contado de `comparacao.itens` com `situacao = 'verificar'` na análise mais nova de cada edital aberto, quando o item é falta do perfil, por uma de três marcas (constantes de `comparacao.py`, usadas para escrever e para ler): o `motivo` começa por "o perfil não informa" (`MOTIVO_SEM_DADO_NO_PERFIL`; pode ter sufixo), o `motivo` contém "o perfil não lista" (`MARCA_PERFIL_NAO_LISTA`: qualificação ou documento exigido que o perfil não lista), ou, em `atestados`, o `perfil` do item é "nenhum atestado do perfil casa" (`PERFIL_SEM_ATESTADO_QUE_CASE`). Do mais pedido para o menos; `verificar` por outro motivo (divergência entre documentos, trecho ambíguo, valor sem número, atestado que casa só por termo) não é pendência do perfil; `GET /api/perfil/historico` → as 20 últimas alterações, só quem e quando.
- **Quem lê o perfil nas tarefas** (`radar analisar`, `radar recomparar`, `radar evals`): se há linha em `perfil_empresa`, vale ela; senão, a origem de `RADAR_CONFIG_PERFIL` (S3 ou arquivo), como hoje.
- **Carga inicial sem passo manual**: no início do `radar analisar`, se `perfil_empresa` está vazia e o perfil da origem configurada não é de exemplo, ele é gravado no banco (autor "importado do arquivo"). É a primeira rodada das 09:00 depois da subida.
- **Recalcular os vereditos**: a Lambda não recompara (15 s de limite e sem UPDATE em `analise_edital`). Gravar o perfil zera `recomparado_em`; o `radar analisar` começa recomparando quando `recomparado_em` é nulo ou anterior a `alterado_em`, e então o preenche e regrava o `perfil_resumo`. `recalculo_pendente` na API é essa mesma condição.
- **Nada do perfil em log**: só `sub`, e o nome dos campos alterados, nunca os valores.

**Backend — Files:** Create `migrations/versions/0035_perfil_empresa.py`, `src/radar/analise/perfil_banco.py` (ler, gravar com histórico, marcar recomparado, pendências), testes de integração e de esquema; modify `src/radar/analise/perfil.py` e `__init__.py`, `src/radar/cli.py` (carga e recomparação no `analisar`), `src/radar/api/app.py`, `src/radar/api/modelos*.py`, `src/radar/comum/config.py`, `infra/prod/api.tf` e `variables.tf`, `tests/unit/test_infra_estatico.py` se preciso, e os testes de registro (`test_cadeia_migracoes.py`, `test_cadeia_completa.py`, `test_preferencia_esquema.py`, `test_api_papel.py`).

**Testes do backend (primeiro os que falham):** perfil vazio devolve `dados: null`; `PUT` válido grava, devolve `recalculo_pendente: true` e põe a versão anterior no histórico; `exemplo: true` no corpo é ignorado; campo inválido (capital social negativo, atestado sem serviço) dá 422 dizendo o campo; com `RADAR_EDITORES_PERFIL` definido, outro e-mail recebe 403 no `PUT` e lê no `GET` com `pode_editar: false`; pendências contam editais abertos por campo em `verificar` por falta no perfil (dado não informado, com ou sem sufixo; qualificação ou documento que o perfil não lista; atestado sem nenhum do perfil que case) e não contam outro motivo no mesmo campo nem o atestado que casa por termo, e ignoram os encerrados; o `analisar` com `perfil_empresa` vazia importa o perfil do arquivo e, na rodada seguinte, não importa de novo; depois de um `PUT`, o `analisar` recompara e `recalculo_pendente` volta a `false`; o log não contém valor do perfil.

**Front — Files:** Create `src/paginas/Perfil.tsx`, componentes de formulário que faltarem (+ testes); modify `rotas.tsx` (`/perfil`, "Perfil da empresa", grupo `sistema`, antes de "Saúde das coletas"), `rotas.test.ts`, `Shell.test.tsx`, `componentes.test.ts`, `fonte.ts`, `fonteApi.ts`, `fonteExemplo.ts`, `tipos.ts`, `frontend/CLAUDE.md`, e2e e prints do menu.

- A partir do template `settings-sidebar`, com o `CabecalhoPagina` das outras telas. No topo, o bloco "O que mais pedem e a FR ainda não informou" (as pendências, cada uma com quantos editais e um atalho para a seção do formulário) e a barra de preenchimento. Seções: Dados gerais (porte, UF da sede, capital social, patrimônio líquido), Índices contábeis, Atestados técnicos (tabela com adicionar, editar e remover), Qualificações e documentos, Garantia, visita técnica, consórcio e subcontratação, Encaixe (valor máximo de obra e bases). Os rótulos dos campos são os mesmos de `CAMPOS` em `formatos.ts`.
- "Salvar" grava o perfil inteiro; depois de salvar, um `Banner` diz que os vereditos serão recalculados na próxima análise, às 09:00. Sem permissão, o formulário fica só de leitura, com a frase que explica. Sair com alteração não salva pede confirmação.
- Testes: pendências aparecem com a contagem; adicionar atestado e salvar chama `fonte.salvarPerfil` com o perfil inteiro; 422 mostra a mensagem no campo; sem permissão não há botão de salvar; perfil vazio abre com o formulário em branco e as pendências. E2E: abrir pelo menu, preencher capital social, salvar e ver o aviso do recálculo.

**Subida:** migration `0035` no Neon antes do merge (com aval); a variável dos editores é opcional e exige `terraform apply` (com aval). Depois do merge, a primeira rodada das 09:00 importa o perfil do S3 para o banco.
### Task 8: Revisão da branch e documentação

- [ ] Revisão independente da branch inteira (backend e front), como na fase 1, e correção do que ela apontar.
- [ ] `docs/etapas/11-ui-nova-fase2.md` no formato das outras; `docs/checklist.md` com os passos de produção desta fase; `frontend/CLAUDE.md` com as rotas novas.

### Task 9: Preparar a subida (não executa nada em produção)

- [ ] Conferir quais migrations estão no Neon (`alembic current`, só leitura) e listar o que falta aplicar até a `0034` (ou `0035`, com o perfil).
- [ ] Escrever no PR o roteiro de produção, na ordem: migrations no Neon com a URL do dono (o código atual funciona com elas aplicadas), conferência dos grants como `radar_api_lambda`, merge (o deploy troca imagens, Lambdas e o front), `terraform apply -var tag_coletor=<sha>` só se a Task 7 mexer em IAM, e, à parte, ligar o resumo diário (`resumo_agendado = true`).
- [ ] Pedir o aval do Augusto para cada passo que grava em produção.
