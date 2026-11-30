# Etapa 9: pontos contestáveis (catálogo fechado, sem IA)

Na ficha do edital, o bloco "Pontos contestáveis" mostra as cláusulas que podem ser objeto de pedido de esclarecimento ou de impugnação, o prazo estimado para protocolar e um rascunho da peça. Nada disso chama a IA: são regras sobre as exigências que a análise (etapa 6) já extraiu.

## Por que a IA não cita jurisprudência

O maior risco de uma peça gerada por modelo é o acórdão inventado: número plausível, colegiado plausível, teor falso. Protocolar isso expõe a empresa. Por isso o desenho é o inverso do "peça à IA uma impugnação":

- **Catálogo fechado** em `config/catalogo_contestaveis.toml`. Toda citação que aparece na tela ou na minuta sai dele. Cada uma tem número exato, fonte, data da verificação e `status`:
  - `verificado`: lida na fonte primária ou oficial (planalto.gov.br para os artigos das Leis 14.133/2021 e 13.303/2016; CSV oficial de dados abertos do TCU para as súmulas 263 e 289);
  - `secundario`: só o enunciado foi lido (tabela do guia do TCU ou jurisprudência selecionada do TCU), sem abrir o inteiro teor. É o caso de todos os acórdãos.
- **"Verificado" não quer dizer "esta norma condena esta cláusula".** Quer dizer que o texto da norma foi lido. Quem decide se a cláusula cai na norma é a regra, e ela só afirma quando o trecho é de habilitação e fala do assunto (ver "Auditorias de 30/11/2026").
- **O argumento só se apoia em citação verificada.** O texto-modelo de cada entrada cita por marcador (`{cit[chave]}`), e o carregamento do catálogo recusa marcador de citação secundária ou citação escrita à mão. As secundárias aparecem só nas notas internas da minuta, como "a conferir no inteiro teor antes de citar".
- **Validador** (`citacoes_fora_do_catalogo`). Tira do texto as citações do catálogo, escritas exatamente como o catálogo as monta e com fronteira ("Súmula TCU nº 2630" não passa por ser parecida com a 263) (lei, artigo e dispositivo juntos; tribunal e número da súmula; número, ano e colegiado do acórdão), e reprova o que sobrar com cara de citação: artigo, parágrafo, inciso, lei, súmula, acórdão, instrução normativa, decreto, recurso (REsp, RE...), tema, sigla de tribunal ou a palavra "jurisprudência". A minuta reprovada não sai, e a tela diz "Minuta indisponível".
- **Texto de fora só em linha de citação.** O trecho do edital, o nome do órgão, o objeto e o título do documento entram como `> ...`, fora do alcance do validador: o edital pode citar o que quiser. Texto escrito pela IA (`descricao`, `observacao`) não entra na peça nem serve de gatilho.
- **Minuta por template**, não por modelo de linguagem (`src/radar/analise/minuta_contestaveis.py`). Tem duas partes: o texto a protocolar e, depois de um corte, as **notas internas** (prazo, força e origem de cada tese, ressalvas, fundamentos conferidos e a conferir, hipóteses a conferir), que não se protocolam.

O erro que a primeira versão do catálogo trouxe mostra por que o status importa: três acórdãos vieram da pesquisa com o teor trocado (1916/2013, 234/2015 e 484/2007) e um quarto aparece no guia com dois enunciados diferentes (138/2024). Os quatro saíram. Para o número mínimo de atestados entraram o 1095/2018, o 825/2019 e o 2291/2021, todos do Plenário. O guia atribui o enunciado do 1095/2018 ao "849/2014-Plenário", mas o 849/2014 com esse teor é da 2ª Câmara; por isso o número foi conferido na jurisprudência selecionada do TCU, não só no guia.

Para mudar o catálogo: abra a fonte, confira número, colegiado e teor, e atualize `status` e `verificado_em`. Revisão sugerida a cada trimestre (súmula pode ser cancelada; acórdão, superado).

## Regras (`src/radar/analise/contestaveis.py`)

Cada entrada do catálogo aponta para uma função de regra pelo nome (`regra`), descreve a condição nos campos extraídos (`condicao`) e traz os números que a regra usa (`parametros`).

