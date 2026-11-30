# Etapa 9: pontos contestáveis (catálogo fechado, sem IA)

Na ficha do edital, o bloco "Pontos contestáveis" mostra as cláusulas que podem ser objeto de pedido de esclarecimento ou de impugnação, o prazo estimado para protocolar e um rascunho da peça. Nada disso chama a IA: são regras sobre as exigências que a análise (etapa 6) já extraiu.

## Por que a IA não cita jurisprudência

O maior risco de uma peça gerada por modelo é o acórdão inventado: número plausível, colegiado plausível, teor falso. Protocolar isso expõe a empresa. Por isso o desenho é o inverso do "peça à IA uma impugnação":

- **Catálogo fechado** em `config/catalogo_contestaveis.toml`. Toda citação que aparece na tela ou na minuta sai dele. Cada uma tem número exato, fonte, data da verificação e `status`:
  - `verificado`: lida na fonte primária ou oficial (planalto.gov.br para os artigos das Leis 14.133/2021 e 13.303/2016; CSV oficial de dados abertos do TCU para as súmulas 263 e 289);
  - `secundario`: número e enunciado vistos na mesma linha da tabela do guia do TCU, sem abrir o inteiro teor. É o caso de todos os acórdãos.
- **O argumento só se apoia em citação verificada.** O texto-modelo de cada entrada cita por marcador (`{cit[chave]}`), e o carregamento do catálogo recusa marcador de citação secundária ou citação escrita à mão. As secundárias aparecem só nas notas internas da minuta, como "a conferir no inteiro teor antes de citar".
- **Validador** (`citacoes_fora_do_catalogo`). Tira do texto as citações do catálogo, escritas exatamente como o catálogo as monta e com fronteira ("Súmula TCU nº 2630" não passa por ser parecida com a 263) (lei, artigo e dispositivo juntos; tribunal e número da súmula; número, ano e colegiado do acórdão), e reprova o que sobrar com cara de citação: artigo, parágrafo, inciso, lei, súmula, acórdão, instrução normativa, decreto, recurso (REsp, RE...), tema, sigla de tribunal ou a palavra "jurisprudência". A minuta reprovada não sai, e a tela diz "Minuta indisponível".
- **Texto de fora só em linha de citação.** O trecho do edital, o nome do órgão, o objeto e o título do documento entram como `> ...`, fora do alcance do validador: o edital pode citar o que quiser. Texto escrito pela IA (`descricao`, `observacao`) não entra na peça nem serve de gatilho.
- **Minuta por template**, não por modelo de linguagem (`src/radar/analise/minuta_contestaveis.py`). Tem duas partes: o texto a protocolar e, depois de um corte, as **notas internas** (prazo, força de cada tese, fundamentos conferidos e a conferir, pontos a verificar), que não se protocolam.

O erro que a primeira versão do catálogo trouxe mostra por que o status importa: três acórdãos vieram da pesquisa com o teor trocado (1916/2013, 234/2015 e 484/2007) e um quarto aparece no guia com dois enunciados diferentes (138/2024). Os quatro saíram. Para o número mínimo de atestados entraram o 1095/2018, o 825/2019 e o 2291/2021, todos do Plenário. O guia atribui o enunciado do 1095/2018 ao "849/2014-Plenário", mas o 849/2014 com esse teor é da 2ª Câmara; por isso o número foi conferido na jurisprudência selecionada do TCU, não só no guia.

Para mudar o catálogo: abra a fonte, confira número, colegiado e teor, e atualize `status` e `verificado_em`. Revisão sugerida a cada trimestre (súmula pode ser cancelada; acórdão, superado).

## Regras (`src/radar/analise/contestaveis.py`)

Cada entrada do catálogo aponta para uma função de regra pelo nome (`regra`), descreve a condição nos campos extraídos (`condicao`) e traz os números que a regra usa (`parametros`).

