# Front do Radar de Licitações

React + Vite + Astryx 0.7.30 (versão exata em core, tema e cli). Texto da interface em pt-BR.

## Contrato (não negociável)

Antes de criar um componente: `astryx search`, depois `src/componentes/`; componente novo só com pedido explícito. A lista de componentes (e de pastas de `src/`) é fechada em `src/componentes.test.ts`.

- **Rotas (lista fechada)**, todas em `src/rotas.tsx`, que também gera o menu lateral, na ordem em que aparecem lá:
  - `/`: Hoje (primeiro no menu): contadores, fila de decisão e prévia do edital com a triagem e o "ver depois" (tecla `D`: 7 dias)
  - `/editais`: lista de editais em tabela (no menu); as abas são os recortes fixos (o último é "Adiados", `?adiados=true`) e, depois deles, as visões salvas de quem usa (só os filtros; a ordenação e a página não entram; a visão aberta vai na URL em `?visao_salva=<nome>`, só para marcar a aba dela)
  - `/acompanhamento`: Acompanhamento (no menu, depois de "Editais"): os editais triados por etapa (Avaliando, Vamos participar, Proposta enviada, Resultado), em quadro ou em lista (`?visao=lista`), com os prazos dos próximos 7 dias; a etapa muda pelo menu do cartão
  - `/edital/:id`: detalhe (fora do menu; com ele aberto, "Editais" fica marcado); a etapa depois de "Vamos participar" e o "ver depois" (só sem triagem) ficam ao lado da triagem, com as anotações e o "pôr na agenda"; o checklist, na aba `?aba=checklist`; na aba Análise cada exigência tem "Está errado" (não muda o veredito)
  - Seção **Prospecção** do menu (`grupo: 'prospeccao'`):
    - `/vai-sair`: itens do Plano de Contratações Anual (PCA) dos órgãos, em tabela com filtros e CSV
    - `/contratos`: contratos a vencer (contratos do PNCP que vencem em 6 a 24 meses e os rescindidos há até 12 meses)
    - `/mercado`: mapa de prospecção, indicadores de água (SINISA) por município
    - `/diarios`: avisos dos diários oficiais (Querido Diário, CC-BY 4.0)
  - Seção **Sistema** do menu (`grupo: 'sistema'`), a última:
    - `/perfil`: Perfil da empresa (antes da Saúde): no topo, o que os editais abertos pedem e o perfil não informa, com atalho para a seção; depois o formulário em seções (dados gerais, índices, atestados, qualificações e documentos, garantia e condições, encaixe). "Salvar" grava o perfil inteiro: o que a tela não edita (pesos, linhas, ajustes, faixas de valor e tipos de cliente da aderência) vai como veio (`src/dados/perfil.ts`). Sem permissão, só leitura
    - `/saude`: Saúde das coletas: situação de cada fonte (em dia, atrasada, falhou, sem leitura), o último dado e a saúde da IA; o selo "atualizado às…" do rodapé do menu leva para lá
  - `/entrar`: login por código no e-mail (Cognito, `src/dados/sessao.ts`); com a fonte de exemplo é só visual. É a única rota com `semMoldura`: página inteira própria, sem o menu nem a paleta de comandos
  - `*`: 404 ("Página não encontrada", com link para a lista (`/editais`)); captura o resto, fica por último e fora do menu

  Rota nova, página nova ou item de menu novo só com pedido explícito. O roteador é `HashRouter` e o build usa `base: './'`.
