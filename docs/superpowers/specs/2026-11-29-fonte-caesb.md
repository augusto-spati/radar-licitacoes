# Caesb: pré-requisitos do coletor (verificado em 2026-11-29)

Amostras reduzidas e anonimizadas fora do repositório, em `%TEMP%\claude\...\scratchpad\caesb-amostras\` (robots.txt, um cartão da lista, o objeto `process` e os documentos de dois detalhes com os nomes de servidores trocados por `<anonimizado>`, cabeçalhos do download do edital, um item do PNCP, o formulário POST do site antigo e o log das requisições). Foram 29 requisições GET com curl (UA `radar-licitacoes-estudo (github.com/augusto-spati/radar-licitacoes)`, 3 s ou mais entre elas, sem cookie, sem login): 4 a `www.caesb.df.gov.br`, 3 a `www2.caesb.df.gov.br`, 9 ao PNCP (uma sem resposta), 12 a `www.portaldecompraspublicas.com.br` e 1 a `arquivos.portaldecompraspublicas.com.br` (só o primeiro KB, com `Range`). Mais 3 cargas de página num navegador (Playwright, só leitura, contexto isolado), para descobrir como a busca monta a URL e quais são os valores do filtro de status. Nenhum POST, nenhum cadastro.

**Resultado do estudo: viável só com GET, e o coletor não foi implementado.** Desde 2025 a Caesb faz as licitações da Lei 13.303 (modalidade "RCE – Regime de Contratação Estatal", série `LC nnn/aaaa`) no **Portal de Compras Públicas** (PCP, `portaldecompraspublicas.com.br`, empresa privada). Essas licitações **não vão para o PNCP**. O PNCP só tem os pregões que a Caesb ainda faz no Compras.gov.br (27 em 2026, todos de bens), e esses o radar já coleta. Lista e detalhe do PCP são HTML de servidor (Next.js), por GET, sem bloqueio, e o edital baixa por GET. Há duas decisões para o Augusto: o `robots.txt` do PCP (seção 1) e o site antigo da Caesb, que só lista por POST (seção 3c). As opções estão na seção 5.

## 1. Termos de uso, privacidade e robots.txt
- **Caesb** (`www.caesb.df.gov.br/robots.txt`, Yoast/WordPress 7.1): `User-agent: *` com `Disallow:` vazio, ou seja, libera tudo. `www2.caesb.df.gov.br/robots.txt` (Joomla padrão) bloqueia só as pastas do sistema (`/administrator/`, `/components/`, `/media/` etc.) e não bloqueia `/component/licitacaolist/`. Nenhum dos dois tem `Crawl-delay`.
- **PCP** (`www.portaldecompraspublicas.com.br/robots.txt`): `Allow: /`, mas com `Disallow` para parâmetros de busca: `*?ttCD_CHAVE=*`, `*?v=*`, `*?rdCampoPesquisado=*`, `*Busca=*`, `*Objeto=*`, `*Orgao=*`, `*Abertura=*`, `*Publicacao=*`, `*OrderBy=*`.
  - A busca atual usa `orgao=` em minúsculas. A RFC 9309 diz que a comparação de caminho diferencia maiúsculas, então ao pé da letra `orgao=` não está bloqueado. Mas a intenção provável da regra é não deixar robô varrer resultados de busca. As maiúsculas parecem herança do sistema antigo (`ttCD_CHAVE`, `rdCampoPesquisado`). **Decisão do Augusto.**
  - Há um caminho que evita a dúvida: filtrar só por `uf=100153&status=1` (DF, recebendo propostas, sem `orgao=`) e separar a Caesb pelo "Comprador" de cada cartão. Quantas páginas isso dá para o DF inteiro: NÃO VERIFICADO.
  - Os downloads respondem com `x-robots-tag: noindex, nofollow`. Isso fala de indexação, não de acesso.
  - **Decisão do Augusto (29/11/2026): sem `orgao=`.** O coletor lê `uf=100153&status=1` e separa a Caesb pelo comprador (o id do órgão no slug, `-5179`, ou a razão social exata).
- **Host dos arquivos** (`arquivos.portaldecompraspublicas.com.br/robots.txt`, lido na revisão do PR #66): `User-agent: *` / `Disallow: /`. O estudo só tinha olhado o `robots.txt` do `www` e o `x-robots-tag`.
  - **Exceção aprovada pelo Augusto em 29/11/2026, no mesmo molde da exceção da DAE:** o `robots.txt` do host dos arquivos proíbe tudo; o Augusto autorizou em 29/11/2026 pelo volume baixo (uns 15 a 25 editais relevantes por ano), com limite de 5 por rodada e 3 s entre downloads. Só o documento do tipo "Edital" (o ZIP) dos editais abertos da Caesb que passam no filtro, com o User-Agent do projeto, e nunca de novo o que já foi baixado (o id na URL é o sha256 do arquivo; os documentos gravados voltam do armazém). `MAX_ZIPS_POR_RODADA` e `PAUSA_CAESB_S` em `src/radar/analise/arquivos_caesb.py`. Cada arquivo tem **uma** tentativa (sem retentativa nem redirect, então o teto de 5 conta requisições), e um 403 ou 429 para todos os downloads da rodada. Toda tentativa fica em `documento_edital`: os documentos tirados do ZIP, ou, se não saiu documento (ZIP sem PDF/Word, mais de 60 MB, erro HTTP), uma linha com a URL do ZIP, a data e o motivo (`falha`, `grande_demais`, `nao_pdf`; sequencial a partir de 901). Uma URL com qualquer linha nunca é baixada de novo.
- **Termos de uso**: o PCP não tem (`/termos-de-uso` dá 404). O "Aviso de Privacidade" (`/aviso-privacidade`) não fala em acesso automatizado: procurei "automatiz", "raspag", "scrap", "robô", "crawler", "bot", "extração" e "reprodu", sem resultado. O site da Caesb tem só a "Política de Privacidade dos Apps". NÃO VERIFICADO que não exista outro texto.
- O PCP anuncia "Integração via API para Parceiros e Compradores". É contrato com credencial, fora das regras deste estudo.
- Os dados são publicidade obrigatória (Lei 13.303 e RILC 2025 da Caesb). Atenção: o detalhe traz nomes de servidores (pregoeiro, autoridade competente, apoio) e o histórico da sessão traz nomes de empresas. O coletor não deve guardar os nomes de pessoas (as amostras foram anonimizadas).

## 2. PNCP e CNPJ
- **CNPJ: 00.082.024/0001-37**, que aparece no rodapé de `www.caesb.df.gov.br`. No PNCP o órgão existe (`/api/pncp/v1/orgaos/00082024000137`): "COMPANHIA DE SANEAMENTO AMBIENTAL DO DISTRITO FEDERAL", `esferaId: N`, `validado: true`, incluído em 20/02/2024.
- **Consulta por CNPJ** (`/api/consulta/v1/contratacoes/publicacao?...&cnpj=00082024000137`):
  - modalidade 6 (pregão eletrônico), 01/01 a 29/11/2026: **27 contratações**, de `00082024000137-1-000001/2026` (08/01) a `-000030/2026` (22/10). Todas com amparo "Lei 14.133/2021, Art. 28, I", situação "Divulgada no PNCP" e `linkSistemaOrigem` no Compras.gov.br (`cnetmobile.estaleiro.serpro.gov.br/...compra=97420005900...`). São todas de bens: motobombas, hidrômetros, ferramentas, concreto, EPI, laboratório;
  - modalidade 6, 01/11 a 29/11/2026: 204 (vazio);
  - modalidades 4 (concorrência eletrônica), 5 (concorrência presencial) e 8 (dispensa), 01/08 a 29/11/2026: 204;
  - contratos (`/api/consulta/v1/contratos?cnpjOrgao=...`, 2026): 204.
- **A busca** (`/api/search/?q=caesb&tipos_documento=edital`) fechou a conexão sem resposta, e não repeti.
- **As licitações do PCP não estão no PNCP.** Em novembro o PCP publicou as LC 187 a 199/2026, e o PNCP não tem nada da Caesb no mês em nenhuma das modalidades consultadas. As outras modalidades do PNCP (1 a 3, 7, 9 a 13) não foram consultadas: NÃO VERIFICADO, mas nada indica que elas estejam lá. No PCP o arquivo do edital tem `codigoPncp: 2`, um campo de integração, mas o envio não acontece para RCE.
- Conclusão: o radar já cobre a parte da Caesb que fica no Compras.gov.br (pregões de bens, 27 por ano). O que interessa ao radar (serviços e obras de engenharia, pela Lei 13.303) fica só no PCP. Uma fonte própria é o único caminho para essa parte.

## 3. Estrutura

### 3a. Onde a Caesb publica
- `www.caesb.df.gov.br/fornecedores/` é o Portal de Fornecedores (WordPress e Elementor). `/novo-portal-de-licitacoes/` diz: "Em 2025, além da migração para o Portal de Compras Públicas, elaboramos e aprovamos o novo RILC" e "Todos os editais, prazos e comunicados ficam disponíveis no Portal de Compras Públicas".
- O menu ainda tem links para outros sistemas:
  - a "Pesquisa" do site antigo (`www2.caesb.df.gov.br/component/licitacaolist/`, seção 3c);
  - a "Pesquisa Compras Net" (Compras.gov.br, os pregões que estão no PNCP);
  - "Esclarecimentos/Impugnações" (`sistemas.caesb.df.gov.br/gelic/...licitacoesPublico.xhtml`, JSF, não lido);
  - contratos (`sistemas.caesb.df.gov.br/gcto/...`) e atas de registro de preço (`/glog/...`), não lidos.
- Os cartões "Licitações Especiais", com oportunidades do BID e do KfW, apontam para o site antigo (`licitacao_tipo=8` e `20`, `licitacao_situacao=4`).
- Os editais avisam que o resultado também sai "no site da Caesb" ("Acompanhem o Aviso de Resultado que será publicado no site da Caesb"). Onde, NÃO VERIFICADO.

### 3b. Portal de Compras Públicas (onde estão as abertas)
**Sem JS e sem bloqueio para o curl.** Next.js com React Server Components, `nginx`, HTML de servidor com 150 a 215 KB por página. Os dados também vêm em JSON dentro dos `self.__next_f.push([1,"..."])` da própria página. Nenhum 403 nem 429, e nenhum cookie foi pedido.

**Lista** `/processos?filtroEspecial=0&pagina={N}&orgao=Companhia+de+Saneamento+Ambiental+do+Distrito+Federal+-+CAESB&uf=100153[&status=1]` (GET)
- É a URL que o próprio detalhe usa no breadcrumb. O campo "Órgão" da busca faz `?filtroEspecial=&pagina=1&orgao=caesb`, que dá o mesmo resultado.
- **Filtros**, todos por GET (`initialFilters` no RSC): `objeto`, `processo`, `orgao`, `uf` (DF = `100153`), `municipio`, `status`, `modalidade` (RCE = `18`), `realizacao`, `julgamento`, `dataInicial`, `dataFinal` e `tipoData`. O combobox Status tem "Em Andamento", "Em Republicação", "Finalizado", "Iminência de deserto" e "Recebendo Propostas". Só o código de "Recebendo Propostas" foi visto (`status=1`); os outros: NÃO VERIFICADO.
- **Paginação**: `pagina=N` começa em 1, com 12 cartões por página e o contador `<p>…200<!-- --> registros`. Sem status: 200 registros em 17 páginas, e a página 17 tem 8 cartões, terminando em LC 001/2026 (22/01/2026). O número redondo e o fato de 2025 não aparecer sugerem um teto de 200 na busca. NÃO VERIFICADO; com `status=1` o teto não importa.
- **Ordem**: abertura das propostas, decrescente. Empates na mesma data trocam de ordem entre cargas (LC 194 e 197 inverteram entre o navegador e o curl). Ler todas as páginas, sem parar cedo.
- **Cartão**: número (`Nº do Processo: LC 187/2026`, às vezes sem espaço: `LC198/2026`), selo de situação, objeto inteiro (com `line-clamp` só no CSS), "Abertura das Propostas: dd/mm/aaaa às HH:MM", modalidade ("RCE-Regime de Contratação Estatal" ou "Chamamento Público"), comprador e link `ACESSAR PROCESSO`. O valor não aparece no cartão.
- Selos vistos: "Recebendo propostas", "Sessão pública iniciada", "Encaminhado para adjudicação/Homologação", "Processo Finalizado" e "Processo deserto / Fracassado".

**Detalhe** `/processos/df/companhia-de-saneamento-ambiental-do-distrito-federal-caesb-5179/{sigla}-{numero}-{ano}-{ano}-{codigoLicitacao}` (GET; amostras 522538 = LC 187/2026, aberta, e 449395 = LC 007/2026, finalizada)
- A sigla mostra o julgamento: `rcrmp` é menor preço, `rcrmd` é maior desconto, `cred` é credenciamento ou chamamento.
- O objeto `process` no RSC tem:
  - `codigoLicitacao`, `numeroProcesso`, `resumo` (o objeto), `razaoSocialComprador`, `cidadeEstadoComprador` ("Brasília"), `tipoLicitacao` e `tipoJulgamento`;
  - `codigoModalidadeLicitacao: 18`, `leiDasEstatais13303: true` e `legislacaoAplicavel` ("Lei nº 13.303 …");
  - `statusProcesso` (`{codigo: 1, "Recebendo Propostas"}`, `{codigo: 7, "Processo Finalizado"}`);
  - datas: `dataHoraPublicacao`, `dataHoraInicioRecebimentoPropostas`, `dataHoraFinalRecebimentoPropostas`, `dataHoraAbertura`, `dataHoraLimiteImpugnacoes` e `dataHoraLimiteEsclarecimentos`;
  - `origemRecurso` e os nomes de servidores (não guardar).
- **Valor**: fica no item ou lote (`valorReferencia`, `melhorLance`, `exibirValorReferencia`). Com a licitação aberta, `exibirValorReferencia: false` e `valorReferencia: null` (orçamento sigiloso, como permite a 13.303). Na LC 007/2026, finalizada, aparece `valorReferencia: 7379198.93` e `melhorLance: 30.01`. Esse lance é **percentual de desconto**, porque o julgamento é por maior desconto. O valor só pode ser lido junto com `tipoJulgamento`.
- **Município**: sempre Brasília/DF no comprador. A região administrativa só aparece no objeto ("no Lago Sul/DF", "Vila Estrutural/DF").
- **Documentos** (`documentosProcesso`): `nome`, `tipo` (`Edital`, `Documento Anexo`, `Documento`, `Relatorio`), `dataHora` (`dd/mm/aaaa-HH:MM:SS`), `url` e `tipoDownLoad`.
  - Com `tipoDownLoad: 0` o arquivo é estático, em `https://arquivos.portaldecompraspublicas.com.br/v1/download/{hash sha256}`.
  - Com `tipoDownLoad: 2` é um relatório gerado (`url: null`, `parametros: "Vencedor,449395"`, `"Homologacao,449395"`, `"PedidoEsclarecimento,522538"`). Como esse relatório baixa (GET ou POST), NÃO VERIFICADO: não cliquei.
