# Etapa 12: polimento visual e tela de login

As etapas 10 e 11 trocaram as telas uma a uma, e cada uma ficou com o seu cabeçalho, a sua barra de filtros e a sua margem. Esta etapa não cria tela nem regra de negócio: deixa as telas iguais no que é igual e refaz o login. Os prints de antes e depois foram tirados em 1366×768 e 390×844, nos temas claro e escuro.

## O que foi feito

- **Login fora da moldura.** `/entrar` aparecia dentro do `Shell`, com o menu inteiro para quem ainda não tinha entrado. A rota ganhou a marca `semMoldura` em `rotas.tsx` e o App só põe o `Shell` e a paleta de comandos em volta das outras. A tela foi refeita em duas metades (painel da marca e formulário) e vira uma coluna abaixo de 900 px. O fluxo, os textos de erro e os dois passos não mudaram.
- **Um cabeçalho só** (`CabecalhoPagina`): trilha (só no edital), `h1`, subtítulo em texto secundário, ações à direita e as abas por último, com a mesma margem e o mesmo divisor. Nas quatro páginas de prospecção as abas vinham acima do título; em Editais sobravam 48 px entre as abas e os filtros.
- **Uma barra de filtros só** (`BarraFiltros`, com `FiltroMeses` e `BotaoCsv`): uma linha que quebra quando falta largura, filtros à esquerda e ações à direita, tudo no tamanho `lg`. "Baixar CSV" e "Exportar CSV" viraram "Exportar CSV". Em Editais o botão saiu de cima da tabela e foi para a barra.
- **Tabelas na margem da página.** A regra do Astryx é tabela de borda a borda, com a primeira e a última célula guardando a margem. Ela já valia no cabeçalho das tabelas, mas não no corpo das compactas: um `xstyle` nosso (`paddingInline: --spacing-2`, em `TriagemEdital`) gerava a mesma classe da célula compacta do Astryx, fora das camadas dele, e passava por cima do recuo. Corrigida a regra, todas as tabelas alinharam de uma vez.
- **Colunas.** No Mercado, "Perdas" e "Hidrometração" quebravam letra a letra. Em Contratos a vencer a coluna "Fonte" ficava fora da tela em 1366 px, porque os pesos das colunas eram menores que os pisos. Os pesos passaram a ser iguais aos pisos em todas as tabelas.
- **Hoje**: a triagem e o "Ver depois" da prévia subiram para antes do resumo da análise (aparecem sem rolar em 1366×768); a fila ganhou o mesmo respiro da prévia.
- **Acompanhamento**: registrar um resultado tira o prazo do edital da faixa "Próximos 7 dias" na hora; tirar um edital de "Resultado" recarrega o quadro sem tirá-lo da tela. Com o quadro vazio, a frase dos descartados não aparece.
- **API**: id de edital com NUL ou substituto solto na URL responde 404 em vez de 500 (`separar_id_publico`). Era a pendência da etapa 11.

## Regras que a etapa fixou

Estão no `frontend/CLAUDE.md`: toda página com moldura usa `CabecalhoPagina` e `LayoutContent padding={6}`; filtro acima de tabela vai na `BarraFiltros`; tabela fica de borda a borda, com peso de coluna igual ao piso; regra do StyleX igual a uma do Astryx é a mesma classe e ganha dela.

## Trocas

- **Painel da marca do login com duas cores.** No tema claro ele usa a cor de destaque do tema, com o texto feito para ela. No escuro esse par é quase branco, e meia tela clara desfaz o tema escuro: lá o painel usa a cor de superfície. As duas saem de tokens; a troca é por consulta de mídia, porque o `light-dark()` não sobrevive ao build.
- **Caixa de seleção de Editais 8 px antes da margem.** A coluna de seleção é do Astryx, tem 36 px e não aceita largura: a caixa fica em 16 px da borda, igual no cabeçalho e no corpo, e o texto das outras tabelas, em 24 px.
- **Vai sair quebra em duas linhas em 1366 px.** Período, linha de serviço, UF, "só os que ainda não viraram edital" e o CSV somam mais que a largura. Caber numa linha pede encurtar um rótulo ou trocar o período por um seletor, e isso é decisão de produto.

## O que ficou de fora

- **Planilha, preços e Mercado com dados.** A fonte de exemplo não tem planilha, preços de referência nem municípios: essas tabelas foram ajustadas pela regra e pela conta dos pisos, sem print com linhas.
- **Camadas do CSS.** O conserto foi na regra que colidia. Pôr o nosso StyleX numa camada própria evitaria a próxima colisão, mas muda o `vite.config.ts` e a ordem de todos os `xstyle`.

## Testes

- **Backend**: `test_id_com_caractere_invalido_nao_derruba`, nas 21 rotas com `{id_publico:path}`.
- **Front**: `CabecalhoPagina` e `BarraFiltros`; o login sem menu e as outras páginas com ele (`App.test.tsx`); a ordem da prévia; a faixa de prazos ao registrar e desfazer resultado.
- **E2E**: `/entrar` sem menu e, depois de entrar, o Hoje com ele; foco visível no login; a primeira coluna das tabelas na linha do título; a triagem da prévia sem rolar em 1366×768. Os prints do menu foram regerados (o selo do rodapé mudou de lugar).

## Seletor de tema

O sistema seguia só o tema do computador e não havia onde trocar. O rodapé do menu ganhou um seletor com três opções (automático, claro e escuro). A escolha fica no armazenamento local do navegador (`radar.tema`), não na conta: vale por aparelho. O `App` passa o modo ao `Theme` do Astryx e o expõe por `TemaContext`; o painel da marca do login usa `useEscuro`, que respeita a escolha e, no automático, o sistema (antes lia só a consulta de mídia e ficaria claro com o tema escuro escolhido à mão). O login não mostra o seletor.

Na mesma passada: o selo "novo" ganhou cor própria (era o mesmo azul das linhas de serviço), "Edital alterado" virou "alterado" no quadro, como na fila e na tabela, e o filtro "Só os que ainda não viraram edital" do Vai sair virou "Ainda sem edital", para a barra caber numa linha.

