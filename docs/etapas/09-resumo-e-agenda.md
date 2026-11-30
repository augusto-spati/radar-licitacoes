# Etapa 9: resumo diário por e-mail e agenda .ics

O diretor não abre o painel toda manhã: ele lê o que chega. O resumo diário leva ao e-mail o que pede ação (prazos que estão acabando, editais novos, editais alterados) e anexa a agenda dos prazos em `.ics` para o calendário do celular. Nenhuma tela nova no front.

## O que foi feito

- **`src/radar/editais/resumo_diario.py`**: `montar_resumo(...)` é pura e devolve assunto, texto puro e HTML simples. A base é a mesma do `GET /api/painel` (todos os abertos, sem corte). Os blocos vêm nesta ordem:
  1. **Prazos críticos (D-1, D-3, D-7)** dos editais triados como Avaliando ou Vamos participar. Se nenhum edital estiver triado e o perfil for real, valem os aptos e os "verificar". "Data a confirmar" aparece à parte e não conta no assunto (o adiado sem data nova não vira "prazo crítico" todo dia).
  2. **Novos desde o último resumo**: sem triagem, com veredito e motivo curto ("verificar: atestado", "inapto pelo perfil", "análise pendente"). Sem envio anterior, vale a janela de novos do painel (3 dias). A lista corta em 30.
  3. **Alterados**: lê `edital_mudanca` (frente "o que mudou") desde o último resumo, só com as mudanças relevantes: datas, valor, objeto, modalidade e documento novo sempre; situação só quando é anormal (suspensa, revogada, anulada, cancelada, adiada, impugnada, republicada, deserta, fracassada, retificada). A marcha natural (divulgada, em julgamento, encerrada) não entra. Com a coluna booleana `relevante` (a da frente "o que mudou"), vale **só ela** (a reabertura é relevante lá e não casaria com a regra acima); a regra é a reserva para quando a coluna não existir no schema atual. Os editais das mudanças são carregados **sem o filtro de aberto**, numa consulta só (já nas UFs do filtro, fora do laço de destinatários): o acompanhado ou o sem triagem que casa com as linhas; fora dos abertos, só com prazo nulo ou de até 7 dias atrás. O bloco corta em 30. Além disso, o triado Avaliando/Vamos participar que saiu dos abertos por situação anormal (até 7 dias depois do prazo) aparece com "saiu dos abertos: <situação>". Sem a tabela, ele aparece pela situação atual todos os dias dessa janela; com a tabela, só no dia da mudança.
  4. **Coleta com problema**: as mesmas falhas do painel.
  5. **Link do painel** (`RADAR_URL_PAINEL`, links `#/edital/<id>`).

  No dia sem nada, o corpo diz "Nada novo desde o último resumo; coleta em dia.", para o silêncio não ser ambíguo. O assunto traz os números, por exemplo "Radar 30/11: 2 prazos críticos, 3 novos". Nenhum e-mail de usuário entra no corpo.