- **Histórico da sessão** ("Andamento do processo", só no HTML): mensagens do sistema e do pregoeiro, com data e hora. Exemplos: "O item 0001 foi homologado…" e "foi habilitado e declarado vencedor o fornecedor …".

**Edital**
- **Aberto, por GET, sem login nem identificação.** `Edital e Anexos.zip` da LC 187/2026: HTTP 206 com `Range: bytes=0-1023`, `content-type: application/zip`, `content-range: …/11491598` (**11,5 MB**), `accept-ranges: bytes` e `content-disposition: attachment; filename="Edital e Anexos.zip"`. O arquivo começa com `PK\x03\x04`.
- É um ZIP, não um PDF. Ele passa do teto de 10 MB usado na DAE, e a análise teria de abrir o ZIP para achar o edital. Como o servidor aceita `Range`, daria para ler só o diretório central do ZIP (fim do arquivo) e baixar só o PDF do edital. NÃO TESTADO.

**Identificador**: `codigoLicitacao` (522538), que está no fim da URL do detalhe e é único no portal inteiro. Usar como id `CAESB-{codigoLicitacao}`, com `numeroProcesso` normalizado (`LC 187/2026`) como rótulo. O `codigoLicitacao` não depende do slug, mas a URL depende, então a URL deve ser montada com o slug lido da lista.

