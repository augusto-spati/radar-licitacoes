# Revisão cruzada dos gabaritos (2026-11-27)

Os 12 gabaritos eram rascunho por busca de palavras-chave. Passaram por três leituras, todas do
Claude (Opus), sem usar o modelo avaliado (Amazon Nova Lite) nem nenhuma API de IA:

1. **Rascunho** (já existente).
2. **Leitura cega:** 4 agentes leram 3 editais cada, inteiros, sem ver o rascunho.
3. **Juiz adversarial:** 4 agentes novos, com os editais embaralhados. Decidiram cada divergência
   no texto, tentaram derrubar o que as duas leituras concordavam e procuraram o que ambas
   deixaram passar.

Continuam `conferido: false`: só a conferência humana vale para a métrica. Cada arquivo
`<slug>.md` desta pasta mostra o que mudou em relação ao rascunho (página e trecho) e o que
fica para o Augusto decidir.

## O que a revisão achou

- O rascunho deixava passar exigência fora da seção de habilitação: garantia contratual (119),
  garantia de proposta (017), certidões de falência e municipais, visita técnica (335), prazos de
  entrega e declarações. Também tinha um trecho errado: o de registro no conselho do 984 citava a CAT.
- O 677 estava sem texto: o edital vinha num ZIP com o nome "Pregão Eletrônico nº 034.2026 ...",
  sem a palavra "edital". A seleção de pacotes passou a reconhecer o nome da modalidade, e o
  gabarito foi feito do zero sobre as 74 páginas.
- Anexo citado e não publicado (FORA DO TEXTO): o TR do 124 e do 984 e o quadro de quantitativos
  do 119. O gabarito cobre só o texto que a IA recebe.

## Critérios gerais (decididos na revisão; confirmar)

1. `prazo_execucao` = prazo de execução ou de entrega do objeto, nunca a vigência do contrato ou
   da ata. Registro de preços sem prazo de entrega → null. Resolvido em 2026-11-28 (ver abaixo).
2. Atestado: quantidade só quando o número está escrito. "50% da execução pretendida" fica null,
   com o número derivado na observação.
3. Capital social ou patrimônio líquido alternativos → os dois campos preenchidos.
4. CAT do responsável técnico sem quantidade → atestado com quantidade null.
5. `declaracao_menor` entra quando exigida em qualquer etapa, inclusive como declaração no sistema.
6. Inscrição no CNPJ e o que não tem categoria → `outro`.
7. Anexo não publicado → nada inventado; observação "FORA DO TEXTO".
8. ME/EPP misto (itens ampla, cota e exclusivos; caso do 017) → `cota`. Resolvido em 2026-11-28
   (ver abaixo).

## Critérios 1 e 8 resolvidos (2026-11-28; confirmar)

Os dois tocavam a definição dos campos no prompt. O prompt (`src/radar/analise/prompts/extracao.md`,
regras 7 e 8) passou a dizer o mesmo que esta seção. Nenhum valor de gabarito mudou: os 12 já
seguiam as duas regras; mudou a junção do pipeline para ME/EPP (abaixo).

### Critério 1: prazo de execução

**Regra.** `prazo_execucao_dias` é o prazo para executar a obra ou o serviço, ou para entregar o
bem. Não é a vigência do contrato nem da ata.

**Base legal.** A Lei 14.133/2021 separa as duas coisas. A vigência é a "duração dos contratos"
(art. 105), de até 5 anos nos contínuos (art. 106), e no contrato por escopo é "automaticamente
prorrogado quando seu objeto não for concluído no período firmado" (art. 111): a vigência vem
depois da execução, não é ela. Os prazos do objeto são cláusula própria do contrato: "os prazos de
início das etapas de execução, conclusão, entrega, observação e recebimento definitivo" (art. 92,
VII). O "prazo do contrato" do termo de referência (art. 6º, XXIII, a) é vigência.

