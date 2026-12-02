# Etapa 3: coletores Sanepar e Compesa

Até aqui o radar lia só o PNCP. Esta etapa traz as licitações publicadas nos portais próprios da Sanepar (Obras e Engenharia) e da Compesa para o mesmo banco, o mesmo filtro, a mesma API e a mesma tela. Para isso o modelo passa a ser **um edital, várias fontes**.

## O que foi feito

- **Modelo multi-fonte.** A chave do `edital` passa a ser `(fonte, id_na_fonte)`. A situação vira um valor normalizado: `aberta`, `em_julgamento`, `encerrada` ou `outra`.
- **Motor de retratos.** A coleta lê a lista inteira da fonte uma vez por dia. O cliente educado pausa 3 s entre requisições, se identifica pelo User-Agent e para no primeiro 403 ou 429. Cada fonte tem um mínimo de registros, a reconciliação encerra os editais que saíram da lista, cada fonte tem sua trava e a retenção de páginas brutas é limitada.
- **Sanepar.** Lê o HTML da lista e do detalhe. A situação pedida na URL vale como a situação do edital. Uma página de detalhe com erro cai para os dados da linha da lista.
- **Compesa.** Lê a grade em JavaScript sem executá-la. Pede `Accept-Language: pt-BR` e cobre só os últimos 12 meses.
- **Front.** O cartão ganhou o selo da fonte, e o id público passou a ser `fonte~id`.

## Números da rodada real

| Fonte | Editais | Abertos | Casam com o filtro | Tempo |
|---|---|---|---|---|
| PNCP | 38.382 | — | 24 | (carga de 30 dias, etapa 1) |
| Sanepar | 92 | 57 | 15, sendo 4 de pesquisa ou detecção de vazamentos | cerca de 14 min (detalhes a 8 s cada) |
| Compesa | 283 (últimos 12 meses) | 11 abertos e 49 em julgamento | 0 | 37 s |

A segunda rodada seguida deu **0 editais alterados** nas duas fontes. Isso mostra que o hash não acusa mudança quando nada mudou. Na primeira rodada, os 2 alterados da Sanepar eram anexos novos de verdade no site.

## O que a rodada real ensinou (e os testes não pegaram)

1. **O formato da data da Compesa segue o idioma pedido, não a página.** A pesquisa baixou a página 1 com um navegador, que pede pt-BR, e a página 2 com `curl`, que não pede idioma. Daí veio o modelo errado de "página 1 em dd/MM e as seguintes em MM/dd". A trava de datas impossíveis (mais de 20% numa página) falhou alto, em vez de gravar dia e mês trocados. A correção foi pedir sempre pt-BR.
2. **A lista da Compesa é o histórico inteiro**, desde 2012, em ordem decrescente. O limite de 50 páginas disparou, e a correção foi a janela de 12 meses.
3. **Uma lista vazia pode ser layout quebrado.** A revisão final achou um caso que passava por todas as travas: "Abertura" vazia na Sanepar com "Julgamento" cheio. Isso encerraria todos os editais abertos da fonte. Agora "Abertura" vazia é falha.

## Defeito achado em produção (etapa 4a)

**Sintoma.** Na primeira rodada no Fargate contra o Neon, a cli logou `retrato_concluido` da Sanepar e logo depois `retrato_erro_inesperado`: o `pg_advisory_unlock` do fim falhou com `IdleInTransactionSessionTimeout`.

**Causa.** A `trava_fonte` segurava um advisory lock numa conexão dedicada, e a primeira consulta dela abria uma transação que ficava ociosa durante o retrato inteiro (uns 14 min na Sanepar). O Neon encerra sessões assim por `idle_in_transaction_session_timeout`. A sessão caiu no meio da coleta, o lock sumiu junto, e a exclusão mútua acabou sem aviso: só o unlock percebeu. Pior, a `RADAR_DATABASE_URL` de produção passa pelo pooler do Neon (PgBouncer em modo transação), onde um lock de sessão não é confiável nem quando a conexão não cai. O lock do coletor do PNCP (`coletar_pendentes`) tinha o mesmo desenho. Os testes não pegaram porque o Postgres do testcontainers não tem esse timeout nem pooler.

**Correção.** Lease em tabela (`trava_fonte`, migração `0006`, módulo `coleta/trava.py`): uma linha por fonte com dono e prazo. Obter é um `INSERT ... ON CONFLICT DO UPDATE ... WHERE expira_em < now()` numa transação curta, commitada na hora, numa conexão separada da sessão. Liberar é um `DELETE` que só apaga se o dono for o mesmo, então um processo que passou do prazo não apaga o lease de quem o tomou. Nenhuma conexão fica presa entre as duas pontas. O prazo é de 30 min, e tanto o retrato quanto o coletor do PNCP (chave `pncp`, que pode levar horas) renovam o lease a cada página, sem mudar `obtida_em`. Quem perde o lease para: o retrato termina em falha ("perdeu a trava da fonte") e a janela do PNCP também, contada no `resultado:`. O custo: um processo morto deixa a fonte presa até o prazo vencer.