### 3c. Site antigo `www2.caesb.df.gov.br` (Joomla, só POST)
- `/component/licitacaolist/?view=licitaes&grupolicitacao=0` mostra o formulário "Pesquisa de Licitações" (`form#licitacao_form method="post"`, com token Joomla oculto). Tipos: LC, BID, KFW, LF, LA, LC combinada, PE, ChP e CoE. Situações: 4 Sessão de Abertura Agendada, 1 Em Andamento, 2 Concluída, 3 Suspensa, 6 Fracassada, 7 Deserta, 8 Revogada, 9 Cancelada, 10 Anulada e 11 Aguardando Manifestação de Interesse.
- O GET com `licitacao_situacao=4`, igual aos links do site novo, devolve só o formulário. Um script preenche os campos e faz `j("#licitacao_form").trigger('submit')`, ou seja, **a lista só vem por POST**. Não fiz nenhum POST.
- É ali que ficam as licitações do BID e do KfW (os cartões de "Licitações Especiais"), que costumam ser obras grandes de saneamento. Quantas estão abertas hoje e se elas também passam pelo PCP: NÃO VERIFICADO.

### Mapa de situação (se um coletor for feito)
| Sinal no PCP | Situação normalizada |
|---|---|
| `statusProcesso.codigo = 1` / selo "Recebendo propostas" | `aberta` |
| "Sessão pública iniciada", "Em Andamento", "Encaminhado para adjudicação/Homologação" | `em_julgamento` |
| `codigo = 7` / "Processo Finalizado" | `encerrada` |
| "Processo deserto / Fracassado", "Iminência de deserto" | `encerrada` (deserta ou fracassada) / `aberta` |
| "Em Republicação" | `aberta` (inferência; NÃO VERIFICADO) |

