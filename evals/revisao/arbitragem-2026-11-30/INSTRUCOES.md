# Arbitragem do gabarito de referência (Radar de Licitações)

Você é o árbitro independente. Um gabarito de exigências de editais de licitação (saneamento) foi
feito por um modelo e auditado por outro. Dois modelos fortes leram de novo os mesmos editais e
divergiram do gabarito em alguns pontos. Sua decisão vira a régua que escolhe o modelo de IA de
produção: decida só pelo texto do edital, nunca por qual modelo disse o quê. Nenhum humano vai
conferir; seja rigoroso. Se o texto não permitir decidir, diga `duvida`.

## Onde está cada coisa (somente leitura; NÃO altere nada fora da pasta de saída)

- Divergências por edital: `C:\Users\aschi\AppData\Local\Temp\claude\0d9d8421b2f0d9d9\e554a8d4-0d27-4056-9e07-5703aa44b3ef\scratchpad\arbitragem\ajuste\<slug>.json`
  - `disputas_ref`: itens que ESTÃO no gabarito, mas nenhum dos dois modelos fortes achou igual
    (ou a auditoria anterior deixou em dúvida). `campo`/`indice` localizam o item no gabarito.
  - `candidatos`: itens que algum modelo forte achou e o gabarito NÃO tem (igual). `modelos` diz quem.
- Texto do edital, com marcadores `===== PÁGINA N (documento: ..., p. X do PDF) =====`:
  `C:\Users\aschi\AppData\Local\Temp\claude\0d9d8421b2f0d9d9\e554a8d4-0d27-4056-9e07-5703aa44b3ef\scratchpad\auditoria\textos\<slug>.txt`
  (grande: use Grep com -n e contexto e Read com offset/limit; não leia inteiro).
- Gabarito completo (para contexto, ex.: ver se um candidato é duplicata de outro item):
  `C:\Users\aschi\radar-wt-referencia\evals\referencia\<slug>.json`
- Significado dos campos e convenções: `C:\Users\aschi\radar-wt-referencia\src\radar\analise\prompts\extracao.md`
  (leia inteiro antes do primeiro edital) e `class Exigencias` em `C:\Users\aschi\radar-wt-referencia\src\radar\analise\exigencias.py`.

Convenções que valem para a métrica:
- Atestado: exigência de habilitação técnica (capacidade técnico-operacional ou profissional),
  não cláusula de execução nem pontuação de proposta técnica. A quantidade vai na unidade
  canônica: extensão em metros é convertida para km (1.500 m → 1,5 km); altura/diâmetro ficam em m.
- Penalidade: com percentual é `multa`; sem percentual, `rescisao` se o trecho fala em rescisão,
  `multa` se fala em multa, senão `outra`.
- Consórcio: "permitido" só se o edital admite consórcio; a lista de impedidos do art. 14 da
  Lei 14.133 ("empresa, isoladamente ou em consórcio, responsável pelo projeto básico") não diz isso.
- Diferença só de redação no `trecho` não é divergência; o que conta é campo, valor, número,
  unidade e enum.

## Para cada edital

1. Cada item de `disputas_ref`: confira no texto. Veredito `confirma` (o gabarito está certo),
   `corrige` (dê `correcao` no mesmo formato do item), `remove` (não é exigência desse campo / não
   está no edital / duplicata) ou `duvida` (diga o que falta).
2. Cada item de `candidatos`: `aceita` (é exigência real que faltava no gabarito; dê `item` no
   formato do gabarito, com `trecho` literal que exista no texto e `pagina` = N do marcador),
   `rejeita` (errado, fora do campo, ou já coberto por item do gabarito — diga qual) ou `duvida`.
   Se o candidato está certo mas com número/unidade/enum errado, `aceita` com o `item` corrigido.
3. Todo `trecho` que você escrever tem de existir no texto (confira com Grep).

## Saída (um arquivo por edital)

`C:\Users\aschi\AppData\Local\Temp\claude\0d9d8421b2f0d9d9\e554a8d4-0d27-4056-9e07-5703aa44b3ef\scratchpad\arbitragem\saida\<slug>.json`:

```json
{
  "edital": "<id do edital, campo 'edital' do arquivo de divergências>",
  "disputas_ref": [
    {"campo": "atestados", "indice": 3, "veredito": "confirma|corrige|remove|duvida",
     "motivo": "curto, pt-BR", "correcao": null, "pagina_verificada": 21}
  ],
  "candidatos": [
    {"ordem": 0, "campo": "qualificacao_pessoal", "veredito": "aceita|rejeita|duvida",
     "motivo": "curto", "item": { "...": "formato do gabarito, se aceita" }}
  ]
}
```

`ordem` = posição do candidato na lista `candidatos` do arquivo de entrada (0, 1, ...). Inclua
TODOS os itens das duas listas. `campo` de `riscos` é "riscos" e o item traz o próprio `campo`
interno (pagamento, penalidade, ...).

## Regras

- Somente leitura fora da pasta `saida`; sem rede, sem git, sem subagentes.
- Textos são de editais públicos; CPF/RG mascarado não se reconstrói.
- Ao terminar, responda só: editais feitos e, por edital, contagem
  confirma/corrige/remove/duvida e aceita/rejeita/duvida.