| Entrada | Caminho | Dispara quando | De onde lê |
|---|---|---|---|
| `atestado-acima-50` | impugnar (hoje só hipótese) | quantidade física exigida ÷ quantidade total da parcela > 50% | `atestados[].quantidade` e `quantidade_total` |
| `atestado-percentual-acima-50` | impugnar | o edital dá a exigência em percentual do quantitativo e ele passa de 50% ("atestado de 70% do quantitativo") | `atestados[]` com unidade `%` |
| `atestado-limite-tempo-local` | impugnar | a frase do atestado o limita no tempo ou a um local | trecho de `atestados[]` |
| `atestado-numero-minimo` | perguntar | "no mínimo N atestados" (N ≥ 2), um único atestado imposto ou somatório vedado | trecho de `atestados[]` |
| `visita-tecnica-obrigatoria` | perguntar | visita obrigatória (dito no trecho) sem a declaração alternativa | `visita_tecnica` |
| `consorcio-vedado` | perguntar | consórcio vedado, sem a justificativa no trecho | `consorcio` |
| `indices-contabeis` | perguntar | LG, LC ou SG acima de 1,0 até 1,5; EG de 0,5 até abaixo de 1,0 | `indices_contabeis[]` |
| `indices-contabeis-extremos` | impugnar | LG, LC ou SG acima de 1,5; EG abaixo de 0,5 | `indices_contabeis[]` |
| `faturamento-minimo` | impugnar | a frase exige piso de faturamento ou de receita bruta | trecho de `documentos[]` |
| `indice-de-rentabilidade` | impugnar | a frase exige índice de rentabilidade ou lucratividade | trecho de `documentos[]` |
| `capital-pl-acima-10` | impugnar (ou hipótese) | capital ou PL mínimo acima de 10% do valor estimado; sobre a proposta, hipótese | `percentual`, `base_percentual`; sem eles, `numero` ÷ valor do cadastro |
| `vinculo-empregaticio` | impugnar | exige CTPS, vínculo empregatício ou quadro permanente do profissional, sem outra forma | `qualificacao_pessoal[]` com `valor = "vinculo_profissional"` |

Decisões:

- **Campo estruturado primeiro.** Onde a extração dá a resposta (`valor`, `operador`, `percentual`), a regra usa o campo. Os formatos são os da frente que ampliou a extração (`indices_contabeis`, `qualificacao_pessoal`, `prazos_processo`, `percentual` em capital e patrimônio).
- **Texto, só o literal, frase a frase.** Onde só há texto, a regra lê o `trecho` do edital, nunca `descricao` ou `observacao`. Cada frase é avaliada sozinha: se nega a exigência ("não será exigido", "é vedada a exigência"), abre alternativa ("ou pelo somatório", "poderá") ou fala de outra coisa (faturamento "após a medição", obra que "será realizada no município"), não dispara. Sem campo estruturado e com texto ambíguo, não dispara.
- **Sem o total, não há tese.** A regra dos 50% só dispara com a quantidade total da parcela, que a extração **ainda não produz**. Hoje ela só emite a hipótese "conferir se passa de 50%", que fica fora do pedido e fora da visão principal da tela; sozinha, não gera minuta. A exceção é o percentual escrito no próprio edital ("70% do quantitativo"), que tem entrada própria e é ponto firme.
- **Dado duvidoso não sustenta ponto.** Evidência com `conflito`, `numero_sem_lastro`, `quantidade_sem_lastro`, `duvida`, `divergencia` (comunicado diz outra coisa) ou `verificacao = "divergente"` (o segundo modelo discordou) não dispara regra.
- **Só habilitação.** Cada regra confere que o trecho fala do assunto da entrada e não é cláusula de execução, segurança do trabalho, medição, penalidade ou reajuste (ver "Auditorias de 30/11/2026").
- **A peça não afirma o que o Radar não leu.** A visita técnica sai como pedido de esclarecimento ("verificar se o edital admite declaração"): a alternativa pode estar em outro item.
- **Percentual sobre a proposta é hipótese, não ponto firme.** A lei fala do valor estimado. "Patrimônio líquido inferior a 20% do valor da sua proposta" (Sanepar, item 22.3.3) é piso sobre outra base: como a proposta não passa do valor estimado, a exigência supera 10% do estimado sempre que a proposta for maior que metade dele. Sai como hipótese a conferir com o preço que a empresa vai ofertar. "Até 20% do valor da proposta" é teto e não dispara; "na data de apresentação da proposta" é momento, não base.
- **Percentual não é arredondado para o limite.** 10,04% aparece como 10,04%, não como "10%" ao lado de um teto de 10%. O capital calculado sobre o valor do cadastro é tese média (o cadastro pode somar lotes ou anos) e avisa que a base muda; o percentual escrito no edital é tese forte. Para consórcio o teto sobe com o acréscimo legal (até 13%).
- **As faixas dos índices contábeis são parâmetros de triagem**, não limites legais. Na faixa moderada o ponto é uma pergunta (a exigência é legítima quando justificada no processo, inclusive cumulada com patrimônio líquido de até 10%); só a faixa extrema vira impugnação. Índice exigido só de consorciada não dispara.
- **Sem entrada no catálogo**: subcontratação, critério de julgamento, ME/EPP e garantia (a combinação de patrimônio líquido com garantia saiu: a súmula 275 fala de garantia do contrato e a Lei 14.133 prevê as duas exigências).