Atenção: o filtro `status=1` também devolveu o ChP 002/2026 com o selo "Sessão pública iniciada" e abertura em 27/04/2026. O credenciamento fica aberto o tempo todo, então vale conferir o selo de cada cartão e não confiar só no filtro.

### Formatos de data
- Lista: `dd/mm/aaaa às HH:MM` ("Abertura das Propostas").
- Detalhe (RSC): ISO sem fuso (`2026-12-02T09:00:00`), em hora de Brasília. Documentos: `dd/mm/aaaa-HH:MM:SS`.
- Para o radar: `data_publicacao` vem de `dataHoraPublicacao`, `data_abertura_proposta` de `dataHoraInicioRecebimentoPropostas` e `data_encerramento_proposta` de `dataHoraFinalRecebimentoPropostas` (um minuto antes de `dataHoraAbertura`).

## 4. Volume, histórico e riscos
- **Abertas hoje** (`status=1`, 2 páginas): **14**, das LC 187 a 199/2026 mais o ChP 002/2026. Das 14, **1 é de engenharia de saneamento** no recorte do radar: a LC 187/2026, manutenção do sistema de telemetria de macromedidores, válvulas auto-operadas e transmissores de pressão, com abertura em 02/12. A LC 198/2026 (materiais de PVC) é só fornecimento de material. As outras são bens e serviços gerais: notebooks, aerolevantamento, reagentes, peças, óleo, componentes de veículo e arrecadação bancária.
- **Ritmo**: cerca de 200 processos LC no PCP em 2026, uns 17 por mês. Nas 32 linhas lidas (páginas 1, 6 e 17), 3 ou 4 são serviço ou obra de engenharia: LC 007/2026, implantação de redes coletoras de esgoto no Lago Sul (R$ 7,4 milhões de referência); LC 141/2026, perfuração de 20 poços e unidades de tratamento; LC 128/2026, reformas prediais; e a LC 187. Isso dá **algo como 15 a 25 por ano no recorte**. Não achei ligação, vazamento, hidrometria como serviço, leitura, corte e religação nem fraude no período lido. Hidrômetro só aparece como material (LC 124/2026 no PCP e o pregão 27/2026 no PNCP).
- **Vencedor e valor**: publicados. O histórico da sessão nomeia o vencedor ("foi habilitado e declarado vencedor o fornecedor …") e registra adjudicação e homologação com data. O item mostra `valorReferencia` e `melhorLance` depois da sessão (em percentual quando o julgamento é por maior desconto). Há também os relatórios "Vencedores", "Termo de Homologação" e "Ranking nos Itens", cujo download não foi testado. Serve à etapa de histórico, com o cuidado de não guardar nomes de pessoas.
- **Riscos**:
  1. `robots.txt` do PCP com `Disallow` de parâmetros de busca (seção 1);
  2. o layout Next.js muda sem aviso (classes Tailwind, sem `id` estável). O JSON do RSC é mais estável que o HTML, mas é formato interno do framework;
  3. o edital é um ZIP de mais de 10 MB;
  4. o valor fica oculto enquanto a licitação está aberta;
  5. o desempate da ordem não é estável;
  6. o site antigo, com BID e KfW, só funciona por POST;
  7. o PCP é empresa privada e pode passar a exigir login para ver documentos (hoje não exige).