- **Shell fixo**: `src/componentes/Shell.tsx` (template `shell-side-nav`). Não mude a moldura nem a navegação; o menu sai de `rotas` (os sem grupo no topo, depois Prospecção e Sistema). O App põe o Shell em volta de toda rota, menos a marcada com `semMoldura`.
- **Mesmo esqueleto em toda página com moldura**: o `header` do `Layout` é o `CabecalhoPagina` (trilha só no edital, `h1`, subtítulo em texto secundário, ações à direita, abas por último) e o conteúdo vai em `LayoutContent padding={6}`. Filtros acima de tabela vão na `BarraFiltros` (filtros à esquerda, ações à direita, tudo no tamanho `lg`; o CSV é o `BotaoCsv`).
- **Tabela de borda a borda**: o `Table` do Astryx ocupa a largura inteira da região e a primeira e a última célula guardam a margem da página (é a regra de `astryx docs layout`). Não ponha a tabela num contêiner para "consertar" a margem. Dê a cada coluna peso igual ao piso (`proportional(piso / 10, {minWidth: piso})`): com peso menor que o piso a tabela pede mais largura que a soma dos pisos e rola sem precisar.
- **Cuidado com regra do StyleX igual a uma do Astryx**: o nosso CSS sai fora das camadas do Astryx e a mesma declaração vira a mesma classe. `paddingInline: --spacing-2` num `xstyle` nosso tirou o recuo da primeira coluna de todas as tabelas compactas (veja `compacto` em `TriagemEdital.tsx`).
- **Fronteiras** (`npm run lint`, eslint-plugin-boundaries): só `src/rotas.tsx` importa páginas (além do teste da própria página); páginas não importam páginas; componentes não importam páginas; ninguém importa arquivo `*.test.*`.
- Só o Shell e o App leem `rotas`; página não importa `src/rotas.tsx`.
- **Sair com alteração não salva**: página com formulário longo chama `useRascunhoPendente(mudou)` (`src/dados/rascunho.ts`); o App segura a troca de endereço e pergunta antes de sair. Hoje só o Perfil usa. Não troque o roteador por causa disso.
- **Paleta de comandos** (`Ctrl K`/`Cmd K`, `src/componentes/PaletaComandos.tsx`): montada no App, ao lado do Shell, em qualquer tela com moldura (no login, não); oferece as páginas do menu (o App as passa, de `rotas`) e os editais abertos, carregados só quando ela abre. Não é rota nem item de menu.
- **Sem HTML cru** (`react/forbid-elements`): nada de `button`, `input`, `select`, `textarea`, `form`, `label`, `table`, `a`, `img`, `div`, `span`, `section`, `p`, `ul`, `li`, `h1`–`h6` fora de `src/componentes/base/`. Também nada de `style` ou `className` em elemento do DOM (`react/forbid-dom-props`).
- **Sem outra biblioteca de UI nem CSS** (`no-restricted-imports`): MUI, antd, Chakra, Bootstrap, Tailwind, styled-components, Emotion, Mantine, Radix, Headless UI, PrimeReact, Semantic UI, Fluent UI, daisyUI, NextUI/HeroUI e shadcn são proibidos. CSS/SCSS/Sass/Less (inclusive `?inline`) só em `src/main.tsx`. Nada de cor ou medida fixa: props, `xstyle` e tokens.
- **Dependências de runtime**: só as de `src/dependencias.test.ts`. Dependência nova só com pedido explícito, editando essa lista.
- **Nada de fora de `src/`** (`boundaries/no-unknown-dependencies`): código de `src/` só importa arquivos de `src/` (e pacotes); uma pasta paralela como `frontend/ui/` reprova, com qualquer número de `../`. Import absoluto (`/ui/X`) também. As regras de HTML cru, `style`/`className`, bibliotecas e CSS valem em todo o front, não só em `src/`.
- **Sem duplicação** (`npm run duplicacao`: jscpd com threshold 0 e minTokens 50 no front inteiro, menos `node_modules`, `dist`, relatórios, screenshots, `api.d.ts` e JSON): reaproveite em vez de copiar.
- **Regra não se desliga por comentário**: o ESLint roda com `noInlineConfig` e `--max-warnings 0`, e `npm run contrato:verificar` (`scripts/verificar-contrato.mjs`) reprova qualquer diretiva de desligar regra do ESLint, config inline ou marcador de ignorar do jscpd em qualquer arquivo de código do front.
- **Tipos da API**: `src/dados/api.d.ts` é gerado (`npm run contrato`) do `openapi.json`; o CI reprova se divergir. `Linha` e `UF` vêm do `config/filtro.toml` por esse caminho: `LINHAS` e `UFS` em `src/dados/formatos.ts` não compilam se ficarem diferentes.
- Nunca afrouxe uma regra do `eslint.config.js` ou do `.jscpd.json` para algo passar. `src/eslint-contrato.test.ts` prova que as regras pegam a deriva.

### Arquivos de guarda e o trailer `Contrato-Front: aprovado`

Estes arquivos fazem o contrato valer e só mudam com aprovação explícita do Augusto: `eslint.config.*`, `.jscpd.json`, `package.json`, `package-lock.json`, `index.html`, `vite.config.*`, `vitest.config.*`, `tsconfig*.json`, `playwright.config.ts`, `.gitignore` (da raiz e do front), este `CLAUDE.md`, `src/rotas.test.ts`, `src/dependencias.test.ts`, `src/componentes.test.ts`, `src/eslint-contrato.test.ts`, `src/componentes/Shell.tsx`, `e2e/` (inclusive os screenshots), `scripts/`, `.github/workflows/ci.yml`, `.github/workflows/guarda-base.yml` e `.github/CODEOWNERS` (lista em `scripts/contrato-guardado.mjs`).