Na etapa 4b o PNCP deixou de usar a chave `pncp`: cada janela tem o próprio lease (`travada_por`/`travada_ate` em `coleta_janela`, renovado a cada página), tanto na Lambda coletora quanto no `coletar_pendentes` local, e duas execuções em paralelo só disputam janela por janela. A `trava_fonte` segue valendo para os retratos.

## DAE S/A Jundiaí (fonte `dae_jundiai`, 27/11/2026)

O site `daejundiai.com.br` só publica as encerradas, sem datas. As licitações em andamento estão no **Compra Eletrônica** do CIJUN (`compraeletronica.jundiai.sp.gov.br/dae/aberto/`), um ASP.NET WebForms que só passa da página 1 por `__doPostBack`. O Augusto aprovou a exceção à regra "só GET" para o postback de leitura (nota `docs/superpowers/specs/2026-11-27-fonte-dae-jundiai.md`, opção 1).

- **Postback no `ClienteEducado`.** Método próprio, `postback_leitura`, com a mesma cortesia do GET (3 s, User-Agent, sem retentativa, 403/429/bloqueio param). O coletor só faz três postbacks: a paginação da grade (`gdvCompras`, `Page$N`), a busca por exercício (`btnPesquisar` com `txtNrexer`) e o download do PDF do edital (`grdArquivos$ctlNN$lnkArquivo`, aprovado pelo Augusto em 28/11/2026, até 5 por rodada) com, nele, o "Fazer download sem cadastro" da identificação do requerente (aprovado em 28/11/2026; nunca "Cadastrar" nem CPF/CNPJ). O estado (`__VIEWSTATE`, `__EVENTVALIDATION` e os campos do formulário) vem sempre da página anterior, no mesmo cookie.
- **Retrato completo ou falha.** A lista vem por exercício; o retrato lê o corrente e o anterior inteiros e fica com os últimos 12 meses pela data inicial (como a Compesa, com "fora da janela"). Cada página tem de trazer o exercício pedido e o número pedido no paginador, e um id novo. Na rodada real, a primeira tentativa falhou de propósito: a busca do exercício anterior herdava a página 9 da grade (o índice fica no viewstate) e a página "1" repetiu a 9. Nenhum edital foi gravado; a correção é um `Page$1` depois da busca, e a página 1 agora também é conferida.
- **Situação.** Pregões (`mural.aspx`): o ícone da grade é o estado real e a "Data/Hora Final" é o prazo. Modos de disputa e alienação (`CompraNEWeb.aspx`): o sistema diz "Em Configuracao" para tudo, então a situação é inferida no detalhe (aviso de revogação encerra; ata publicada = sessão feita, em julgamento até 90 dias e encerrada depois; sem ata, aberta até 180 dias da publicação). A data da sessão desses só está no PDF do edital. O coletor sabe baixar o edital logo depois do detalhe (até 5 PDFs por rodada, os mais novos primeiro, com cache em `bruto.detalhe.data_sessao_edital`) e ler a data da capa (`BAIXAR_EDITAIS_PDF`, ligado em 28/11/2026). O postback responde 302 para a identificação do requerente (`CompraNEIdentificacao.aspx`, facultativa); o coletor passa dela pelo botão "Fazer download sem cadastro", sem preencher nada, e o arquivo vem de `/dae/Janelas/MostrarContent.aspx`. Validado no site real com o MDF 017/26 (PDF de 985 KB, sessão 11/12/2026 09:30). Sem a data (falha, teto, edital sem PDF) o prazo fica nulo e o filtro de abertos (que exige prazo futuro) não o mostra.
- **Roda no GitHub Actions desde 01/12/2026.** Em 30/11 e 01/12 a tarefa das 06:00 na AWS deu `ConnectTimeout` já na primeira requisição, com IPs públicos diferentes, e o painel acusou a DAE atrasada desde 29/11. O site responde do Brasil, de 24 de 25 pontos do check-host.net (EUA e Europa inclusive) e do runner do GitHub (200 em 1,6 s): recusa só a rede da AWS. A DAE saiu do `atualizar` da tarefa (`infra/prod/coletor.tf`) e passou para `.github/workflows/coletar-dae.yml`, às 06:40 e por disparo manual, com o código da main, fila local e a mesma cortesia. A role `radar-coleta-dae` (`infra/prod/github_coleta_dae.tf`) só lê `/radar/prod/database_url` no SSM, e só esse workflow na main a assume (variável de repositório `AWS_ROLE_COLETA_DAE_ARN`). Custo zero (repositório público). Em 02/12 a agenda das 06:40 não rodou (o GitHub agenda por melhor esforço e descarta execuções, sem incidente no Actions): o workflow passou a ter quatro horários (06:40, 09:17, 12:23 e 15:47), e na agenda `scripts/coleta_recente.py` faz a rodada sair sem acessar o site se o dado da DAE tem menos de 12 h, então o site continua com uma coleta por dia. O GitHub pausa agendas de repositório sem commit há 60 dias; se o runner também for barrado, o painel volta a acusar o atraso.
- **Anexos.** O detalhe traz os anexos tipados (edital, planilha, ata, projetos, aviso); vão para `anexos` e para `bruto.detalhe.anexos`. Fora o PDF do edital (prazo), o download é outro postback e fica para a análise.
- **Migração `0012`.** O `ck_edital_fonte` ganha `dae_jundiai` (vem depois da `0011` dos preços).