## Regime jurídico

Sanepar, Compesa, Caesb e DAE S/A Jundiaí são estatais: seguem a Lei 13.303/2016 e o regulamento interno. O regime sai em três passos:

1. **estatal**: a fonte ou a sigla está na lista explícita `src/radar/editais/estatais.toml`, a mesma que o módulo `editais` usa (uma fonte só da verdade; `analise` lê o arquivo, sem importar `editais`). O catálogo acrescenta os Correios, a NOVACAP, as companhias de habitação e de urbanização e o padrão "Companhia/Empresa ... de Saneamento/Água/Esgoto". Quando o regime vem do nome, a tela pede confirmação;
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

- `GET /api/contestaveis/{id_publico}`: `pontos_contestaveis` (força, `origem` do argumento, `ressalva`, fundamentos, evidências com documento e página do PDF), `prazo`, `regime`, `minuta` e `minuta_indisponivel`. É calculado na leitura, sem tabela nem migração: muda com o catálogo e com o dia, e por isso as correções de regra valem na hora para as análises já gravadas. Edital sem análise devolve só o prazo; edital que não está aberto, de regime não identificado ou com o prazo estimado já vencido não tem minuta, e `minuta_indisponivel` diz por quê; sem catálogo, 503 e o resto da API funciona.
- O catálogo é lido de `RADAR_CONFIG_CONTESTAVEIS` ou, sem ela, do arquivo ao lado do `filtro.toml`. Código e catálogo sobem juntos: o código novo recusa o catálogo antigo (falta `origem`). API e front também sobem juntos, no mesmo deploy do CI: o front novo com a API antiga quebraria o bloco (o ponto viria sem `origem`).
- Front: `src/componentes/PontosContestaveis.tsx`, com os botões de copiar e baixar a minuta (`.md`). A tela separa por caminho, não por força:
  - **Vale impugnar**: ponto firme de impugnação, de tese forte ou média;
  - **Vale perguntar**: pedido de esclarecimento (a exigência é legítima quando justificada no processo, que o Radar não vê). Aparece mesmo com força fraca: perguntar não afirma tese;
  - **Hipóteses a conferir**: os pontos condicionais, recolhidos, com título próprio que não afirma ("conferir se passa de 50%") e sem linha de fundamento;
  - tese fraca de impugnação não aparece: a tela só diz quantas ficaram de fora.
- A minuta segue a mesma regra de visibilidade (`pontos_da_peca`): pedidos de esclarecimento numa seção própria, impugnações de tese forte ou média em outra; tese fraca de impugnação não entra em parte nenhuma, e hipótese só nas notas internas, fora do pedido. Um teste confere que a minuta nunca traz ponto que a tela esconde.
- O cartão mostra a **origem do argumento** no lugar de "tese forte/média": "Limite da lei", "Entendimento do TCU" ou "Analogia (estatal)". "Tese forte" ao lado de "TCU" sugeria precedente no caso concreto, que o Radar nunca tem.

## Auditorias de 30/11/2026

O bloco entrou em produção e mostrou este cartão: "Atestado com quantidade mínima acima de 50% da parcela", fundamento art. 67, § 2º, da Lei 14.133 e Súmula TCU 263. O trecho era "Os cabos de aço dos guindastes [...] deverão ser substituídos quando apresentarem mais de 5% de fios partidos". As citações eram verdadeiras; o que estava errado era quando e como elas apareciam: a IA classificou uma regra de segurança como atestado (quantidade 5, unidade %), a regra não conferia se o trecho falava de atestado, e a tela mostrava a hipótese com título afirmativo e linha de fundamento.

Duas auditorias adversárias (jurídica e técnica: bateria de 62 casos, holdout de 16 e dois editais reais) viraram estas correções, com três barreiras independentes para o caso de origem:

1. **Extração** (`normalizacao.ancorar`): achado de `atestado_tecnico` só é aceito com menção de habilitação técnica (atestado, capacidade técnica, qualificação técnica, acervo técnico, parcela de maior relevância, experiência anterior) no próprio trecho ou nos 3.000 caracteres antes dele. Sem ela parece cláusula de execução: o achado **não é descartado**, perde a quantidade e fica marcado (`quantidade_sem_lastro`, log `atestado_fora_da_habilitacao`). Assim o item continua na comparação e dá `verificar`, nunca "apto" por omissão; os pontos contestáveis o ignoram. O vocabulário cobre também "comprovação de aptidão", "habilitação técnica", CAT, CAO, "capacidade operacional", "acervo operacional", "experiência prévia" e "quantitativos mínimos"; "atestado de visita", atestado médico, "atestado da fiscalização" e o "Atestado de Execução dos Serviços/de Obras" do fim do contrato não contam. Em quadro de quantitativos por lote (cabeçalho "Lote N" na janela), a busca do título vai até 12.000 caracteres. No começo do pedaço enviado à IA a janela não tem o que olhar e o achado fica; se o mesmo trecho foi marcado em outro pedaço (a página de sobreposição), na junção vale a marca. Mudou o pós-processamento (`VERSAO_DO_POS_PROCESSAMENTO`): os editais abertos são analisados de novo **sem custo de IA**, porque a chave do cache de respostas (`cache.chave_cache`) é feita do modelo, do prompt, do esquema e do texto, e a versão não entra nela.
2. **Regra** (`contestaveis.py`): atestado só com unidade física de serviço e sem vocabulário de execução; capital e patrimônio só se o trecho falar deles; visita só se o trecho disser que é obrigatória; vínculo só do profissional da habilitação; e assim por diante. Vale na leitura, para tudo o que já está gravado.
3. **Tela**: hipótese recolhida, sem fundamento e com título que não afirma.

O que as auditorias mudaram no catálogo:

- A súmula 263 não fixa percentual e trata da capacidade da empresa: o limite de 50% vem da lei atual (art. 67, § 2º) e, sob a lei anterior, de acórdãos como o 2924/2019-Plenário. O texto deixou de apresentá-la como fonte do número.
- Entraram os precedentes próprios de estatais (1621/2021, 2032/2020 e 1378/2023 do Plenário; 4506/2022 da 1ª Câmara), todos "a conferir": só o enunciado foi lido. O texto de estatal abre com a Lei 13.303 (art. 58) quando a entrada tem fundamento nela.
- Saíram o 7982/2017 e o 2923/2024 da 2ª Câmara, que não sustentavam a entrada de índices (item de ciência sobre liquidez acima de 2; capital circulante).
- O resumo do art. 63, § 2º, diz o que o parágrafo diz: quando a avaliação prévia do local for imprescindível, o edital pode exigir que o licitante ateste conhecer o local, assegurado o direito à vistoria.
- Faturamento mínimo e índice de rentabilidade são entradas separadas: a súmula 289 só fala do segundo.
- Cada entrada tem `ressalva` (o que limita a tese, inclusive jurisprudência contrária em `contrarios`), que aparece na tela e nas notas internas, nunca na peça.

Testes: `tests/unit/test_contestaveis_bateria.py` (a bateria, o holdout e os casos reais), `tests/unit/test_contestaveis_revisao.py` (os 49 casos da revisão e a guarda de extração) e `tests/unit/test_contestaveis.py`.

### Revisão adversária da branch

Uma revisão com 49 casos novos achou 17 falsos positivos e 10 falsos negativos na primeira versão das correções. Depois dos consertos sobram 1 falso positivo (hipótese, recolhida na tela) e 3 falsos negativos, todos marcados como `xfail` estrito no teste:

- "recobrimento mínimo de 0,80 m": especificação de execução com unidade física e sem vocabulário de execução. A regra sozinha emite a hipótese; a guarda de extração a marca quando há texto em volta. Conserto de verdade: o prompt;
- "data de emissão não superior a 180 dias" e "no máximo 3 atestados": padrões que as regras não têm;
- "engenheiro civil ou sanitarista ... CTPS": o "ou" solto afasta o ponto de vínculo, de propósito.

O que mudou com a revisão:

- **Percentual do atestado** só é ponto firme quando a frase impõe o percentual do quantitativo como piso ("no mínimo", "deverá", "comprovem a execução de"), sem negação. "Não se exigirá ... superior a 60%" e "somados, alcancem 100% do quantitativo" não disparam; "60% do prazo previsto" não é percentual do quantitativo; sem linguagem de exigência, vira hipótese.
- **Faturamento mínimo** exige valor ou percentual explícito na frase. A conferência da declaração de contratos com a receita bruta da DRE (cláusula-padrão dos editais de terceirização) não dispara.
- **Capital e patrimônio**: o percentual gravado tem de estar ligado a "capital social" ou "patrimônio líquido" na frase, sem outra grandeza no meio (capital circulante, multa, garantia). O teto de consórcio só sobe em regra que é só do consórcio.
- **Visita**: "não é obrigatória" não dispara; alternativa recusada ("não sendo aceita declaração", "não sendo dispensada") não cala.
- **Tempo e local**: "ou em qualquer outro", "ou em outro", "de qualquer época, não se limitando" não são limite.
- **Vínculo**: CTPS pedida como prova de experiência não é exigência de vínculo.
- **Somatório**: "não se admitirá a recusa do somatório" não é vedação; a exceção de unidade localizada vale frase a frase.
- **Ressalva** que cita decisão de que só o enunciado foi lido leva o aviso "a conferir no inteiro teor", na tela e nas notas da minuta.

### Auditoria do que estava em produção

A auditoria de 30/11 sobre a produção (40 pontos em 29 editais: 25 corretos, 7 falsos positivos, 8 discutíveis) virou estas correções, cada uma com teste a partir do item gravado ou do texto do edital (`tests/unit/test_contestaveis_producao.py`). Reaplicadas sobre as 54 análises gravadas, os pontos caem de 40 para 29.

Valem na leitura, para o que já está gravado:

- **Teto de capital e patrimônio em reais**: até R$ 1,00 acima do teto é arredondamento, não excesso (Bituruna: R$ 44.573,75 sobre R$ 445.737,47). Percentual escrito no edital não tem tolerância.
- **Consórcio vedado**: o trecho precisa vedar o consórcio em si (a mesma `classe_da_vedacao_de_consorcio` da extração, refeita na leitura); "A subcontratação não é permitida." não serve. Também não dispara se outro item extraído mostra que o edital admite consórcio (regra para consorciadas, soma das consorciadas, "isoladamente ou sob o regime de consórcio").
- **Justificativa no trecho**: "pelas seguintes razões", "pelas razões expostas no item", "entende-se", "conveniente", "já que", "uma vez que", "visto que", "haja vista".
- **Contagem de documentos**: "no mínimo 01 (um) atestado" ou "01 (uma) certidão ou atestado" não é quantidade de serviço.
- **Faixa de especificação de produto** ("FITA NUMERADA DE 50 A 400 METROS") não é quantidade mínima.
- **O trecho já responde**: se ele diz "N% do quantitativo" com N até 50, ou traz o total e o exigido lado a lado na mesma unidade ("1.848,00 m 924,00 m") com o exigido até a metade, não há hipótese. Quantidade inteira pode ser a metade arredondada para cima (26 de 51).
- **Capacidade não é parcela**: vazão, potência e diâmetro (L/s, CV, mm, "com capacidade igual ou superior a 2.000 m3") ficam fora da hipótese dos 50%.
- **Unidade exibida**: a extração guarda comprimento em km para comparar com o perfil; a tela e a minuta mostram o número e a unidade do trecho ("4.500.000 m"). Se o trecho não traz a unidade ao lado do número, sai só o número.
- **Evidência repetida** (o mesmo quadro no edital e no termo de referência) aparece uma vez.
- **Minuta com prazo vencido**: a peça não é gerada; `minuta_indisponivel` diz quando o prazo encerrou.
- **Regime**: NOVACAP (empresa pública) e companhias de habitação e urbanização (COHAB, CDHU) são estatais; "Serviço de Água e Esgoto de ..." é autarquia municipal.

Valem depois da reanálise (`VERSAO_DO_POS_PROCESSAMENTO = 2026-11-30.4`):

