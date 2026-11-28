# Vídeo 8: o painel ("o que eu preciso decidir hoje?")

Roteiro em tópicos. Material de apoio: `docs/etapas/08-painel.md`.

## Gancho (30 s)

- Pergunta: "Tenho 30 editais abertos. Qual eu preciso decidir hoje?"
- Promessa: mostrar a tela que responde, e as armadilhas de data, de "novo" e de aderência que quase a deixaram mentir.

## Por que 20 dias (2 min)

- Lei 14.133, art. 55: obra tem de 10 a 60 dias úteis até a proposta; atestado, CAT, garantia e visita técnica levam semanas.
- Decidir com 7 dias é tarde. Decidir = sem triagem e encerra em até 20 dias, contados em dias de calendário de Brasília (23:59 do 20º dia entra, 00:00 do 21º não).
- Contador e Lista filtrada usam a mesma consulta: dão o mesmo número.

## O selo "novo" sem carimbo de visita (3 min)

- Ideia ingênua: "novos desde a sua última visita". Quebra com dois usuários e dois aparelhos.
- Solução: `primeiro_visto_em`, gravado só na inserção; o upsert não o toca. Mostrar o teste.
- Backfill com data-sentinela: o que já existia antes da migração não vira "novo".

## Perfil de exemplo sem aderência falsa (2 min)

- O repositório é público: o perfil é de exemplo. Mostrar um selo "apto" nele seria inventar.
- Sem perfil real, o Painel diz "Aderência indisponível" uma vez, não esconde inapto de Decidir e o contador não filtra por veredito.

## A faixa que só aparece quando algo falhou (2 min)

- Fonte parada há mais de 36 h, nunca rodou ou última leitura em falha. Fonte fresca não aparece: aviso permanente vira paisagem.
- A API não devolve o texto cru do erro (pode ter URL e detalhe interno).

## A tela (2 min)

- Abrir `/`: contadores que levam à Lista filtrada, Decidir, Mais adiante recolhido.
- Abrir o link antigo `#/?linha=redes` e ver a Lista com o filtro. No celular, cabe em 390 px.

## Fechamento (30 s)

- Próximo: a triagem compartilhada (abaixo, 08b) e a prioridade configurável (08c).

# Triagem (08b)

## Gancho (30 s)

- Pergunta: "Um toque errado esconde um edital dos dois sócios?"
- Promessa: a primeira escrita da API, quem pode fazê-la e como desfazer.

## A primeira escrita da API e a decisão 0008 (3 min)

- Até aqui a API só lia. `PUT` e `DELETE /api/triagem` mudam o estado compartilhado.
- `docs/decisoes/0008-api-com-escrita.md`: o que muda com escrita (identidade, papel, gravação curta com `commit` na mesma requisição por causa do Neon).

## Papel `radar_api` (3 min)

- Mostrar com `SET ROLE radar_api` num banco local: `SELECT` em `edital` funciona, `INSERT` em `edital` dá "permission denied".
- A migração cria só o grupo NOLOGIN; o login e a senha ficam fora do repositório.

## Identidade do token e o 401 (2 min)

- A identidade vem das claims do JWT validado pelo API Gateway, nunca de cabeçalho. Mostrar a escrita sem claims devolvendo 401.
- A API devolve só a parte antes do `@`.

## Desfazer e resposta fora de ordem (3 min)

- Toque em "Não vamos": o cartão some na hora, o aviso oferece "Desfazer" por 10 s.
- Dois toques rápidos com respostas fora de ordem: a resposta velha é descartada, vale o último toque. Mostrar o teste.
- API falha ou 429: o cartão volta e o aviso diz o que houve.

## Fechamento (30 s)

- Os contadores batem com a Lista filtrada depois de triar. Próximo: prioridade configurável (08c).

# Prioridade (08c)

## Gancho (30 s)

- Pergunta: "O prazo desempatava tudo; e se hoje o que importa é onde fica o edital?"
- Promessa: cada usuário escolhe a ordem dos critérios, e a API continua sem aceitar texto como SQL.

## Faixas, não valores exatos (3 min)

- Prazo em até 7 dias, até 20, depois; Valor cabe ou não; Local é a UF da sede ou outra. Com valor exato, o primeiro critério sempre decidiria sozinho.
- Desempate final: prazo exato, `fonte`, `id_na_fonte`. Mostrar o Painel antes e depois de pôr Local em primeiro.

## `ORDER BY` de lista fechada e o 422 (3 min)

- `ordem=` só aceita os quatro nomes; o texto nunca vira SQL, as expressões vêm de um dicionário. Mostrar `ordem=prazo&ordem=prazo` dando 422.
- A ordem vale antes do `LIMIT`: o edital que a prioridade põe em primeiro está na resposta.

## Toque otimista com resposta fora de ordem (3 min)

- Dois toques rápidos (Valor e logo Local) com os `PUT` respondendo trocados: vale o último toque. Mostrar o teste de `usePrioridade`.
- Falha: a ordem volta e o aviso explica.

## Casos compartilhados (2 min)

- O `fonteExemplo` e o back leem o mesmo arquivo de casos: o site de exemplo ordena como a API. Mostrar o e2e `prioridade.spec.ts`.

## Fechamento (30 s)

- A preferência é por `sub`, guardada em `preferencia_usuario`. Próximo: deploy da 08c (0017 antes do merge).
