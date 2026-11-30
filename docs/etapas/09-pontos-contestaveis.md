# Etapa 9: pontos contestáveis (catálogo fechado, sem IA)

Na ficha do edital, o bloco "Pontos contestáveis" mostra as cláusulas que podem ser objeto de pedido de esclarecimento ou de impugnação, o último dia estimado para protocolar e um rascunho da peça. Nada disso chama a IA: são regras sobre as exigências que a análise (etapa 6) já extraiu.

## Por que a IA não cita jurisprudência

O maior risco de uma peça gerada por modelo é o acórdão inventado: número plausível, colegiado plausível, teor falso. Protocolar isso expõe a empresa. Por isso o desenho é o inverso do "peça à IA uma impugnação":

- **Catálogo fechado** em `config/catalogo_contestaveis.toml`. Toda citação que aparece na tela ou na minuta sai dele. Cada uma tem número exato, fonte, data da verificação e `status`:
  - `verificado`: lida na fonte primária ou oficial (planalto.gov.br para os artigos da Lei 14.133/2021; CSV oficial de dados abertos do TCU para as súmulas 263, 275 e 289);
  - `secundario`: vista como enunciado no guia do TCU ou em documento de terceiro, sem abrir o inteiro teor. É o caso de todos os acórdãos e dos artigos da Lei 13.303/2016.
- **O argumento só se apoia em citação verificada.** O texto-modelo de cada entrada cita por marcador (`{cit[chave]}`), e o carregamento do catálogo recusa marcador de citação secundária ou citação escrita à mão. As secundárias aparecem à parte, como "a conferir no inteiro teor antes de citar".
- **Validador.** `citacoes_fora_do_catalogo` procura artigo, lei, súmula, acórdão, decreto, instrução normativa e afins no texto que o Radar escreve e reprova o que não estiver no catálogo; a minuta que falhar não sai (`CitacaoForaDoCatalogo`). O texto do edital entra só em linha de citação (`> ...`), fora do alcance do validador: o edital pode citar o que quiser.
- **Minuta por template**, não por modelo de linguagem (`src/radar/analise/minuta_contestaveis.py`): frases fixas, entradas do catálogo e trechos literais do edital. Sai com o cabeçalho "Rascunho — revisão jurídica obrigatória antes de protocolar" e lacunas para razão social, CNPJ e assinatura.

Para mudar o catálogo: abra a fonte, confira número, colegiado e teor, e atualize `status` e `verificado_em`. Revisão sugerida a cada trimestre (súmula pode ser cancelada; acórdão, superado).

## Regras (`src/radar/analise/contestaveis.py`)

Cada entrada do catálogo aponta para uma função de regra pelo nome (`regra`), descreve a condição nos campos extraídos (`condicao`) e traz os números que a regra usa (`parametros`).

| Entrada | Dispara quando | Campos |
|---|---|---|
| `atestado-acima-50` | quantidade exigida ÷ quantidade total da parcela > 50% | `atestados[].quantidade`, `quantidade_total` (futuro) |
| `atestado-limite-tempo-local` | o trecho limita o atestado no tempo ("nos últimos 5 anos") ou a um local | trecho de `atestados[]` |
| `atestado-numero-minimo` | "no mínimo N atestados" (N ≥ 2), "um único atestado" ou somatório vedado | trecho de `atestados[]` |
| `visita-tecnica-obrigatoria` | visita obrigatória e o trecho não fala em declaração | `visita_tecnica` |
| `consorcio-vedado` | consórcio vedado (sai como pedido de esclarecimento) | `consorcio` |
| `indices-contabeis` | LG, LC ou SG com mínimo acima de 1,0; EG com máximo abaixo de 1,0 | `indices_contabeis` (futuro) |
| `faturamento-ou-rentabilidade` | faturamento mínimo ou índice de rentabilidade/lucratividade | qualquer trecho; `indices_contabeis` |
| `capital-pl-acima-10` | capital ou PL mínimo acima de 10% do valor estimado | `capital_social_minimo`, `patrimonio_liquido_minimo`, `pl_percentual` (futuro) |
| `capital-garantia-cumulados` | capital ou PL mínimo junto com garantia **de proposta** | os de cima e `garantia_proposta_percentual` |
| `vinculo-empregaticio` | CTPS ou vínculo empregatício sem outra forma de vínculo no trecho | `qualificacao_pessoal` (futuro), `atestados[]`, `documentos[]` |