| Rodada local (27/11/2026) | Editais | Abertos | Abertos com prazo futuro | Requisições | Tempo |
|---|---|---|---|---|---|
| 1ª (completa) | 92 (12 meses) | 7 (5 pregões e 2 MDF) | 5 pregões | 45 (1 GET de lista, 19 POST, 25 detalhes) | 2 min 25 s |
| 2ª seguida | 92 | 7 | 5 | 45 | cerca de 2 min 30 s |

A segunda rodada deu 0 inseridos e 0 alterados. Também há 7 em julgamento, 77 encerrados e 1 pregão suspenso ("outra").

## Caesb (fonte `caesb`, 29/11/2026)

Desde 2025 a Caesb faz as licitações da Lei 13.303 (RCE, série `LC nnn/aaaa`, serviços e obras) no **Portal de Compras Públicas** (PCP), e elas não vão para o PNCP (nota `docs/superpowers/specs/2026-11-29-fonte-caesb.md`). O PNCP só traz os pregões de bens dela, que o radar já coleta. O site antigo da Caesb (BID e KfW, lista só por POST) ficou de fora.

- **Só GET e sem `orgao=`.** O `robots.txt` do PCP tem `Disallow: *Orgao=*`. Por decisão do Augusto, a lista é a do DF inteiro recebendo propostas (`/processos?filtroEspecial=0&pagina=N&uf=100153&status=1`), e a Caesb é separada pelo id do órgão no slug da URL (`...-caesb-5179/`) ou pela razão social exata; o detalhe confere de novo pela razão social. Um nome que só contém "CAESB" (a FUNDIÁGUA, associações de empregados) fica de fora e loga `caesb_comprador_parecido`. Mesmo `ClienteEducado` das outras fontes (User-Agent do projeto, 3 s entre requisições, sem retentativa, 403/429 param). Hoje são uns 18 GETs por rodada: 3 páginas do DF (29 cartões) e 14 detalhes.
- **Lista completa ou falha.** Lê páginas até ter visto tantos cartões quanto o contador "N registros", ou até uma página sem cartão. Só a leitura aceita vale: a soma de leituras recomeça quando o contador muda (uma licitação entrou ou saiu entre elas), e a lista aceita (contador e códigos da Caesb) é gravada como uma página JSON do retrato, que o `extrair` usa no lugar da soma das páginas; quem a leitura não viu nunca é encerrado por engano. Teto de 10 páginas por leitura e 24 por rodada. Resíduo conhecido: se o contador não muda mas a composição muda entre duas leituras de uma rodada incompleta (uma licitação sai e outra entra nos ~10 s entre elas), a soma pode esconder uma que segue aberta; ela fica encerrada até a rodada seguinte, que a reabre. Improvável e de um dia só, por isso ficou documentado e não tratado. A ordem não tem desempate estável (dois cartões da mesma data trocam de página entre cargas): incompleta, a lista é lida de novo (os cartões se somam), até 6 vezes; incompleta em todas, o retrato falha. Na rodada real de 29/11, três cartões empatados cruzavam a divisa das páginas 1 e 2: duas leituras seguidas deram 28 de 29 e a terceira completou. Página 1 sem cartão, lista sem contador e cartão sem número, link ou comprador são falha. Zero cartões da Caesb também (`minimo_registros = 1`).
- **Detalhe pelo RSC.** O detalhe é Next.js; os dados vêm em JSON nos `self.__next_f.push([1, "..."])` (`process`, `documentosProcesso`, `itens`). O parser junta os pedaços, acha os objetos e confere o código e o comprador. A página guardada em `pagina_bruta` não é o HTML: é o JSON reduzido aos campos do radar, porque o detalhe traz nomes de servidores (pregoeiro, autoridade, apoio) e eles não saem do parser. Detalhe sem RSC, sem `process` ou sem `documentosProcesso` é falha; erro HTTP isolado (404, 500) fica com os dados do cartão, como na Sanepar.
- **Id `CAESB-{codigoLicitacao}`.** O número no fim da URL é único no portal e não depende do texto do número do processo, que o próprio portal escreve de dois jeitos (`LC 187/2026` e `LC198/2026`). O número normalizado fica em `bruto.numero`.
- **Situação.** Vale o `statusProcesso` do detalhe, ou o selo do cartão se o detalhe falhou: "Recebendo Propostas", "Em Republicação" e "Iminência de deserto" ficam `aberta`; "Sessão Pública Iniciada", adjudicação e homologação ficam `em_julgamento`; finalizado, deserto, fracassado, revogado e anulado ficam `encerrada`; suspenso e desconhecido ficam `outra`. O filtro `status=1` devolve também alguns cartões já em sessão ou finalizados, e o detalhe corrige. Quem sai da lista vira `encerrada` com "saiu da lista de abertas".
- **Valor.** Aberta, a Caesb esconde o orçamento (`exibirValorReferencia: false`, que a 13.303 permite): `valor_estimado` fica nulo e `bruto.detalhe.orcamento_sigiloso` verdadeiro. O edital não tem coluna para o sigilo; a análise tira o valor ou o sigilo do texto do edital. Com o valor à mostra, ele só é somado quando todos os itens estão na página e cada um tem quantidade 1.
- **Documentos para a análise (exceção ao robots.txt).** `bruto.detalhe.documentos` guarda o `documentosProcesso`. A análise (`radar.analise.arquivos_caesb`) baixa o documento do tipo "Edital" (um ZIP de 11,5 MB na LC 187/2026, por GET em `arquivos.portaldecompraspublicas.com.br`), com o mesmo teto de 60 MB do ZIP da Sanepar, e tira dele o edital, o termo de referência e a habilitação pela escolha comum de `pacotes`. O o `robots.txt` do host dos arquivos proíbe tudo; o Augusto autorizou em 29/11/2026 pelo volume baixo (uns 15 a 25 editais relevantes por ano), com limite de 5 por rodada e 3 s entre downloads (como a exceção da DAE). Só editais abertos da Caesb que passam no filtro, UA do projeto, e nunca de novo o que já foi baixado: os documentos gravados do edital voltam do armazém sem download. Quem passa do teto fica para a próxima rodada (não tentado, nada é gravado). Cada arquivo tem **uma** tentativa (sem retentativa nem redirect, então o teto de 5 conta requisições), e um 403 ou 429 para todos os downloads da rodada. Toda tentativa fica em `documento_edital`: os documentos tirados do ZIP, ou, se não saiu documento (ZIP sem PDF/Word, mais de 60 MB, erro HTTP), uma linha com a URL do ZIP, a data e o motivo (`falha`, `grande_demais`, `nao_pdf`; sequencial a partir de 901). Uma URL com qualquer linha nunca é baixada de novo.
- **Rodada real (29/11/2026, sem banco).** 14 editais da Caesb entre 29 cartões do DF: 13 abertos (LC 187 a 199/2026) e o ChP 002/2026 em julgamento ("Sessão Pública Iniciada"). 23 GETs em 74 s (9 páginas de lista em três leituras e 14 detalhes). 11 abertos com orçamento sigiloso; LC 190 e LC 195/2026 mostram o valor (R$ 3,1 e 3,9 milhões).
- **Migração `0019`.** O `ck_edital_fonte` ganha `caesb`. É o único CHECK com a lista de fontes.
- **Agenda.** `caesb` entra no `radar atualizar` das 06:00 (`infra/prod/coletor.tf`) e no `radar analisar` das 09:00 (`infra/prod/analise.tf`). `LatenciaRequisicao` fica sem a Caesb, como a DAE (o catálogo de métricas está no limite).
- **DF no filtro (aprovado pelo Augusto em 29/11/2026).** `config/filtro.toml` passa a `ufs = ["SP", "PR", "PE", "MG", "DF"]`: os editais da Caesb entram na lista, no painel e na análise, e entram também os do DF que vêm do PNCP (e o DF nas planilhas e na carga histórica). O enum `UF` da API e do front muda junto (`ORDEM_UFS`).
- **Painel antes da primeira rodada.** Fonte de retrato sem nenhum retrato não aparece como atrasada no painel (`falhas_de_coleta`); o alarme de frescor continua valendo para quem a agenda pede.
- **Ordem do rollout** (quem faz é o Augusto): 1) aplicar a `0019` no Neon; 2) merge e deploy (imagem nova do coletor e da API); 3) `terraform apply -var tag_coletor=<sha do merge>`. Fora dessa ordem: sem a `0019`, o consumidor falha no `ck_edital_fonte` ao gravar a Caesb; com a agenda nova e a imagem velha, `--fontes ...,caesb` sai com código 2 e a rodada das 06:00 cai inteira (Sanepar, Compesa e DAE juntas).
- **Sem abertas, falha.** Zero cartões da Caesb conta como falha (`minimo_registros = 1`). No fim do ano (dezembro e janeiro) isso pode acontecer de verdade e dar aviso no painel e alarme de frescor sem nada quebrado: conferir a lista do DF no portal antes de investigar.