| Entrada | Dispara quando | De onde lê |
|---|---|---|
| `atestado-acima-50` | quantidade exigida ÷ quantidade total da parcela > 50% | `atestados[].quantidade` e `quantidade_total` |
| `atestado-limite-tempo-local` | a frase do atestado o limita no tempo ou a um local | trecho de `atestados[]` |
| `atestado-numero-minimo` | "no mínimo N atestados" (N ≥ 2), um único atestado imposto ou somatório vedado | trecho de `atestados[]` |
| `visita-tecnica-obrigatoria` | visita obrigatória e o trecho não fala em declaração | `visita_tecnica.valor` |
| `consorcio-vedado` | consórcio vedado | `consorcio.valor` |
| `indices-contabeis` | LG, LC ou SG com mínimo acima de 1,0; EG com máximo abaixo de 1,0 | `indices_contabeis[]` (`indice`, `operador`, `numero`) |
| `faturamento-ou-rentabilidade` | a frase exige piso de faturamento ou índice de rentabilidade | trecho de `documentos[]` |
| `capital-pl-acima-10` | capital ou PL mínimo acima de 10% do valor estimado | `percentual` do capital/PL; sem ele, `numero` ÷ valor do cadastro |
| `vinculo-empregaticio` | exige CTPS ou vínculo empregatício sem outra forma | `qualificacao_pessoal[]` com `valor = "vinculo_profissional"` |

Decisões:

- **Campo estruturado primeiro.** Onde a extração dá a resposta (`valor`, `operador`, `percentual`), a regra usa o campo. Os formatos são os da frente que ampliou a extração (`indices_contabeis`, `qualificacao_pessoal`, `prazos_processo`, `percentual` em capital e patrimônio).
- **Texto, só o literal, frase a frase.** Onde só há texto, a regra lê o `trecho` do edital, nunca `descricao` ou `observacao`. Cada frase é avaliada sozinha: se nega a exigência ("não será exigido", "é vedada a exigência"), abre alternativa ("ou pelo somatório", "poderá") ou fala de outra coisa (faturamento "após a medição", obra que "será realizada no município"), não dispara. Sem campo estruturado e com texto ambíguo, não dispara.
- **Sem o total, não há tese.** A regra dos 50% só dispara com a quantidade total da parcela, que a extração **ainda não produz**. Hoje ela só emite o ponto condicional "verificar quantidade total", que fica fora do pedido; sozinho, ele não gera minuta.
- **Dado duvidoso não sustenta ponto.** Evidência com `conflito`, `numero_sem_lastro` ou `quantidade_sem_lastro` não dispara regra.
- **A peça não afirma o que o Radar não leu.** A visita técnica sai como pedido de esclarecimento ("verificar se o edital admite declaração"): a alternativa pode estar em outro item.
- **Percentual sobre a proposta não é ponto.** A lei fala do valor estimado; "até 20% do valor da proposta" é outra base e costuma ser teto. Com "proposta" no trecho, a regra do capital e do patrimônio líquido não dispara.
- **Percentual não é arredondado para o limite.** 10,04% aparece como 10,04%, não como "10%" ao lado de um teto de 10%. O percentual do capital sobre o valor do cadastro avisa que a base muda em edital por lotes ou plurianual.
- **Os limites dos índices contábeis são parâmetros de triagem**, não limites legais. O ponto pede a justificativa do índice.
- **Sem entrada no catálogo**: subcontratação, critério de julgamento, ME/EPP e garantia (a combinação de patrimônio líquido com garantia saiu: a súmula 275 fala de garantia do contrato e a Lei 14.133 prevê as duas exigências).

## Regime jurídico

Sanepar, Compesa, Caesb e DAE S/A Jundiaí são estatais: seguem a Lei 13.303/2016 e o regulamento interno. O regime sai em três passos:

1. **estatal**: a fonte ou a sigla está na lista explícita `src/radar/editais/estatais.toml`, a mesma que o módulo `editais` usa (uma fonte só da verdade; `analise` lê o arquivo, sem importar `editais`). O catálogo acrescenta os Correios e o padrão "Companhia/Empresa ... de Saneamento/Água/Esgoto". Quando o regime vem do nome, a tela pede confirmação;
2. **Lei 14.133**: administração direta, autarquia ou fundação pelo nome (prefeitura, secretaria, serviço autônomo, comando, batalhão...);
3. **não identificado**: o resto. Uma estatal fora da lista não cai na 14.133 em silêncio: a tela mostra os dois prazos, o limite e a data segura usam o mais restritivo (5 dias úteis), os pontos saem com o texto que afirma menos (o da estatal) e não há minuta.

