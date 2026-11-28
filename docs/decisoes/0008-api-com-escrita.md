# 0008. API com escrita: triagem pela API, com papel próprio e identidade do token

## Contexto
O desenho da etapa 02 (`docs/superpowers/specs/2026-11-26-etapa-02-design.md`) deixou a API só leitura. Na etapa 8b o Augusto passa a triar os editais no painel ("Avaliando", "Vamos participar", "Não vamos"), do celular inclusive. A triagem precisa ser gravada de onde ele está olhando, e cada gravação precisa dizer quem decidiu. Esta decisão revoga o "API só leitura" da etapa 02.

## Opções
- **Escrita pela API, com papel de banco próprio e identidade tirada do token.**
- Escrita só pela CLI (`radar triar ...`), com a API seguindo só leitura.
- Um serviço separado (outra Lambda e outra rota) só para escrita.

## Escolha
A API ganha `PUT` e `DELETE /api/triagem/{id_publico}`. Quem grava vem só das claims (`sub` e `email`) do JWT que o API Gateway já validou (`requestContext.authorizer.jwt.claims`), nunca de cabeçalho ou de corpo enviado pelo cliente. A API roda como o papel `radar_api`, que só lê as tabelas que a API usa e só escreve em `triagem`. A resposta mostra só a parte do e-mail antes do `@`, e o log da triagem leva o `sub`, não o e-mail. No `radar api` local (127.0.0.1) a identidade é fixa (`local`).

## Trade-off
É a primeira superfície de escrita exposta na internet. Ela fica contida por quatro coisas: o autorizador JWT no API Gateway; `RADAR_EXIGIR_IDENTIDADE=true` na Lambda, que dá 401 a escrita sem claims mesmo se o autorizador for desligado por engano e ignora a identidade fixa (defesa em profundidade: a Lambda nunca passa identidade fixa, então sem claims já seria 401 de qualquer jeito); o papel `radar_api`, que só escreve em `triagem` (e em `preferencia_usuario`, na 08c), então uma falha na API não apaga editais, análises nem preços; e o limite de 10 de rajada e 5 por segundo do API Gateway. A CLI sozinha seria mais segura, mas não serve para triar do celular. Um serviço separado isolaria melhor, mas duplicaria deploy, autorizador e conexão com o banco por causa de duas rotas.