**Casos.**
- Só vigência → null (284: vigência de 12 meses e início em 48 h).
- Vigência e execução ditas juntas ("o prazo de vigência do contrato assim como da execução dos
  serviços será de 12 meses", 984) → conta: o texto diz que a execução tem esse prazo.
- Execução em meses → `meses × 30` (o pipeline faz o mesmo em `_prazo_em_dias`): 10 meses = 300
  (119, 118), 6 meses = 180 (249), 12 meses = 360 (335, 984).
- Fornecimento: o prazo de entrega conta (076, 15 dias). Registro de preços e entrega parcelada:
  o prazo de entrega de cada pedido (078, 080: 30 dias; 017: 15 dias). Sem prazo de entrega no
  texto → null (124).
- Prazo para começar (ordem de serviço, "48 horas para início"), assinar, pagar, recebimento
  definitivo ou garantia do objeto: não é prazo de execução. Prazo em horas não entra.
- Etapas com prazo próprio e sem prazo total escrito → null, com os prazos na observação (não
  somar; mesmo espírito do critério 2). Com total escrito, vale o total. Nenhum dos 12 tem esse
  caso.
- Prazos diferentes para o mesmo objeto (edital × TR × minuta) → o maior, com conflito (é o que a
  junção faz).
- Prazo total escrito e prazo por demanda no mesmo serviço → o total (335: 12 meses no preâmbulo e
  15 dias por demanda na p. 92; ficou 360, que a junção também dá).
- Vale o texto, não o título da cláusula: no 249 (p. 31) a "CLÁUSULA TERCEIRA – DO PRAZO DE
  VIGÊNCIA" diz que "a execução das obras terão duração de 06 meses", que é execução.
- Mesmo número para início e execução (677: início em até 30 dias na p. 35, execução em até 30
  dias na p. 55): o trecho certo é o da execução; a métrica, que só olha o número, não pega o erro.

### Critério 8: ME/EPP

**Regra.** `me_epp` descreve a licitação inteira:
- `exclusiva`: todos os itens ou lotes são só para ME/EPP (080, 284);
- `cota`: parte do objeto é reservada a ME/EPP (cota reservada ou itens exclusivos) e o resto é
  aberto a todos (017, 124);
- `ampla`: nada é reservado. Inclui o edital que só concede o tratamento favorecido (empate ficto,
  regularidade fiscal tardia), o que afasta expressamente a exclusividade (art. 49) e o que só
  exige subcontratação de ME/EPP;
- null: o edital não trata do assunto.

Cláusula de modelo que fala de item exclusivo ou de cota sem reservar nenhum item ("em havendo
item exclusivo", "itens não exclusivos (se houver)", "se, por qualquer motivo, os itens da cota
reservada não forem adjudicados...") não muda o valor (677, 076, 118, 080, 284 têm esse texto).
"Cota de aprendizagem" ou de PcD (078, p. 18) não é cota de ME/EPP. O valor estimado também não muda: vale o que o edital escreve (076, de
R$ 9 mil, afasta a exclusividade pelo art. 49, III, e fica `ampla`).

**Base legal.** LC 123/2006, art. 48: I, licitação "destinada exclusivamente à participação de
microempresas e empresas de pequeno porte nos itens de contratação cujo valor seja de até
R$ 80.000,00"; II, subcontratação de ME/EPP em obras e serviços; III, "cota de até 25% (vinte e
cinco por cento) do objeto" na compra de bens divisíveis. Art. 49, II e III: a Administração
afasta os arts. 47 e 48 sem 3 fornecedores ME/EPP competitivos ou quando não for vantajoso. Lei
14.133/2021, art. 4º: aplica os arts. 42 a 49 da LC 123, salvo no item acima da receita bruta de
EPP (§ 1º). A exclusividade do inciso I é por item: num edital por itens, uns podem ser exclusivos
e outros não. É o caso misto, e para quem não é ME/EPP ele se comporta como cota (disputa os itens
abertos).

**Por que `cota` e não `exclusiva`.** `comparacao.py` dá `nao_atende` para empresa de porte
`demais` em `exclusiva`, e `atende` em `cota`. Gravar `exclusiva` num edital misto tiraria do
radar uma empresa que pode disputar parte dos itens. Para ME/EPP, os três valores dão `atende`.

**Junção.** O modelo lê o edital em trechos e pode achar itens exclusivos num trecho e a cota
noutro. A precedência continua `exclusiva` > `cota` > `ampla`, com uma exceção:
`exclusiva` e `cota` juntas dão `cota` (`normalizacao._juntar_categorias`). As duas juntas são
sinal de edital misto. O conflito fica marcado, e a comparação dá `verificar`. Limites conhecidos
(revisão adversarial): `exclusiva` + `ampla` ainda dá `exclusiva` (no 124, se nenhum trecho
devolver `cota`, o erro continua), e `cota` de texto de modelo ainda vence `ampla` (118). Os dois
casos dão `verificar` pelo conflito; a regra 8 do prompt é a defesa contra eles.

**Casos.**
- Cota reservada descrita como "a participação é exclusiva a ME/EPP" nos itens da cota (124) →
  `cota`: há itens de cota principal abertos.
- Capa "PARTICIPAÇÃO EXCLUSIVA" sem dizer de quem, e o edital trata de item exclusivo de ME/EPP
  (284) → `exclusiva`.
- Preferência regional (art. 48, § 3º) ou "benefícios ME/EPP: sim" sem reserva → `ampla`.
- Benefícios afastados pelo art. 4º, § 1º, I, da Lei 14.133 (item acima da receita bruta de EPP;
  335: "Benefícios ME/EPP Não") → `ampla`.
- Edital com cota no texto de modelo e item único de ampla concorrência (118) → `ampla`.

### Gabaritos afetados

Nenhum valor mudou. Os 12 foram conferidos contra as regras acima:

| edital | prazo (dias) | me_epp |
|---|---|---|
| 078 | 30 (entrega por pedido) | ampla |
| 080 | 30 (entrega por pedido; ARP 12 meses) | exclusiva |
| 335 | 360 (execução 12 meses) | ampla |
| 677 | 30 (execução; vigência 12 meses) | ampla |
| 017 | 15 (entrega por ordem) | cota (misto) |
| 119 | 300 (execução 10 meses) | ampla |
| 076 | 15 (entrega do bem) | ampla |
| 984 | 360 (vigência e execução) | ampla |
| 249 | 180 (execução 6 meses) | ampla |
| 284 | null (só vigência e início em 48 h) | exclusiva |
| 118 | 300 (execução 10 meses; vigência 12) | ampla |
| 124 | null (SRP sem prazo de entrega no texto) | cota |

A pendência 1 do `pncp_11040912000103-1-000017_2026.md` (me_epp misto) fica decidida como (a)
`cota`, salvo decisão contrária do Augusto.
