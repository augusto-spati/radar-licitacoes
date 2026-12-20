# Etapa 10: UI nova, fase 1 (só front)

O painel antigo não respondia "o que faço agora?": quatro contadores, três botões de prioridade de largura inteira e cinco seções, três delas vazias ou fechadas. A lista repetia os mesmos cartões e o detalhe empilhava dez seções numa coluna, com o veredito no fim. Usávamos 35 dos 174 componentes do Astryx. Esta etapa troca a moldura e as telas principais usando só a API que já existia. O desenho aprovado e a divisão em fases estão em `docs/superpowers/specs/2026-12-20-ui-nova-design.md`.

## O que foi feito

- **Astryx 0.7.30** (era 0.7.17), com o codemod do `astryx upgrade`.
- **Moldura** (`src/componentes/Shell.tsx`): o `TopNav` deu lugar ao `SideNav`, ainda gerado de `rotas`. No topo ficam "Hoje" e "Editais"; a seção "Prospecção" junta "Vai sair", "Contratos a vencer", "Mercado" e "Diários oficiais" (que entrou no menu). Com um edital aberto, "Editais" fica marcado. As nove rotas e as URLs não mudaram.
- **Hoje** (`/`, `src/paginas/Painel.tsx`): faixa de contadores numa linha, com os mesmos destinos de antes; fila em linhas (`FilaEditais`) com a prévia ao lado (`PreviaEdital`): fatos do edital, resumo da análise com documento e página, a frase do histórico do órgão e a triagem. A fila tem três abas: "Decidir" (as seções `decidir` e `mais_adiante`), "Acompanhando" (`reta_final` e `acompanhando`) e "Talvez", que só carrega ao abrir. Atalhos no desktop: J e K andam, P, A e N triam o edital marcado, com o mesmo aviso e o mesmo "Desfazer" dos botões (`useMudarTriagem`, `useAtalhosTriagem`). Abaixo de 1024 px a prévia some e a linha abre o edital.
- **Editais** (`/editais`): a tabela é a única apresentação. Abas de recorte ("Abertos", "Novos", "Encerram em 7 dias", "Aptos", "Descartados") gravam os mesmos parâmetros de URL de antes; um recorte que não é aba (o de um contador do Hoje) aparece em texto com "Mostrar todos". A tabela ganhou marca de prazo por linha, seleção com triagem em lote e paginação de 25 no navegador; o objeto virou o link principal, com órgão, local e fonte abaixo.
- **Edital** (`/edital/:id`): o título é o objeto, não o órgão, que foi para a trilha de volta. Faixa de fatos com o corte provável (valor estimado menos o desconto mediano de quem vence no órgão, `corteProvavel`). Abas "Análise", "Preços e concorrência", "Planilha" e "Impugnação", com a aba na URL (`?aba=`); preços, planilha e pontos contestáveis só carregam quando a aba abre. Triagem, prazos e dados do edital ficam numa coluna ao lado. "O que mudou" só aparece quando há mudança.
- **Prospecção**: as quatro páginas continuam rotas separadas e ganharam um cabeçalho de abas comum (`AbasProspeccao`).
- **Prioridade dos critérios**: os três botões viraram o seletor "Ordem" (`OrdemCriterios`), na fila e na tabela. A API é a mesma.
- **Saíram** `CartaoEdital`, `SecaoPainel` e `PrioridadeCriterios`. Entraram `AbasProspeccao`, `FatosEdital`, `FilaEditais`, `OrdemCriterios`, `PreviaEdital` e `SeloAderencia`.

## Trocas

- **Linhas no lugar de cartões.** Cabem mais editais na tela e a triagem deixa de ocupar mais espaço que o conteúdo. O custo: no celular a decisão saiu do cartão e passou a exigir abrir o edital. Por isso, abaixo de 1024 px a triagem do edital fica antes das abas, e não no fim da página.
- **Abas no lugar da página longa.** O veredito fica no topo e seção vazia não ocupa a tela. O custo: preços, planilha e impugnação ficam a um clique, e o `Ctrl+F` não acha o que está em outra aba.
- **Filtros como estavam, não `PowerSearch`.** O desenho previa a busca por tokens do Astryx. Ela oferece operadores ("não é", "contém") que a API não tem: os filtros da lista são aplicados no servidor, antes do corte, e só aceitam igualdade. Usar o componente prometeria filtros que não funcionam.
- **Alvo de toque do seletor "Ordem".** O `Selector` do Astryx não aceita `xstyle`, então a caixa dele fica em 36 px; o alvo de 44 px vem da faixa de toque do próprio Astryx. Os botões de triagem continuam com 44 px na caixa.
- **O título `h1` das páginas de prospecção** continua o nome de cada página; o desenho previa "Prospecção" em todas, mas o nome próprio orienta melhor quem chega por link.

## O que a revisão da branch mudou

Uma revisão independente, antes do PR, apontou seis problemas de uso, todos corrigidos:

- **Tecla segurada.** O `keydown` repetido triava a fila inteira; os atalhos de triagem agora ignoram a repetição.
- **Prévia fora da tela.** A prévia fica fixa durante a rolagem e J/K trazem a linha marcada para a tela.
- **Lote sem volta.** O aviso do lote ganhou "Desfazer", que devolve cada edital ao estado anterior, e a barra ganhou "Sem triagem".
- **Rajada da API.** O lote grava em sequência e, acima de 10 editais, em ritmo (o stage aceita rajadas de 10 e 5 pedidos por segundo). Os que falham continuam selecionados.
- **Volta do edital.** A página da tabela (`?pagina=`) e a aba da fila do Hoje (`?fila=`) foram para a URL.
- **Triagem no celular.** Subiu para antes das abas do edital.

Ficaram como estão, por escolha: a contagem das abas da fila só muda na próxima carga; "Talvez" busca de novo a cada abertura; a seção "Não vamos" recente saiu do Hoje (os descartados estão na aba "Descartados" da lista).
## O que ficou para a fase 2

Pedem API nova, cada um com plano próprio: Acompanhamento (etapas "Proposta enviada" e "Resultado", checklist de documentos), Perfil da empresa, Saúde das coletas, "ver depois", anotações, "a análise está errada", visões salvas pelo usuário e paleta de comandos. O e-mail da manhã e a agenda dos prazos já existem desde a etapa 9 (`radar resumo enviar`, `GET /api/agenda.ics`); falta ligá-los à tela.

## Testes

- **Unidade** (`npm test`): a tela Hoje (contadores, abas da fila, marcação, prévia, atalhos, "Não vamos" passando a marcação adiante), a lista (abas e URL, recorte fora das abas, seleção em lote com falha parcial, paginação, ordenação e CSV), o edital (objeto no título, trilha sem `aba`, abas e carga sob demanda) e os componentes novos. A lista fechada de componentes e a de rotas foram atualizadas.
- **E2E** (`frontend/e2e/`): moldura e menu, Hoje e contadores, navegação lista → edital → trilha de volta com o filtro, abas da prospecção, triagem pela prévia e por atalho, triagem em lote e aba "Descartados", contadores batendo com a lista depois de triar, ordem valendo na lista depois de navegar, largura em 390 px e botões de triagem com 44 x 44 px no edital, com toque emulado. Screenshots do shell regerados no container Linux do CI.