- **Cortesia, se um coletor for feito**: 1 execução por dia; lista com `status=1` (hoje 2 páginas) mais o detalhe só dos `codigoLicitacao` novos ou com selo mudado, umas 5 requisições numa rodada estável; UA do projeto, 3 s entre requisições, parar em 403/429 ou numa página sem "registros".

## 5. Opções para decidir
1. **Coletor PCP só com GET, filtrado por órgão** (recomendada se o Augusto aceitar a leitura de `orgao=` em minúsculas no `robots.txt`). Lista `orgao=…CAESB&uf=100153&status=1`, mais o detalhe para datas, situação e documentos. Custo **pequeno a médio**: o HTML é de servidor e o JSON do RSC tem os campos prontos, mas o parser do RSC é novo no projeto. O desenho serve para outras estatais no PCP (a Cesama, de Juiz de Fora, apareceu na lista geral): uma fonte `pcp` parametrizada por comprador.
2. **Coletor PCP sem `orgao=`**: `uf=100153&status=1` (todo o DF) e o filtro pelo "Comprador" no cartão. Fica longe de qualquer leitura do `robots.txt`, mas lê mais páginas (quantas, NÃO VERIFICADO; uma requisição a mais no estudo responde).
3. **Site antigo (BID/KfW) por POST de leitura**, como foi aprovado para a DAE: o formulário Joomla com `licitacao_situacao=4`. Só vale se houver licitação internacional aberta. Antes, perguntar à Caesb (`licitacao@caesb.df.gov.br`) se as licitações do BID e do KfW também passam pelo PCP.
4. **Não fazer**: o radar continua com os 27 pregões de bens por ano que já vêm do PNCP e perde as LC (serviços e obras), que são o que interessa.

Trabalho futuro, qualquer que seja a opção: a análise (`radar.analise`) teria de ler o ZIP do edital, por inteiro ou por `Range` só no PDF, e o coletor de histórico, o vencedor e o valor do detalhe.