Os nomes de regime são os mesmos de `radar.editais.regime_do_orgao` (`lei_13303`, `lei_14133`, `nao_identificado`), e a lista de fontes e siglas é o mesmo arquivo. As regras por nome não são idênticas: lá, "S.A." no fim do nome e "EMPRESA" no começo já dão estatal (serve ao limite de inexequibilidade); aqui eles ficam `nao_identificado`, porque o regime decide o texto de uma peça, e aqui há mais nomes de autarquia de saneamento (SAMAE, DMAE, SANEP, SEMASA, "Serviço Municipal", "Superintendência"). Num mesmo edital o bloco do histórico pode dizer "estatal" e este, "não identificado"; o prazo sai pelo mais restritivo nos dois casos.

"Companhia" ou "S.A." soltos não decidem nada: "Companhia de Engenharia de Combate" é administração direta e "Companhia Docas" fica não identificada.

No regime `lei_13303` a Lei 14.133/2021 não rege a contratação. O texto diz isso e só a invoca "como argumento por analogia"; o pedido vira "solicita-se a justificativa" e a força cai. O carregamento do catálogo recusa texto de estatal que cite a 14.133 sem a palavra "analogia".

## Prazo

- **Lei 14.133/2021, art. 164**: até 3 dias úteis antes da abertura.
- **Lei 13.303/2016, art. 87, § 1º**: até 5 dias úteis antes da data do certame. Vale para a impugnação; o prazo do pedido de esclarecimento e o canal são os do regulamento interno e do edital, que prevalecem.

A tela mostra duas datas e a sessão considerada:

- **limite estimado**: o N-ésimo dia útil antes da sessão. Não são úteis sábado, domingo, os feriados nacionais fixos, a Sexta-feira Santa, a segunda e a terça de Carnaval e Corpus Christi (os três últimos calculados da Páscoa);
- **data segura**: um dia útil antes do limite. Cobre feriado estadual ou municipal e a leitura mais restritiva da contagem regressiva;
- **sessão considerada**: cada fonte grava a sessão num campo do cadastro (`prazo.sessao_por_fonte`: no PNCP e na Caesb é o encerramento das propostas; na Sanepar, na Compesa e no DAE, a abertura). Fonte fora da lista usa a mais cedo das duas datas, o lado seguro.

Se a extração trouxer o prazo de impugnação do próprio edital (`prazos_processo` com `tipo = "impugnacao"`, em data ou em dias antes da sessão), ele substitui o da lei **só quando é igual ou mais restritivo**. Edital que dá menos antecedência que a lei (ou data lida muito longe da sessão) não vale: fica o prazo legal, com aviso.

## API e tela

- `GET /api/contestaveis/{id_publico}`: `pontos_contestaveis` (força, fundamentos, evidências com documento e página do PDF), `prazo`, `regime`, `minuta` e `minuta_indisponivel`. É calculado na leitura, sem tabela nem migração: muda com o catálogo e com o dia. Edital sem análise devolve só o prazo; edital que não está aberto ou de regime não identificado não tem minuta, e `minuta_indisponivel` diz por quê; sem catálogo, 503 e o resto da API funciona.
- O catálogo é lido de `RADAR_CONFIG_CONTESTAVEIS` ou, sem ela, do arquivo ao lado do `filtro.toml`.
- Front: `src/componentes/PontosContestaveis.tsx`, com os botões de copiar e baixar a minuta (`.md`).

## O que ficou de fora

- A quantidade total da parcela (o denominador da regra dos 50%) não sai da extração.
- Entradas sem campo ou sem citação segura: atestado para itens abaixo de 4% do valor, quantitativo no atestado do profissional, registro ou certificado não previsto em lei e a súmula TCU 272.
- Inteiro teor dos acórdãos, regulamento interno de cada estatal, feriados estaduais e municipais e a licença dos dados abertos do TCU.
- Súmulas e jurisprudência de TCE-SP e TCE-PR.

## Perguntas de entrevista

1. Por que montar a peça por template em vez de pedir o texto a um modelo de linguagem?
2. O que o validador de citações garante, e por que ele trabalha por lista de permitidos?
3. Por que a regra dos 50% do atestado não dispara sem a quantidade total do objeto?
4. Por que ler só o trecho literal, frase a frase, e não o resumo que a IA devolve?
5. Como o regime jurídico do órgão muda o prazo, o texto e a força de uma mesma tese?
6. Por que mostrar um limite estimado e uma data segura em vez de uma data só?
