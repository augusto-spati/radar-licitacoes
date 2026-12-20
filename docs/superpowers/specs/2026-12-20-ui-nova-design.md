# UI nova do Radar FR

Aprovada pelo Augusto em 2026-12-20 ("gostei de todas"), a partir do canvas
https://claude.ai/artifact/VKu99q825XAA95ZD5EGA8n (9 quadros). Este documento fixa o que
o canvas mostra e divide a entrega.

## Por que mudar

- O Painel tem 4 contadores, 3 botões de prioridade e 5 seções, 3 delas vazias ou fechadas.
  Não responde "o que faço agora?".
- Painel e Editais repetem os mesmos cartões.
- O detalhe empilha 10 seções numa coluna de 1000 px; o veredito fica no fim e seção vazia
  ocupa metade da página. O título é o órgão, não o objeto.
- Cada cartão carrega 3 botões de 44 px.
- O menu do topo dá o mesmo peso a Editais e a Contratos, Mercado e Vai sair.
- Usamos 35 dos 174 componentes do Astryx 0.7.17.

## Telas aprovadas

| # | Tela | Resumo |
|---|---|---|
| 1 | Hoje (`/`) | Faixa de contadores, fila à esquerda, prévia e decisão à direita, atalhos de teclado |
| 2 | Editais (`/editais`) | Tabela densa, visões em abas, busca por filtros, ação em lote, paginação |
| 3 | Edital (`/edital/:id`) | Objeto no título, decisão no cabeçalho, faixa de fatos, abas, coluna lateral |
| 4 | Acompanhamento | Quadro por etapa, prazos da semana |
| 5 | Prospecção | Vai sair, Contratos a vencer, Mercado e Diários ligados por abas |
| 6 | Perfil da empresa | O que falta informar e quantos editais cada dado destrava |
| 7 | Saúde das coletas | Situação por fonte |
| 8 | Hoje no celular | Fila com decisão no cartão, navegação do AppShell |

Moldura: menu lateral (`SideNav`) com "Hoje", "Editais" e a seção "Prospecção".

## Divisão da entrega

**Fase 1, só front (a API de hoje basta):** moldura lateral, telas 1, 2, 3, 5 e 8.
Plano: `docs/superpowers/plans/2026-12-20-ui-nova-fase1.md`.

**Fase 2, cada item com plano próprio porque pede API nova:**
- Acompanhamento: etapas "Proposta enviada" e "Resultado", checklist de documentos.
- Perfil da empresa: ler e gravar o perfil (hoje é um arquivo privado no S3).
- Saúde das coletas: situação por fonte (hoje só no CloudWatch).
- "Ver depois", anotações, "a análise está errada", "pôr na agenda", lista de documentos lidos.
- Visões salvas pelo usuário e paleta de comandos (Ctrl K).
- E-mail da manhã.

## Decisões da fase 1

- **Nada some.** O que o Painel mostra hoje continua acessível: "Reta final" e "Acompanhando"
  viram a aba "Acompanhando" da fila; "Não vamos" vira a visão "Descartados" de Editais;
  "Talvez interesse" vira aba da fila.
- **URLs não mudam.** As nove rotas ficam; `/diarios` entra no menu. As quatro páginas de
  prospecção continuam rotas separadas, ligadas por um cabeçalho de abas comum.
- **Prioridade dos critérios** continua existindo (API `preferencias`), mas vira um seletor
  "Ordem" na barra da fila e da tabela, no lugar dos três botões de largura inteira.
- **Cartões saem.** Hoje e Editais passam a ser linhas (`List`, `Table`); `CartaoEdital`,
  `SecaoPainel` e `ContadorPainel` são removidos.
- **Sem dado, sem bloco.** Aba do Edital sem conteúdo mostra um `EmptyState` de uma linha;
  nenhuma seção vazia fica empilhada na página.
- **Astryx 0.7.30** antes de tudo (hoje 0.7.17), porque a documentação lida é dessa versão.
- **Contrato do front:** a fase 1 muda arquivos guardados (`Shell.tsx`, `package.json`,
  `package-lock.json`, `CLAUDE.md` do front, `rotas.test.ts`, `componentes.test.ts`,
  `dependencias.test.ts` se preciso, `e2e/`). Os commits que os tocam levam
  `Contrato-Front: aprovado`, com a confirmação do Augusto.

## Fora do escopo

Gráficos, tema próprio, modo escuro dedicado, mudanças na API.
