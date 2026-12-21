# UI nova, fase 1 (só front) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trocar a moldura e as telas Hoje, Editais, Edital e Prospecção pelas aprovadas no canvas, usando só a API que já existe.

**Architecture:** O `Shell` passa de `TopNav` para `SideNav`, ainda gerado de `rotas`. Hoje e Editais deixam de usar cartões: a fila é `List` com um `LayoutPanel` de prévia, a lista é `Table` com plugins. O Edital reaproveita os componentes de seção atuais dentro de abas. Nenhum tipo da API muda.

**Tech Stack:** React 19, Vite, TypeScript, Astryx 0.7.30 (`@astryxdesign/core`, `theme-neutral`, `cli`), StyleX, react-router (`HashRouter`), Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-20-ui-nova-design.md` e o canvas que ela cita.

## Global Constraints

- Tudo em `frontend/`. Leia `frontend/CLAUDE.md` antes de começar: ele é o contrato.
- Sem HTML cru, sem `style`/`className`, sem cor ou medida fixa, sem outra biblioteca de UI.
- Antes de usar um componente do Astryx: `npx astryx component <Nome>`. Antes de criar um: `npx astryx search`.
- Texto da interface em pt-BR. Rótulos exatos estão nas tarefas; não invente sinônimos.
- As nove rotas e suas URLs não mudam. Parâmetros de consulta atuais continuam valendo.
- Nenhuma dependência de runtime nova.
- Antes de cada commit, em `frontend/`: `npm test`, `npm run lint`, `npm run duplicacao`, `npm run contrato:verificar`, `npm run build`, `npx tsc --noEmit`.
- Arquivo guardado (lista em `scripts/contrato-guardado.mjs`) só muda em commit com o trailer `Contrato-Front: aprovado`. O Augusto aprovou esta mudança de contrato em 2026-12-20; não use o trailer para nada fora deste plano.
- Screenshots do e2e são referências só do Linux: regere com `npx playwright test --update-snapshots` no container Linux do CI, nunca no Windows.
- Alvo de toque de 44 px no celular (`--spacing-11`), como já fazem `Lista.tsx` e `TriagemEdital.tsx`.

## Review Focus

- Edital sem análise, sem histórico e sem planilha (o caso da fonte de exemplo): a prévia e as abas mostram um aviso de uma linha, sem bloco vazio e sem erro.
- Fila vazia (nada para decidir): a prévia mostra `EmptyState`, os atalhos de teclado não fazem nada e não lançam erro.
- Atalho de teclado com o foco num campo de texto (busca da tabela, motivo do "Não vamos"): a tecla digita, não tria.
- Falha ao gravar a triagem pelo atalho ou em lote: o estado volta ao que era e o aviso em português aparece, como no botão.
- 390 px de largura: nenhuma tela passa da largura; a prévia some e a linha da fila leva ao Edital.

## Mapa de arquivos

| Arquivo | Ação | Papel |
|---|---|---|
| `package.json`, `package-lock.json` | modificar | Astryx 0.7.30 |
| `src/rotas.tsx`, `src/rotas.test.ts` | modificar | campo `grupo`, nomes do menu |
| `src/componentes/Shell.tsx`, `Shell.test.tsx` | modificar | `SideNav` |
| `src/componentes/FilaEditais.tsx` | criar | linhas da fila (prazo, objeto, órgão, selos) |
| `src/componentes/PreviaEdital.tsx` | criar | painel de prévia com decisão |
| `src/componentes/FatosEdital.tsx` | criar | faixa de fatos (prazo, valor, encaixe, corte) |
| `src/componentes/OrdemCriterios.tsx` | criar (substitui `PrioridadeCriterios.tsx`) | seletor "Ordem" |
| `src/componentes/AbasProspeccao.tsx` | criar | abas das quatro páginas de prospecção |
| `src/componentes/SeloAderencia.tsx` | criar (extraído de `CartaoEdital.tsx`) | `SeloAderencia`, `SeloAConferir` |
| `src/componentes/CartaoEdital.tsx`, `SecaoPainel.tsx`, `ContadorPainel.tsx`, `PrioridadeCriterios.tsx`, `FiltrosEditais.tsx` | remover | substituídos |
| `src/dados/useAtalhosTriagem.ts` | criar | atalhos J K P A N |
| `src/paginas/Painel.tsx` | reescrever | tela Hoje |
| `src/paginas/Lista.tsx`, `src/componentes/TabelaEditais.tsx` | modificar | tela Editais |
| `src/paginas/Detalhe.tsx` | reescrever | tela Edital |
| `src/paginas/VaiSair.tsx`, `ContratosAVencer.tsx`, `Mercado.tsx`, `Diarios.tsx` | modificar | cabeçalho com abas |
| `src/componentes.test.ts`, `frontend/CLAUDE.md`, `e2e/*` | modificar | contrato |

---

### Task 1: Astryx 0.7.30

**Files:** Modify `frontend/package.json`, `frontend/package-lock.json`, `frontend/CLAUDE.md` (bloco ASTRYX), o que o codemod tocar em `src/`.

- [ ] **Step 1:** Em `frontend/`, troque as três versões `0.7.17` por `0.7.30` em `package.json` e rode `npm install`.
- [ ] **Step 2:** `npx astryx upgrade --from 0.7.17 --apply` e depois `npx astryx init` para regenerar o bloco gerenciado do `CLAUDE.md`.
- [ ] **Step 3:** Rode os seis comandos de verificação. Esperado: todos passam. Se um teste de screenshot do `Shell.test.tsx` ou props quebrarem, corrija o uso, não o teste.
- [ ] **Step 4:** `npx astryx doctor`. Esperado: nenhum `[error]`.
- [ ] **Step 5:** Commit `front: Astryx 0.7.30` com o trailer `Contrato-Front: aprovado`.

### Task 2: Moldura lateral

**Files:** Modify `src/rotas.tsx`, `src/rotas.test.ts`, `src/componentes/Shell.tsx`, `src/componentes/Shell.test.tsx`, `e2e/shell.spec.ts`, `frontend/CLAUDE.md`.

**Interfaces:**
- Produces: `type Rota = {caminho: string; nome: string; noMenu: boolean; grupo?: 'prospeccao'; elemento: ComponentType}`.
- Nomes no menu: `/` → "Hoje", `/editais` → "Editais", e no grupo `prospeccao`: `/vai-sair` → "Vai sair", `/contratos` → "Contratos a vencer", `/mercado` → "Mercado", `/diarios` → "Diários oficiais" (`noMenu: true`).

- [ ] **Step 1: Teste que falha** em `src/rotas.test.ts`: a ordem dos caminhos fica igual; o segundo teste passa a ser

```ts
it('o menu tem Hoje e Editais e, em Prospecção, Vai sair, Contratos, Mercado e Diários', () => {
  const noMenu = rotas.filter(r => r.noMenu);
  expect(noMenu.filter(r => r.grupo === undefined).map(r => [r.caminho, r.nome])).toEqual([
    ['/', 'Hoje'],
    ['/editais', 'Editais'],
  ]);
  expect(noMenu.filter(r => r.grupo === 'prospeccao').map(r => r.caminho)).toEqual([
    '/vai-sair',
    '/contratos',
    '/mercado',
    '/diarios',
  ]);
});
```

- [ ] **Step 2:** Em `Shell.test.tsx`, troque as asserções da barra por: existe `navigation` chamada "Navegação principal"; o link "Hoje" tem `aria-current="page"` em `/`; existe o grupo "Prospecção" com quatro links; o selo de atualização continua aparecendo. Rode `npm test -- Shell rotas`: FAIL.
- [ ] **Step 3:** Atualize `rotas` (array na ordem do teste dos caminhos; o grupo só marca). No `Shell`, use `AppShell` com `sideNav={<SideNav header={<SideNavHeading …"Radar FR" />} footer={<Selo />}>…}`: itens sem grupo como `SideNavItem`, os de `prospeccao` dentro de um `SideNavSection` de título "Prospecção". `isSelected` quando `pathname === caminho`; em `/edital/:id`, "Editais" fica selecionado. Mantenha `variant="surface"` e `height="auto"`. O `tituloDaRota` do `App.tsx` passa a dar "Hoje · Radar FR" sem mudança de código.
- [ ] **Step 4:** `e2e/shell.spec.ts`: o screenshot `shell.png` passa a ser do `navigation` lateral no desktop; `gaveta.png` continua sendo a gaveta do celular. Atualize `painel.spec.ts` e os demais onde o texto "Painel" do menu é usado.
- [ ] **Step 5:** `frontend/CLAUDE.md`: troque `shell-top-nav` por `shell-side-nav` e descreva o menu novo na lista de rotas.
- [ ] **Step 6:** Verificação completa; regere os dois screenshots no container Linux; `npx playwright test shell` passa.
- [ ] **Step 7:** Commit `front: menu lateral com Hoje, Editais e Prospecção` com o trailer.

### Task 3: Fila e prévia (componentes)

**Files:** Create `src/componentes/SeloAderencia.tsx`, `FilaEditais.tsx`, `PreviaEdital.tsx`, `FatosEdital.tsx`, `OrdemCriterios.tsx` e seus `.test.tsx`; create `src/dados/useAtalhosTriagem.ts` e teste; modify `src/componentes.test.ts`.

**Interfaces:**
- `SeloAderencia({veredito, motivo})` e `SeloAConferir({dado})`: movidos sem mudar de `CartaoEdital.tsx`.
- `FilaEditais({editais, agora, comAderencia, selecionado, aoSelecionar, hrefDe}: {editais: EditalResumo[]; agora: Date; comAderencia: boolean; selecionado: string | null; aoSelecionar: (id: string) => void; hrefDe: (e: EditalResumo) => string})`. Cada linha: selo de prazo (`formatarPrazo`), objeto em uma linha (`maxLines={1}`), "órgão · município/UF", `SeloAderencia`, `TokensLinhas`, valor, "Novo" quando `primeiro_visto_em` é das últimas 24 horas de `agora`, e `SeloAlterado` quando há `mudou_em`. No celular a linha é um link para `hrefDe(e)`; no desktop, seleciona.
- `FatosEdital({edital, corte}: {edital: EditalResumo | EditalDetalhe; corte: number | null})`: "Propostas até", "Valor estimado", "Encaixe com a FR" (com `ProgressBar`, só se `edital.aderencia`), "Corte provável" (só se `corte !== null`).
- `PreviaEdital({id, triagem, hrefCompleto}: {id: string | null; triagem: UsoTriagem; hrefCompleto: string})`: carrega `fonte.obter`, `fonte.analise` e `fonte.historico` com `useCarga`; mostra título (objeto), `FatosEdital`, até 4 itens da análise ("Conferir" antes de "Atende"), a frase do histórico do órgão quando houver régua, `TriagemEdital` no rodapé e o link "Abrir completo". Com `id === null`: `EmptyState` "Nada selecionado".
- `OrdemCriterios({ordem, aoPorEmPrimeiro}: {ordem: Criterio[]; aoPorEmPrimeiro: (c: Criterio) => void})`: `Selector` `variant="ghost"`, rótulo "Ordem", valor = `ordem[0]`.
- `useAtalhosTriagem({ids, selecionado, aoSelecionar, aoTriar}: {ids: string[]; selecionado: string | null; aoSelecionar: (id: string) => void; aoTriar: (estado: EstadoTriagem) => void}): void`. Teclas: `j` próximo, `k` anterior, `p` → `participar`, `a` → `avaliando`, `n` → `nao_vamos`. Ignora quando o alvo é campo de texto ou há modificador. Use `useHotkeys` do Astryx se ele cobrir isso; senão, `keydown` no `document`.

- [ ] **Step 1: Testes que falham.**
  - `FilaEditais.test.tsx`: renderiza 2 editais da `fonteExemplo`; a linha de `selecionado` tem `aria-current="true"`; clicar na outra chama `aoSelecionar` com o `id_publico` dela.
  - `PreviaEdital.test.tsx`: com `id` de um edital de exemplo sem análise, mostra o objeto, "Este edital ainda não foi analisado" em uma linha e os três botões de triagem; com `id={null}`, mostra "Nada selecionado" e nenhum botão.
  - `useAtalhosTriagem.test.tsx`: com `ids=['a','b']` e `selecionado='a'`, `j` chama `aoSelecionar('b')`; `k` em `'a'` não chama nada; `n` chama `aoTriar('nao_vamos')`; `n` com o foco num `TextInput` não chama; com `ids=[]` nenhuma tecla chama nada.
  - `OrdemCriterios.test.tsx`: com `ordem=['prazo','valor','local']`, escolher "Valor" chama `aoPorEmPrimeiro('valor')`.
- [ ] **Step 2:** `npm test -- FilaEditais PreviaEdital useAtalhosTriagem OrdemCriterios`: FAIL.
- [ ] **Step 3:** Implemente os cinco arquivos e o hook. Atualize `COMPONENTES` em `componentes.test.ts` (entram os cinco novos; `CartaoEdital.tsx` ainda fica até a Task 5).
- [ ] **Step 4:** Verificação completa passa.
- [ ] **Step 5:** Commit `front: fila, prévia e atalhos de triagem` com o trailer.

### Task 4: Tela Hoje

**Files:** Rewrite `src/paginas/Painel.tsx`, `Painel.test.tsx`; modify `e2e/painel.spec.ts`, `e2e/triagem.spec.ts`, `e2e/prioridade.spec.ts`; remove `SecaoPainel.tsx`, `ContadorPainel.tsx`, `PrioridadeCriterios.tsx` (+ testes); modify `componentes.test.ts`.

**Interfaces:** Consumes Task 3. A rota e o export `Painel` não mudam.

Estrutura da página, de cima para baixo:
1. `LayoutHeader`: título "Hoje", data por extenso, e à direita `AvisoColeta` (quando `dados.coleta` tem falha).
2. Faixa de quatro contadores numa linha (`Grid columns={{minWidth: 150, max: 4}}`), cada um um link com número e rótulo na mesma linha: "para decidir", "na reta final", "novos", "abertos ao todo". Os `href` são os mesmos de hoje (`HREF_RETA_FINAL`, `hrefDecidir`, `HREF_NOVOS`, `/editais`).
3. `Layout` com a fila em `content` e `PreviaEdital` num `LayoutPanel` em `end` (largura 420 a 560, redimensionável). Abaixo de 768 px (`useMediaQuery`) o painel não é renderizado.
4. Barra da fila: `SegmentedControl` com "Para decidir · N" (seções `decidir` + `mais_adiante`), "Acompanhando · N" (`reta_final` + `acompanhando`) e "Talvez interesse" (carrega `fonte.talvezInteresse()` só quando aberta); `OrdemCriterios` à direita.

Comportamento: o primeiro item da aba fica selecionado ao carregar. Triar pelo painel ou pelo atalho usa `useTriagem().mudar`; "Não vamos" tira a linha e seleciona a seguinte. O redirecionamento de `#/?linha=…` para `/editais` continua.

- [ ] **Step 1: Testes que falham** em `Painel.test.tsx`: título "Hoje"; quatro contadores com os mesmos `href` de hoje; aba "Para decidir" lista os editais de `decidir` e `mais_adiante` da fonte de exemplo; o primeiro está selecionado e a prévia mostra o objeto dele; marcar "Não vamos" tira a linha e seleciona a seguinte; com a fila vazia aparece "Nada para decidir agora." e a prévia mostra "Nada selecionado"; `perfil_exemplo` continua mostrando "Aderência indisponível: perfil não carregado."
- [ ] **Step 2:** `npm test -- Painel`: FAIL.
- [ ] **Step 3:** Reescreva `Painel.tsx`; apague os três componentes substituídos e tire-os de `COMPONENTES`.
- [ ] **Step 4:** E2E: `painel.spec.ts` (contador de decidir leva à lista filtrada; link antigo; largura), `triagem.spec.ts` (triar pela prévia, "Não vamos" some e "Desfazer" traz de volta, contadores batem com a Lista, alvos de 44 px no celular), `prioridade.spec.ts` (o seletor "Ordem" mostra Prazo, Valor e Local sem Aderência no perfil de exemplo; pôr Local em primeiro reordena a fila; vale na Lista depois de navegar). Acrescente: no desktop, a tecla `n` com a fila em foco descarta o selecionado.
- [ ] **Step 5:** Verificação completa e `npx playwright test painel triagem prioridade` no container.
- [ ] **Step 6:** Commit `front: tela Hoje com fila e prévia` com o trailer.

### Task 5: Tela Editais

**Files:** Modify `src/paginas/Lista.tsx`, `Lista.test.tsx`, `src/componentes/TabelaEditais.tsx`, `src/dados/useFiltrosDaUrl.ts`; remove `CartaoEdital.tsx`, `FiltrosEditais.tsx`; modify `componentes.test.ts`, `e2e/navegacao.spec.ts`, `e2e/triagem.spec.ts`.

Mudanças:
1. A tabela é a única apresentação. `?visao=tabela` é ignorado sem erro.
2. Abas (`TabList`, valor derivado da URL): "Abertos" (sem recorte), "Novos" (`novos=true`), "Encerram em 7 dias" (`encerra_em_dias=7`), "Aptos" (`veredito=apto`; oculta com `perfil_exemplo`), "Descartados" (`triagem=nao_vamos`). Trocar de aba limpa as chaves de `CHAVES_RECORTE` e põe a da aba. URL com recorte que não bate com nenhuma aba (vinda de um contador do Hoje) mostra a linha de recorte atual com "Mostrar todos".
3. `PowerSearch` no lugar de `FiltrosEditais` e dos dois `ToggleButton`, com os campos `linha` (LINHAS), `uf` (UFS), `veredito` e `triagem`, lendo e gravando os mesmos parâmetros da URL.
4. `TabelaEditais`: coluna "Objeto e órgão" (objeto como `Link` em negrito, órgão · local · fonte em `supporting`), "Prazo" com `useTableRowStatus` (erro até 3 dias, aviso até 7), "Linha", "Valor estimado" à direita, "Aderência" (`SeloAderencia` + motivo em `supporting`), "Triagem". Saem "Prior.", "Fonte" e "Modalidade" como colunas próprias. Seleção com `useTableSelectionState` e `TableSelectionToolbar` com "Avaliando", "Vamos participar" e "Não vamos", que chamam `triagem.mudar` para cada selecionado e mostram um só aviso com o total de falhas. Paginação no navegador de 25 por página (`useTablePagination`). `OrdemCriterios` e "Exportar CSV" ficam na barra acima.

- [ ] **Step 1: Testes que falham** em `Lista.test.tsx`: sem parâmetros, a aba "Abertos" está selecionada e há uma `table`; clicar em "Encerram em 7 dias" põe `encerra_em_dias=7` na URL e chama `fonte.listar` com `encerraEmDias: 7`; `?visao=tabela` não quebra; `?encerra_em_dias=20&triagem=sem` mostra o recorte e "Mostrar todos"; selecionar duas linhas e clicar "Não vamos" chama `fonte.triar` duas vezes e as duas somem; com uma das duas gravações falhando, uma linha fica e aparece "1 não foi gravado".
- [ ] **Step 2:** `npm test -- Lista`: FAIL.
- [ ] **Step 3:** Implemente. Apague `CartaoEdital.tsx` e `FiltrosEditais.tsx` e atualize `COMPONENTES`.
- [ ] **Step 4:** E2E: `navegacao.spec.ts` (abrir um edital filtrado e o caminho de volta mantém o filtro), `triagem.spec.ts` (aba "Descartados" traz os "Não vamos"). No celular a tabela rola dentro da própria caixa e a página não passa da largura.
- [ ] **Step 5:** Verificação completa e e2e no container.
- [ ] **Step 6:** Commit `front: Editais em tabela com abas, busca e ação em lote` com o trailer.

### Task 6: Tela Edital

**Files:** Rewrite `src/paginas/Detalhe.tsx`, `Detalhe.test.tsx`; modify `e2e/navegacao.spec.ts`.

Estrutura:
1. Cabeçalho: `Breadcrumbs` "Editais" (leva a `/editais` com a consulta de origem) › órgão; `Heading` nível 1 com o **objeto** (`maxLines={2}`); selos (aderência, linhas, local, fonte); à direita `TriagemEdital` e o botão "Abrir no sistema de origem". O motivo do "Não vamos" continua aparecendo logo abaixo quando o estado é esse.
2. `FatosEdital` (corte = `valor_estimado` × (1 − `mediana`/100) da primeira entrada de `historico.reguas` cuja `linha` está em `edital.linhas`, com `mediana` não nula e `poucos_casos` falso; senão `null`. A mesma função, `corteProvavel(edital, historico): number | null` em `src/dados/formatos.ts`, serve à prévia e ao Edital; confira no teste de `ReguaDesconto` se `mediana` vem em pontos percentuais antes de fixar a conta).
3. `MudancasEdital` como `Banner` de aviso acima das abas quando `edital.mudancas` não é vazio.
4. `TabList` com a aba na URL (`?aba=`): "Resumo", "Exigências", "Preços e concorrência", "Planilha", "Impugnação". Conteúdo:
   - Resumo: veredito (`PontuacaoAderencia` + primeiros itens da `Aderencia`), "Riscos e pagamento", objeto na íntegra.
   - Exigências: `Aderencia` inteira. Cada item já traz `documento`, `pagina` e `trecho` na API: mantenha-os visíveis na linha.
   - Preços e concorrência: `HistoricoOrgao`, `PrecosReferencia`, `PropostasLicitacao`.
   - Planilha: `PlanilhaEdital`.
   - Impugnação: `PontosContestaveis`.
   Cada aba só carrega seus dados quando aberta pela primeira vez.
5. `LayoutPanel` à direita (340 px; vai para baixo do conteúdo em tela estreita): "Prazos" (`analise.prazos_processo`, por `tipo`: impugnação, esclarecimento, visita técnica, sessão; mais o encerramento das propostas do edital; o próximo ainda não vencido em destaque) e "Dados do edital" (o `MetadataList` atual, sem órgão, objeto e linhas, que já estão no cabeçalho).

- [ ] **Step 1: Testes que falham** em `Detalhe.test.tsx`: o `h1` é o objeto, não o órgão; a trilha tem o link "Editais" com a consulta de origem; existem as cinco abas e "Resumo" está selecionada; `?aba=planilha` abre "Planilha" e só então `fonte.planilha` é chamada; edital de exemplo sem análise mostra "Este edital ainda não foi analisado" na aba Resumo e nenhuma das frases "Sem histórico", "Sem preços", "Sem planilha" na página; `?aba=xyz` cai em "Resumo"; edital inexistente continua mostrando "Edital não encontrado".
- [ ] **Step 2:** `npm test -- Detalhe`: FAIL.
- [ ] **Step 3:** Reescreva `Detalhe.tsx` reaproveitando os componentes de seção sem alterá-los, salvo o que o teste exigir.
- [ ] **Step 4:** E2E `navegacao.spec.ts`: o link "Editais" da trilha volta com o filtro; a largura não estoura no celular.
- [ ] **Step 5:** Verificação completa e e2e no container.
- [ ] **Step 6:** Commit `front: Edital com objeto no título, abas e coluna lateral` com o trailer.

### Task 7: Prospecção em abas e fechamento

**Files:** Create `src/componentes/AbasProspeccao.tsx` (+ teste); modify `src/paginas/VaiSair.tsx`, `ContratosAVencer.tsx`, `Mercado.tsx`, `Diarios.tsx` e testes; modify `componentes.test.ts`, `frontend/CLAUDE.md`; create `docs/etapas/10-ui-nova.md`.

**Interfaces:** `AbasProspeccao({atual}: {atual: '/vai-sair' | '/contratos' | '/mercado' | '/diarios'})`: `LayoutHeader` com o título "Prospecção", a frase "O que ainda não virou edital" e um `TabList` de links "Vai sair", "Contratos a vencer", "Mercado", "Diários oficiais". O componente não importa `rotas`.

- [ ] **Step 1: Teste que falha** `AbasProspeccao.test.tsx`: com `atual="/mercado"`, a aba "Mercado" está selecionada e as outras três são links para os caminhos certos. Em cada teste de página: o `h1` é "Prospecção" e a aba da página está selecionada.
- [ ] **Step 2:** `npm test -- AbasProspeccao VaiSair ContratosAVencer Mercado Diarios`: FAIL.
- [ ] **Step 3:** Implemente e troque o `LayoutHeader` das quatro páginas. O link "Avisos dos diários oficiais" do antigo Painel já saiu na Task 4.
- [ ] **Step 4:** `frontend/CLAUDE.md`: seção de rotas com os nomes e o menu novos. `docs/etapas/10-ui-nova.md`: o que mudou, as trocas (cartões por linhas, abas no lugar da página longa, o que ficou para a fase 2) e os testes, no formato de `docs/etapas/08-painel.md`.
- [ ] **Step 5:** Verificação completa; e2e inteiro no container; `npx astryx doctor --built dist`.
- [ ] **Step 6:** Commit `front: Prospecção em abas e nota da etapa` com o trailer. Abra o PR para `main`.