- **Guarda de habilitação técnica**: "capacidade operacional" só vale quando a frase fala de quem licita ou da comprovação; a ficha "Capacidade operacional: dosador com carga máxima..." (Turvo) não segura mais a quantidade.
- **Trecho da vedação de consórcio**: quando a justificativa está na mesma frase, depois ("..., pelas seguintes razões: I – ...", Pains) ou antes ("Considerando que ..., entende-se ...", CESAMA) do pedaço citado, o trecho gravado passa a ir até ela. Enquanto a análise antiga de Pains estiver gravada, o ponto continua aparecendo.
- **Índices e patrimônio líquido da Sanepar** (item 22.3: LC ≥ 1,50, EG ≤ 0,50, LG ≥ 1,50 e PL de 20% da proposta): as regras leem `indices_contabeis[]` (`indice`, `operador`, `numero`) e o `percentual` com `base_percentual` do patrimônio como a extração os grava, mas as análises de produção são anteriores a esses campos. O teste com o item 22.3 do OE-306/26 mostra o pedido de justificativa dos índices e a hipótese do PL; em produção, só depois da reanálise.

Vedação com ressalva ("salvo se autorizado no quadro do preâmbulo", São Simão; "exceto quando previsto", "salvo autorização", "a menos que") vale na leitura, sem reanálise: vira hipótese (`condicional`), com o título "Consórcio com ressalva no edital: conferir se é admitido" e fora da minuta (catálogo 2026-11-30.4).

O que continua como estava: a frase vizinha que diz "corresponde a 50%" não é vista quando fica fora do trecho; a dimensão de uma estrutura ("2,90 m de altura") entra na hipótese. `radar.editais.regime_do_orgao` (limite de inexequibilidade) recebeu os mesmos nomes novos de regime.

### Próximo passo: o prompt da extração

O prompt não mudou nesta rodada (mudar custa reextração de tudo). O conserto na origem é dizer ao modelo que `atestado_tecnico` é só exigência de comprovação de experiência ou capacidade técnica na habilitação; cláusula de execução, segurança do trabalho, medição, tolerância técnica, penalidade, garantia, reajuste, meta ou equipe mínima nunca é atestado; e o número é a quantidade física do serviço (percentual só em "% das quantidades"). Antes de trocar o prompt, incluir nos evals o caso de origem e medir:

- texto: uma seção de segurança do trabalho com "Os cabos de aço dos guindastes, escavadeiras e demais equipamentos de içamento deverão ser substituídos quando apresentarem mais de 5% de fios partidos, em um trecho de 50 cm.";
- esperado: zero achados de `atestado_tecnico`.

Outros casos para o mesmo eval: "serviços com mais de 50 funcionários devem ter um Técnico de Segurança do Trabalho", multa de 0,5% ao dia, aditivo de 25%, meta de 50% da remuneração variável, "camada de CBUQ de espessura mínima de 3 cm" e "mais de 100 m de vala sem o respectivo assentamento". Os dois últimos são os que a regra sozinha não separa (unidade física); hoje só a guarda de seção os tira.

Feito depois (P3 da auditoria, cinco rodadas). O prompt com a regra não segurou o Nova Lite (o cabo de aço voltou com 3 atestados, a SST com 1), e a separação foi para o código: a ancoragem gradua o `atestado_tecnico` pela linguagem de comprovação de habilitação. Com ela na janela curta (3 mil caracteres, 12 mil em quadro por lotes), fica; só na janela longa (20 mil), fica marcado, sem quantidade; sem ela, é descartado (`atestado_sem_habilitacao`). As janelas atravessam o começo do pedaço pelo texto das páginas anteriores, que não vai ao modelo nem à chave do cache, e valem para as respostas já em cache. Atestado citado com uma palavra trocada no fim fica pela frase inicial que ancora, sem quantidade. A regra 12 voltou ao texto original, com uma frase a mais (atestado sem quantidade escrita, como a CAT, também é achado, com `numero` null); a regra 21 põe faturamento, receita bruta e rentabilidade em `documento_habilitacao` `faturamento_ou_rentabilidade`. Em `evals/casos/` há 2 casos negativos (`maximo`) e 4 positivos de texto real do conjunto ajuste (`minimo`). O prompt muda a chave do cache: rodar `radar avaliar rodar --modo gravar --conjunto ajuste` antes do deploy.

## O que ficou de fora

- A quantidade total da parcela (o denominador da regra dos 50%) não sai da extração.
- Campo estruturado para faturamento (valor e base; hoje é só o trecho em `documentos`), e separar no dado o atestado do profissional (CAT) do da empresa: quantidade mínima no acervo do profissional é outra tese e hoje cai na hipótese dos 50%.
- Índice com `conflito` (dois valores no edital, ou comunicado que muda o índice) continua calado, sem virar hipótese.
- Três estados de citação (lei, enunciado, secundário): os enunciados lidos continuam como "secundário" até alguém abrir o inteiro teor.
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