Decisões:

- **Sem o total, não há tese.** A regra dos 50% só dispara com a quantidade total da parcela. Sem ela, sai um ponto condicional e fraco, "verificar quantidade total", fora do pedido da minuta.
- **Dado duvidoso não sustenta ponto.** Evidência com `conflito`, `numero_sem_lastro` ou `quantidade_sem_lastro` não dispara regra: impugnar com dado mal lido é pior que não impugnar.
- **Os limites dos índices contábeis são parâmetros de triagem**, não limites legais. O ponto pede a justificativa do índice; não afirma que há um teto.
- **Campos futuros.** As regras leem o JSON gravado em `analise_edital.exigencias`, não o modelo `Exigencias`. Assim os campos que a extração ainda não produz (`indices_contabeis`, `pl_percentual`, `qualificacao_pessoal`, `prazos_processo`, `atestados[].quantidade_total`) já são lidos quando existirem; ausentes ou em formato inesperado, a regra não dispara. `subcontratacao`, `criterio_julgamento` e `me_epp` não têm entrada: a pesquisa não verificou nenhuma citação para eles.
- **Força** é por regime e vem do catálogo: `forte`, `media` ou `fraca`.

## Regime jurídico

Sanepar, Compesa e Caesb são estatais: seguem a Lei 13.303/2016 e o regulamento interno, e a Lei 14.133/2021 só vale por analogia. O regime sai da fonte do edital; para as demais fontes, do nome do órgão ("companhia", "S.A.", "S/A"...), com `regime_origem` dizendo de onde veio. No regime `13303-analogia` o texto-modelo muda (pede justificativa em vez de afirmar ilegalidade), os artigos da 14.133 saem marcados "por analogia" e a força cai.

## Prazo-limite

`até N dias úteis antes da abertura`, com N = 3 do art. 164 da Lei 14.133/2021 (no catálogo). Conta sábado, domingo, os feriados nacionais fixos e a Sexta-feira Santa; **não** conta feriado estadual ou municipal nem ponto facultativo (Carnaval, Corpus Christi). É estimativa e a tela diz isso: o edital e o regulamento do órgão prevalecem. Para as estatais o prazo do regulamento não foi verificado e o aviso fica mais forte. Se a extração trouxer o prazo do próprio edital em `prazos_processo`, ele substitui o do catálogo (`origem = "edital"`).

A "abertura" é a data mais tardia entre `data_abertura_proposta` e `data_encerramento_proposta`: no PNCP e na Caesb a primeira é o início do recebimento das propostas e a sessão é no encerramento; na Sanepar a sessão é a abertura.

## API e tela

- `GET /api/contestaveis/{id_publico}`: `pontos_contestaveis` (força, fundamentos, evidências com documento e página do PDF), `prazo`, `regime` e `minuta` (Markdown; nula sem pontos). É calculado na leitura, sem tabela nem migração: muda com o catálogo e com o dia. Edital sem análise devolve só o prazo (`analisado = false`); sem catálogo, 503 e o resto da API funciona.
- O catálogo é lido de `RADAR_CONFIG_CONTESTAVEIS` ou, sem ela, do arquivo ao lado do `filtro.toml`.
- Front: `src/componentes/PontosContestaveis.tsx`, com os botões de copiar e baixar a minuta (`.md`).

## O que ficou de fora

- Entradas sem campo para detectar: atestado para itens abaixo de 4% do valor (precisa da planilha), quantitativo no atestado do profissional (a pesquisa não achou acórdão específico), registro ou certificado não previsto em lei (a pesquisa ficou em dúvida sobre qual enunciado é de qual acórdão) e a Súmula TCU 272 (fundamento complementar, sem regra própria).
- Conferir o inteiro teor dos acórdãos, o prazo do regulamento de cada estatal e a licença dos dados abertos do TCU.
- Súmulas e jurisprudência de TCE-SP e TCE-PR.

## Perguntas de entrevista

1. Por que montar a peça por template em vez de pedir o texto a um modelo de linguagem?
2. O que o validador de citações garante, e o que ele não garante?
3. Por que a regra dos 50% do atestado não dispara sem a quantidade total do objeto?
4. Como o regime jurídico do órgão muda o texto e a força de uma mesma tese?
5. Por que calcular na leitura em vez de gravar os pontos junto com a análise?