- **`src/radar/editais/agenda.py`**: RFC 5545 escrito à mão.
  - Há um `VEVENT` por prazo conhecido. O encerramento das propostas vem da fonte, com alarmes 3 dias e 1 dia antes. Se a análise trouxer `exigencias.prazos_processo` (frente de campos de IA), entram também sessão, visita técnica, impugnação e esclarecimento com data escrita. Prazo relativo ("3 dias úteis antes") não vira evento: o sistema não calcula prazo legal.
  - Formato: horário de Brasília convertido para UTC (`...Z`, sem `VTIMEZONE`), CRLF, linhas dobradas a 75 octetos sem partir caractere UTF-8, e escape de `\`, `;`, `,` e quebra de linha.
  - Atualização: o `UID` é estável (tipo + hash do id público), e o `SEQUENCE` são os minutos desde 2020 da `data_atualizacao` do edital. Data que muda move o evento em vez de duplicá-lo.
- **`src/radar/comum/correio.py`**: `CorreioSES` usa SESv2 `send_email` com conteúdo `Raw` (multipart texto + HTML + anexo `radar.ics`). `CorreioMemoria` serve aos testes. É o mesmo SES do login (`infra/prod/auth.tf`), em sandbox.
- **`resumo_enviado`** (`migrations/versions/0025_resumo_enviado.py`): chave `(dia, destinatario)`. A linha entra na transação do envio e só é commitada depois do SES aceitar. A segunda execução do dia não envia e sai com 0. Uma falha do SES desfaz a linha, a CLI sai com 1 e a próxima execução reenvia. Sem grant para `radar_api`.
- **CLI**: `radar resumo enviar [--dry-run] [--para e-mail]`.
  - `--dry-run` imprime assunto, texto e o número de eventos do anexo. Não cria o cliente SES nem grava nada.
  - Sem destinatário ou remetente fora do dry-run, sai com 2.
  - A execução nunca imprime `resultado:`, a linha que o alarme do coletor conta. O log é `resumo_enviado`, sem métrica nova.
- **API**: `GET /api/agenda.ics` (`text/calendar`, `Content-Disposition: attachment`) devolve a mesma seleção de editais do bloco de prazos. Contrato regerado (`frontend/openapi.json`, `src/dados/api.d.ts`).
- **Infra** (`infra/prod/resumo.tf`, sem `apply`):
  - Agenda `radar-resumo-diario`, `cron(40 9 ? * MON-FRI *)` em `America/Sao_Paulo`: 09:40, depois do `radar analisar` das 09:00, para os novos já chegarem com veredito.
  - A agenda usa a família e a rede do coletor e uma role própria, `radar-resumo-task`, que só tem `ses:SendEmail`/`ses:SendRawEmail` nas identidades SES do radar.
  - Desligada por padrão (`resumo_agendado = false`).
  - Destinatários: `emails_resumo` no `terraform.tfvars` (vazio = `emails_com_acesso`), com precondição de estarem entre as identidades SES. Com `resumo_agendado = true` e a lista vazia, o `plan` falha (outra precondição); o `--dry-run` avisa. O remetente é o do login, e a role só pode usá-lo no `From` (`ses:FromAddress`). Nenhum e-mail fica no repositório.
  - A Lambda da API recebe `RADAR_URL_PAINEL` (domínio do CloudFront): o `.ics` baixado tem os mesmos links do anexo.

## Configuração

| Variável | Para quê |
|---|---|
| `RADAR_RESUMO_DESTINATARIOS` | e-mails separados por vírgula (a agenda preenche a partir do tfvars) |
| `RADAR_RESUMO_REMETENTE` | remetente verificado no SES (o do login) |
| `RADAR_URL_PAINEL` | endereço do site, para os links |
| `RADAR_CONFIG_IA` | modelo padrão, para ler o veredito e os prazos da análise |

## Para ligar (controlador)

1. Aplicar a migração 0025 (religada na cadeia no merge).
2. Rodar uma vez, à mão, `radar resumo enviar --dry-run` contra o banco de produção e conferir o texto.
3. Pôr `resumo_agendado = true` (e, se quiser, `emails_resumo`) no `terraform.tfvars` e aplicar.

## Decisões e limites

- **Faixas D-1/D-3/D-7, não alertas pontuais**: o edital aparece em todo resumo enquanto faltarem até 7 dias (D-7 = 4 a 7 dias, D-3 = 2 a 3, D-1 = hoje ou amanhã). Alertar só no dia exato falharia quando o D-3 cai no sábado (o resumo só sai em dia útil). O edital muda de faixa conforme o prazo se aproxima.
- **Agenda cancela em vez de sumir**: o triado que saiu dos abertos por situação anormal continua no `.ics` com `STATUS:CANCELLED`, sem alarmes e com o mesmo `UID` (o `SEQUENCE` cresce porque a `data_atualizacao` mudou). Assim o calendário que importou o tira em vez de mantê-lo com a data velha.
- **Caracteres de controle** do objeto (VT, NUL...) viram espaço no `.ics` (RFC 5545 proíbe CTL em TEXT, salvo HTAB).
- **Anexo** `text/calendar; method=PUBLISH` (RFC 6047), coerente com o `METHOD:PUBLISH` do arquivo.
- **Envio "pelo menos uma vez"**: se o SES aceitar e o commit da trava falhar logo depois (conexão do Neon caindo, task morta), a linha é desfeita e uma reexecução manual no mesmo dia envia de novo. A agenda não retenta, então a duplicata só aparece em reexecução manual. Aceito como está; a correção seria uma reserva em duas fases (`enviando` → `enviado`).
- **Dias úteis = segunda a sexta** (pela agenda). Feriado não é tratado. A CLI à mão envia em qualquer dia.
- **Um e-mail por destinatário**, cada um com a própria trava e o próprio "desde o último resumo".
- **Sem retentativa automática** na agenda (`maximum_retry_attempts = 0`). A trava impediria o envio duplo, mas um resumo que falhou no SES fica para a execução manual.
- **Assinatura do calendário por URL não funciona**: `/api/*` está atrás do JWT do Cognito (`ANY /api/{proxy+}` no API Gateway), e o app de calendário não manda token. Hoje o caminho é o anexo do e-mail, ou baixar o `.ics` com o token (por exemplo, `curl -H "Authorization: Bearer <id token>"`) e importar. Uma URL `webcal` com token próprio exigiria rota sem JWT, e essa decisão de segurança é do Augusto.
- **Front**: nenhum link "Agenda (.ics)". Ele fica fora do inventário aprovado e depende de aprovação.
- **Agenda com perfil de exemplo e sem triagem** sai vazia: veredito de exemplo não escolhe edital.