A guarda é só o job `guarda-base` (`.github/workflows/guarda-base.yml`) e reprova o PR em que algum deles mudou sem que pelo menos um commit do PR tenha, no bloco final da mensagem, o trailer:

```
Contrato-Front: aprovado
```

O job roda por `pull_request_target`, ou seja, a definição do workflow vem da branch base e um PR não consegue editá-la. Ele faz checkout da base, busca `refs/pull/N/head` só como dados e roda o `scripts/contrato-guardado.mjs` da base com git; não executa código do PR. A lista de arquivos guardados também é a da base.

Por que só ele: o job antigo `contrato-guardado` do `ci.yml` rodava a definição da cabeça do PR, então um PR podia neutralizá-lo editando o próprio `ci.yml`; por isso foi removido. A guarda pressupõe o fluxo por PR, obrigatório na `main` (PR exigido, checks qualidade/front/guarda-base/e2e, `enforce_admins`); push direto à `main` não passa por ela e a esvazia.

Agente nenhum põe esse trailer por conta própria: só quando o Augusto pediu a mudança no contrato. Se a mudança não foi pedida, desfaça-a.

Antes de commitar, dentro de `frontend/`: `npm test`, `npm run lint`, `npm run duplicacao`, `npm run contrato:verificar`, `npm run build` e `npx tsc --noEmit`.

## Astryx (bloco gerenciado pelo `npx astryx init`; não edite à mão)

<!-- ASTRYX:START -->
Astryx v0.7.30 · 180 components
CLI: run every command as `npx astryx <cmd>` (shown below as `astryx ...`).

SETUP (once, in app entry e.g. main.tsx) — without these, components render unstyled:
  import "@astryxdesign/core/reset.css";
  import "@astryxdesign/core/astryx.css";
  reset.css makes the page follow the OS light/dark setting. Existing app whose own colors don't follow it (no light-dark() or prefers-color-scheme): add :where(html:not([data-theme])) { color-scheme: light } after the imports, plus .dark { color-scheme: dark } if it puts .dark on <html>. A <Theme> doesn't change the app's own colors.

WORKFLOW — start every page from a template, never from scratch:
1. `astryx build "<idea>"` — names the template to scaffold from and the parts it lacks.
2. `astryx template <name> <path>` — scaffold it; keep its frame, gap and padding; replace the content.
3. `astryx component <Name>` to read props before using one; `astryx template <Block>` prints a block example to read for a part it lacks. Astryx names differ from other libraries: buttons, badges, tokens and tabs take their text in `label` (Text, Heading and Link take children), booleans start with `is` or `has` (`isOpen`, `isDisabled`), and every input takes `value` and `onChange`.
Changing an existing page? Keep it: skip step 2 and add components inside its sections; read a block example when it helps.
Before you deliver a build, run `astryx doctor --built <dir>`; don't deliver it if it fails.
When asked to share a page as one file, run `astryx experimental export <page.tsx>`: the file opens anywhere and its controls work; `--reverse` gets the source back.

RULES:
- No <div> — components handle all layout and spacing.
- Read `astryx docs layout` before changing a template's frame.
- Dense data = rows (Table, List/Item), not Card-wrapped lists. Badge = counts only.
- Style with component props first, then the xstyle prop / StyleX tokens. No raw hex/px.
- Palettes and custom colors go through the theme, never :root overrides; so does a denser or roomier app, never gap and padding changes page by page. A change to one kind of part (the sidebar, its selected item, the gaps in a form) is a theme change too, not props on one page. Run `astryx theme add <slug>` to import; in code, extend an imported theme to customize it; `theme eject <slug>` only forks source. See `astryx docs theme`.
- SELF-CHECK: re-read the file; replace any className=, style={{…}}, raw <div>/<span>, imported .css/@apply, or hardcoded #hex/px with the component or the xstyle prop + a token.

`astryx help` lists every command. Key ones beyond the workflow:
  search "<query>"   find any component / hook / doc / template
  discover <words>   integrations you could add
  docs <topic>       getting-started, principles, tokens, theme … (`astryx docs` lists all)
  docs cli           commands and API reference
  docs authoring     build an integration package, and every field it holds
  upgrade --from <old version> --apply   run after a dependency bump
To remove this block, run `astryx init --remove-agents`, which removes it from the agent files at the project root and in the folder you run it in; from any other file it leaves, delete everything from ASTRYX:START to ASTRYX:END.
<!-- ASTRYX:END -->