## Querido Diário: avisos dos diários oficiais (`aviso_diario`, 29/11/2026)

**Fonte: Querido Diário (Open Knowledge Brasil), licença CC-BY 4.0** (https://creativecommons.org/licenses/by/4.0/deed.pt_BR). Os dados da API (https://queridodiario.ok.org.br, `api.queridodiario.org.br`) são Creative Commons Atribuição 4.0: quem mostra cita a fonte, dá o link da licença e diz o que mudou. A página `/diarios` e a resposta de `GET /api/avisos-diario` (`atribuicao`, `licenca_url`, `nota`) trazem as três coisas, e a nota diz que só há campos extraídos do diário e que o objeto mostrado é o do edital casado. Os termos de uso do site (`queridodiario.org.br/privacidade`) ainda precisam de conferência manual.

Por que: contratações pequenas de autarquias de água (dispensas, atas, extratos, resultados) saem no diário do município e às vezes não chegam ao PNCP, e o diário costuma sair dias antes do PNCP (12 dias no pregão 23/2025 do SAAE Salto). A cobertura é pequena: 161 municípios de nível 3 (diário raspado) nas UFs do filtro (SP 112, PR 23, MG 20, PE 5, DF 1). Por isso o coletor grava **avisos**, não editais: tabela própria `aviso_diario` (migração `0030`), sem mexer em `edital` nem no `ck_edital_fonte`.

- **Rodada** (`radar coletar querido-diario --dias N`, `radar.coleta.querido_diario`): `GET /cities?levels=3`; por linha do `config/filtro.toml`, `GET /gazettes` com as frases entre aspas unidas por `|`, os territórios e `scraped_since = hoje - N` (pega o diário antigo raspado com atraso); páginas de 50, até 4; no máximo 12 frases por busca. O índice não ignora acento e o filtro grava sem acento: cada termo vai também na forma acentuada provável (`diario_texto.variantes`).
- **Freio.** Timeout de 60 s por requisição (10 s para conectar), 2 tentativas com espera crescente em 429/5xx/520/timeout, 1,5 s entre requisições, prazo total da rodada de 20 min (`PRAZO_RODADA`, checado antes de cada requisição) e disjuntor depois de 2 buscas seguidas com falha. Interrompida, a rodada grava o que já analisou e diz por quê (`interrompida: prazo|disjuntor`). Cada busca que falha vai para o log (`querido_diario_busca_falhou`, nível error) e para a linha de saída.
- **Texto integral.** Para o diário cujo excerto passa no pré-filtro (termo sem ruído colado e com contexto forte de saneamento), baixa o `txt_url` em streaming, até 2 MB por diário (acima disso fica só o excerto) e até 40 diários por rodada, e dobra o texto uma vez só (o mapa de posições é `array('I')`, 4 bytes por caractere).
- **Dados pessoais (LGPD), desenho final de 30/11/2026.** Nenhum texto livre do diário é gravado nem mostrado: nem excerto, nem objeto. Cada aviso guarda e mostra só tipo, modalidade, número/processo e contrato (só no formato número/ano), data da sessão, órgão do cabeçalho por lista de permissão (SAAE, SEMAE, DAE, Prefeitura Municipal, Câmara Municipal, Secretaria Municipal, Serviço Autônomo de Água e Esgoto... ou "órgão não identificado") e o CNPJ dele (formatado, dentro do ato, fora de rótulo de contratado), município/UF, data do diário, linha, termo e link. Quando o aviso casa com um edital, a tela mostra o objeto do edital (PNCP ou portal da fonte); sem casamento, "Objeto: ver no diário". O objeto do diário só existe em memória, na rodada, para o casamento por objeto. Ato com pessoa física contratada não é gravado: CPF ou documento no ato (máscara larga de `radar.comum.dados_pessoais`, que pega grafias de PDF e OCR), "pessoa física", ou rótulo de contratado ("Contratado:", "em favor de", "Favorecido", "Credor", "Adjudicado a"...) com nome sem marca de empresa ou com MEI; o aviso de licitação sem documento é a exceção. Ato de pessoal é ruído (título de portaria, lei ou decreto em caixa alta ou no começo da linha; nomeação, exoneração, gratificação, posse, convocação, lotação, admissão, readaptação, matrícula, cargo em comissão, contratação temporária...). O teste `tests/integration/test_querido_diario_lgpd.py` passa 58 diários adversos e 8 legítimos pelo caminho real e confere que nenhum nome nem documento aparece em coluna do banco ou campo da API. A máscara larga vale só aqui; a dos evals e a do dossiê ficam como estavam.
- **Regras, sem IA** (`radar.coleta.diario_texto`). Ruído colado no termo: óleo, gás, vazamento de dados, embalagem, academia, árvore, cláusula anticorrupção (corrupção, Lei 12.846; e "fraude" só conta com ligação, hidrômetro, medidor, consumo ou água por perto), rede de TI (rede lógica, cabeamento, computadores, internet), peça de hidrômetro (lacre, tubete, reposição), e "raízes" fora de desobstrução. "Informações:" e "demais dados" não descartam. O contexto de saneamento exige termo forte (SAAE, DAE, SEMAE, água e esgoto, abastecimento, rede de água/esgoto, saneamento, hidrômetro, adutora...); "água", "autarquia", "ramal", "perdas", "ETE" e "ETA" soltos não valem. O tipo vem do cabeçalho do ato (começo de linha ou caixa alta): "homologação" solta no corpo do aviso não troca o tipo. Data da sessão só de sessão, abertura ou disputa (a maior do parágrafo); o encerramento das propostas só sem elas; o recebimento nunca.
- **Chave estável.** `chave` = território + data do diário + hash do excerto da API normalizado: a mesma com ou sem o texto integral, sem posição no texto. Na rodada, dois excertos do mesmo ato (mesmo cabeçalho no texto integral) viram um aviso, também entre linhas. No conflito, tipo e excerto são os da análise nova e os números, a data, o objeto e o órgão só trocam por valor preenchido.
- **Casamento**, refeito a cada rodada para os avisos dos últimos 60 dias (pela data do diário ou do registro, a mais nova). Candidatos: edital do mesmo município (IBGE do PNCP ou nome + UF), publicado de 180 dias antes a 90 depois, ordenados por proximidade de data, e do mesmo órgão (o CNPJ do órgão do edital citado no ato, ou os dois do mesmo tipo: autarquia de saneamento x prefeitura e outros). Critérios: mesmo processo; mesmo número/ano da compra com a mesma família de modalidade (pregão, concorrência, dispensa...); objeto parecido (60% das palavras específicas, com pelo menos 5 delas, comparando o objeto do diário em memória, na rodada) e com um candidato só acima do limiar; sem o objeto (rodada seguinte), um casamento por objeto só é trocado por processo ou modalidade.
- **Agenda.** `radar-querido-diario-diario`, 07:00, `--dias 3`, atrás de `var.querido_diario_agendado` (padrão `false`). Ordem: aplicar a `0030` no Neon, deploy da imagem, uma rodada manual, depois ligar a variável.
- **Rodada real (29/11/2026, `--dias 3`, banco descartável).** 161 municípios, 4 buscas, 40 diários, 5 textos, 10 requisições: 4 avisos, dois bons (DAAE Rio Claro, extrato do contrato de ligação de água, Pregão 022/2026; Lavínia, aditivo de rede de esgoto) e dois falsos positivos (cadeira "adutora" de academia em Curitiba, supressão de árvore em Birigui). A revisão adversária achou mais ruído e furos de LGPD, corrigidos em seguida com testes.
- **Fora daqui.** Monitorar município parado (Guarulhos sem diário novo desde 06/2026), virar aviso em edital, dividir a consulta pesada em dois lotes no 520, IA para os casos que a regra não pega.

## Perguntas de entrevista

Responda com suas palavras, citando o arquivo ou o comportamento. A etapa só fecha quando estiverem respondidas.

1. Como você trocou a chave primária de uma tabela com 38 mil linhas, e por que a consulta ficou mais lenta logo depois da migração mesmo com os índices no lugar?

   Resposta:

2. Qual a diferença entre coletar por janela de datas (PNCP) e por retrato (Sanepar, Compesa)? Quando cada uma faz sentido?

   Resposta:

3. A Sanepar não informa quando um edital é retificado. Como o radar detecta a mudança, e como você provou que isso não gera alterações falsas?

   Resposta:

4. O que significa "cortesia com a fonte" no código, e o que o coletor faz quando o site devolve 403 ou 429?

   Resposta:

5. Por que um retrato com zero resultados, ou com "Abertura" vazia, conta como falha e não como "não há editais"? O que aconteceria se contasse como sucesso?

   Resposta:

## Migração da chave

### O que mudou

A migração `0003_multifonte` troca a chave de `edital`, que era `numero_controle_pncp`, por `(fonte, id_na_fonte)`.

- **Preenchimento:** os 38.382 editais existentes viram `fonte='pncp'` e recebem `id_na_fonte = numero_controle_pncp`. O `modalidade_nome` sai de `bruto->>'modalidadeNome'`. A situação segue o mapa do PNCP: 1 vira `aberta`; 2 e 3 viram `encerrada`; 4 e qualquer outro código viram `outra`.
- **Colunas:** `situacao_nome` é renomeada para `situacao_original`. Entram `situacao_normalizada`, com CHECK nos quatro valores, além de `visto_em` e `hash_conteudo`. Também há um CHECK em `fonte`.
- **Nulos:** `modalidade_id`, `situacao_id`, `orgao_cnpj` e `data_publicacao` passam a aceitar nulo, porque só o PNCP garante esses campos.
- **Índice novo:** `ix_edital_situacao_encerramento (situacao_normalizada, data_encerramento_proposta)`.
- **Downgrade:** volta ao esquema 0002 e apaga os editais que não são do PNCP, porque o esquema antigo não tem como guardá-los.
- **Transação:** tudo roda numa transação só. No banco local, `alembic upgrade head` levou 4,5 s.

Resultado do `alembic check` depois do upgrade: `No new upgrade operations detected`. O ORM e o banco batem.

### O PNCP continua igual

`uv run radar filtrar` (config/filtro.toml), no mesmo banco:

| | Editais abertos | Saída |
|---|---|---|
| Antes (0002) | 24 | — |
| Depois (0003) | 24 | idêntica, linha a linha (`diff` vazio) |

`radar auditar` depois da migração: 120 esperadas, 120 concluídas, nada faltando, sem falhas.

Situação normalizada depois da migração: 37.280 `aberta`, 329 `encerrada`, 773 `outra`. "Aberta" aqui é só a situação; com o prazo, são bem menos.

### EXPLAIN (ANALYZE, BUFFERS) da consulta do `filtrar`

Medido com a consulta que o `filtrar` gera (`_montar_consulta`, 4 linhas de serviço, 4 UFs, `somente_abertos`), em três momentos. Cada número vale para a terceira execução seguida, com o cache quente.

| Momento | Execução | Buffers | Blocos de heap | Plano |
|---|---|---|---|---|
| Antes (0002) | 2,5 ms | 366 | 127 | BitmapAnd(prazo, OR de 4 GIN); UF, modalidade e `situacao_id = 1` no Filter |
| Logo depois da 0003 | 30,4 ms | 1.586 | 124 | BitmapAnd(prazo, UF, OR de 4 GIN). Os índices devolvem o dobro de linhas (37.790 no prazo, contra 18.935) |
| Depois de `VACUUM (ANALYZE)` | 4,6 ms | 419 | 62 | O mesmo plano, com os índices limpos |

**Leitura:**

1. **O UPDATE da migração duplica todas as linhas.** No Postgres, UPDATE é delete mais insert: cada um dos 38 mil editais ganhou uma versão nova, e a antiga virou tupla morta. Logo depois da migração, os índices ainda apontavam para as duas versões. A varredura do índice de prazo devolveu 37.790 entradas para 18.935 editais, e o GIN, 351 para 176. Daí a consulta 12 vezes mais lenta e com 4 vezes mais buffers. O heap ficou com 92 MB, e o VACUUM não devolve esse espaço; só um `VACUUM FULL` ou um `pg_repack` devolveria.
2. **O autovacuum resolveu sozinho**, poucos segundos depois da medição (às 15:22:33, contra 15:22:31 do EXPLAIN). Mesmo assim, o certo é rodar `VACUUM (ANALYZE) edital` logo depois de uma migração que reescreve a tabela, ou incluí-lo no roteiro do deploy. O ANALYZE também atualiza as estatísticas das colunas novas, e sem elas o planejador estima no escuro.
3. **Depois do VACUUM, a consulta ficou em 4,6 ms contra 2,5 ms.** É ruído nessa escala, e a forma do plano é a mesma. O filtro de modalidade virou `fonte <> 'pncp' OR modalidade_id IN (...)`, e o planejador passou a cruzar também o índice de UF no BitmapAnd. Os blocos de heap lidos caíram pela metade (62 contra 127), porque as linhas reescritas ficaram juntas em páginas novas.
4. **O índice novo `(situacao_normalizada, data_encerramento_proposta)` não foi escolhido.** Quase todos os editais estão `aberta` (37 mil de 38 mil), então a primeira coluna não filtra quase nada, e o índice só de prazo dá o mesmo resultado. Ele passa a valer quando houver muitos encerrados, por exemplo depois de meses de coleta ou com a Compesa, que traz os últimos 12 meses com todas as situações. Fica para reavaliar na Task 6, com dados das três fontes.

### Se fosse produção

Com a tabela grande e o sistema no ar, a migração não seria feita numa transação só, porque o `ALTER ... PRIMARY KEY` e o UPDATE de tudo travam a tabela. O roteiro seria:

1. criar as colunas novas como nulas (operação só de catálogo);
2. preencher em lotes, com commit a cada lote;
3. criar o índice único novo com `CREATE UNIQUE INDEX CONCURRENTLY`;
4. trocar a chave numa janela curta com `ALTER TABLE ... ADD PRIMARY KEY USING INDEX`;
5. rodar `VACUUM (ANALYZE)` no fim.

Nesse meio-tempo, o código teria de aceitar os dois formatos de id.

## Duplicatas entre o PNCP e as fontes próprias

Conferido em 2026-11-26, só leitura, no banco local (PNCP: 38.382 editais publicados de 27/10 a
25/11/2026, modalidades 4 a 7; Sanepar: 92; Compesa: 283, aberturas de 26/11/2025 a 24/11/2026).

| Órgão | CNPJ | No PNCP | Sobreposição com a fonte própria |
|---|---|---|---|
| Compesa | 09769035000164 | 0 editais | nenhuma |
| Sanepar | 76484013000145 | 67 editais, todos `Pregão - Eletrônico` | nenhuma |

- **Compesa:** nenhum edital do PNCP com o CNPJ 09.769.035/0001-64, nem com `orgao_nome` contendo
  "COMPESA" ou começando por "COMPANHIA PERNAMBUCANA" (o único "Companhia Pernambucana" é a Copergás,
  CNPJ 41025313000181, 3 editais). O CNPJ foi confirmado fora do banco (cadastro da Receita, sede
  em Recife). Como o PNCP não traz a Compesa nas modalidades coletadas, não há o que deduplicar: o
  coletor só passa a gravar `orgao_cnpj = 09769035000164` nos editais da Compesa, para que um
  cruzamento futuro seja por CNPJ.
- **Sanepar:** os 67 editais do PNCP são pregões (compras e serviços comuns: material de laboratório,
  locação de detectores, TI). Os 92 da fonte própria são OE (obras e engenharia, `LICITACAO` e
  `LICITACAO ELETRONICA`). Cruzando por data de encerramento no mesmo dia, os pares têm objetos sem
  relação ("AQUIS DE MATERIAL PARA CROMATOGRAFIA" contra "EXECUCAO DE OBRAS DE AMPLIACAO DO SISTEMA
  DE ESGOTO"); pelos primeiros 40 caracteres do objeto, 0 coincidências.

**Decisão:** sem sobreposição, nenhuma regra de exclusão no `filtrar` (a ideia era esconder do PNCP
os CNPJs cobertos por portal próprio). Se um dia o PNCP passar a trazer OE da Sanepar ou licitações
da Compesa, a regra entra com uma lista de CNPJs cobertos fora do `filtro.toml` das linhas e UFs.

## Retenção das páginas brutas

Cada retrato grava todas as páginas (a Sanepar, umas 100 por rodada com os detalhes). Depois de um
retrato concluído e registrado, `limpar_brutos` apaga as páginas dos retratos mais antigos da
mesma fonte: ficam as dos 3 concluídos mais novos e as dos 10 em falha mais novos (a falha é o que
se quer diagnosticar). As linhas de `coleta_retrato` ficam todas. O log é `brutos_removidos`.

## A Compesa "não respondia" da AWS: era o nosso firewall (etapas 4a e 6d)

Na primeira rodada na nuvem, o portal da Compesa deu `ConnectTimeout` duas vezes seguidas a partir de us-east-2, e da conexão do Augusto, no Brasil, respondeu em 0,6 s. A primeira leitura foi bloqueio por origem do IP, e a Compesa saiu do agendamento (PR #10).

Estava errado. Em 27/11/2026 o portal (`portalscl.compesa.com.br:8743`) e a nuvem dela responderam de 58 de 59 servidores do check-host.net, inclusive nos EUA. A causa era a regra de saída do security group do coletor, que só liberava 443 e 5432: a porta 8743 do portal era descartada na saída, e o `ConnectTimeout` é exatamente o sintoma de pacote descartado. A regra `coletor_compesa` libera a 8743, e a Compesa voltou aos agendamentos de coleta (`sanepar,compesa`) e de análise.

Lição: um timeout de conexão é ambíguo (quem descartou, nós ou eles?). Antes de culpar o outro lado, confira a saída do próprio lado e teste de uma terceira origem.
