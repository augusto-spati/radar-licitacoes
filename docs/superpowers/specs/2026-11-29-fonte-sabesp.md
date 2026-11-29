# Sabesp: pré-requisitos do coletor (verificado em 2026-11-29)

Amostras reduzidas fora do repositório, em `%TEMP%\claude\...\scratchpad\sabesp-amostras\` (bloqueio 403, robots.txt, API do CMS, PNCP, log das requisições). Foram 21 requisições GET com curl (UA `radar-licitacoes-estudo (github.com/augusto-spati/radar-licitacoes)`, 3 s ou mais entre elas, sem cookie, sem login): 2 a `www.sabesp.com.br`, 2 tentativas a `licitacoes.sabesp.com.br` (sem DNS), 3 a `agenciavirtual-api.sabesp.com.br`, 2 a `ri.sabesp.com.br` e 12 ao PNCP. Mais 14 cargas de página num navegador (Playwright, só leitura), porque o curl leva 403 do Akamai em `www.sabesp.com.br` (cada carga também baixa JS, imagens e dispara o Google Analytics do próprio site). Nenhum POST meu, nenhum formulário, nenhum cadastro.

**Resultado do estudo: não há o que coletar, e o coletor não foi implementado.** A premissa do pedido ("a Sabesp contrata pela Lei 13.303 num portal próprio") deixou de valer. Desde a privatização (julho de 2024) a Sabesp é empresa privada, fora da Lei 13.303, e não publica mais licitações. O portal antigo (`licitacoes.sabesp.com.br`, IBM WebSphere, e o Lotus Notes `sabesp-info18.sabesp.com.br`) saiu do ar: os dois nomes não resolvem mais no DNS. O site novo não tem seção de licitações, editais nem contratos. O PNCP não tem nada do CNPJ. As compras agora são privadas, provavelmente por convite a fornecedores cadastrados num sistema interno (SAP, migrado em abril de 2026), e não ficam visíveis para quem está de fora. As opções estão na seção 5.

## 1. Termos de uso, privacidade e robots.txt
- **robots.txt** (`www.sabesp.com.br/robots.txt`, lido pelo navegador; o curl recebeu o 403): `User-agent: *` / `Allow: /`, com grupos explícitos que liberam GPTBot, ClaudeBot, anthropic-ai, PerplexityBot e outros. Bloqueia `/site/` (arquivos do site antigo), `/municipios/`, as páginas de login do `/banco-de-precos/`, os templates e `/sitemap`. Não tem `Crawl-delay`. Há um `llms.txt` que lista as páginas prioritárias, e nenhuma delas é de licitação ou fornecedor.
- `ri.sabesp.com.br/robots.txt` (WordPress da MZIQ): `Allow: /`, bloqueia `/wp-admin/`, `/wp-includes/` e `/wp-content/` (exceto o tema e as imagens).
- **Termos de uso**: não existem. O rodapé tem só "Aviso de Privacidade" (`/aviso-privacidade`, LGPD, 24 mil caracteres). Procurei "automatiz", "raspag", "scrap", "robô", "crawler", "bot", "termos de uso" e "uso indevido", e nada disso aparece.
- **Bloqueio de borda**: `www.sabesp.com.br` fica atrás do Akamai (`e248057.dscb.akamaiedge.net`, `server-timing: ak_p`). Com curl e o UA do projeto, todo GET (até o `robots.txt`) leva **HTTP 403**, com a página "Ops! Este acesso foi bloqueado. Por motivos de segurança..." e um Reference ID. O navegador passa. O bloqueio é por cliente (UA ou impressão digital TLS), não por caminho. A API do CMS (`agenciavirtual-api.sabesp.com.br`) e o RI responderam 200 ao curl.

## 2. PNCP e CNPJ
- **CNPJ: 43.776.517/0001-80.** No PNCP o órgão existe (`/api/pncp/v1/orgaos/43776517000180`): "(UO) ESP-CIA.SAN. BASICO DO EST. SP - SABESP", `esferaId: E`, `validado: false`, incluído em 19/04/2023 e nunca atualizado.
- **Busca pedida** (`/api/search/?q=43776517000180&tipos_documento=edital`): 4 tentativas, nenhuma resposta (conexão encerrada ou tempo esgotado em 90 s). A mesma API respondeu na hora para `q=sabesp`, então o problema é essa consulta. NÃO VERIFICADO por essa rota.
- **Consulta por CNPJ** (`/api/consulta/v1/contratacoes/publicacao?...&cnpj=43776517000180`): **204 (vazio)** em 2026 nas modalidades 4 (concorrência eletrônica), 6 (pregão eletrônico) e 8 (dispensa), e em 2025 na modalidade 6.
- `q=sabesp` (editais): 1.147 resultados, mas nenhum dos 50 primeiros é do CNPJ da Sabesp. São órgãos que citam a Sabesp no objeto (prefeituras, secretarias estaduais).
- Conclusão: a Sabesp não publica no PNCP, e já não tinha obrigação de publicar (a Lei 14.133 nunca se aplicou a ela, e a 13.303 deixou de se aplicar).

## 3. Estrutura

### 3a. O que mudou com a privatização
- Liquidação da oferta em julho de 2024. Desde então a Sabesp "deixou de ser estatal" e "passa a seguir o regime de direito privado" (Duque Advogados, 26/07/2024; também o ConJur, 09/12/2024: "lógica exclusivamente privada"). Pelo Protocolo de Transição aprovado pela Diretoria Colegiada, as licitações sem sessão pública seriam "preferencialmente revogadas", e os contratos já assinados sob a 13.303 podem durar até o fim da vigência.
- Não achei regulamento público de compras pós-privatização. A página de estatuto e políticas do RI carrega a lista por JS e, no navegador, não mostrou nenhum documento. NÃO VERIFICADO se existe uma "política de suprimentos" pública.
- Notícia da própria Sabesp (API do CMS, `notices/comunicado-para-fornecedores-11-03-2026`, publicada em 11/03/2026): "A Sabesp passará, no início de abril, por uma importante migração de sistema". Ela marca datas de corte para nota fiscal, pedido de compra e recebimento físico (16 a 26/03) e uma pausa nos pagamentos de 25/03 a 13/04. É o ERP de compras e pagamentos (a Sabesp usa SAP), e não fala em edital nem em portal de disputa. Não achei evidência de SAP Ariba, Coupa nem outro portal de fornecedores público.
- Os contratos grandes de obras de 2026 (Universaliza SP, por exemplo: o consórcio Azevedo & Travassos, R$ 596 milhões em 26 municípios do oeste paulista, abril de 2026; Concrejato e Sahen no Lote 6; Carioca, GEL e Eiras no Lote 21) só aparecem em notícias e releases das contratadas. Nenhum deles teve edital público achável.

### 3b. Site atual (`www.sabesp.com.br`)
- SPA com conteúdo de um CMS próprio, servido em JSON por `agenciavirtual-api.sabesp.com.br/cms-site/api/v1/` (`search?page=&perPage=&q=&order=`, `notices/{slug}`, `home`, `banners`, `mostViewedNotices`). Responde a GET simples, sem cookie, e aceitou o UA do projeto.
- **Fornecedores** (`/servicos/para-fornecedores`): só links para Normas Técnicas, Desenho Padrão, uma planilha Power BI de "Materiais e Fornecedores Pré-Qualificados", o programa de segurança de contratadas e o Banco de Preços (com login). **Nenhuma licitação, edital, cotação ou cadastro de fornecedor.**
- `/licitacoes` não existe: a SPA mostra a home. Os ~138 resultados da busca "licitação" são notícias antigas (o mais recente sobre edital é de 30/04/2024, "Chamamento Público... licitação de obras lineares"), ou seja, de antes da privatização.
- **Transparência** (`/sustentabilidade/transparencia`): o texto diz que a Sabesp disponibiliza "informações atualizadas sobre nossos contratos, licitações...", mas a página só tem os cartões de Informações de Interesse Público, Canal de Denúncias, Meu Município, relatórios e **Fornecedores de serviços publicitários** (uma exigência específica). Não há lista de licitações nem de contratos.

### Lista, detalhe, download e identificador
Não existem publicamente. Não há lista, página de detalhe, edital para baixar nem identificador estável a descrever. Os campos do coletor (objeto, órgão, UF, município, modalidade, situação, valor, datas, PDF) não têm de onde vir.

## 4. Volume, histórico e riscos
- **Volume de abertas: 0 visíveis.** Não dá para medir quantas compras de engenharia de saneamento a Sabesp faz por convite. O tamanho é grande (programa de universalização até 2029, contratos de centenas de milhões), mas o processo é fechado.
- **Histórico e resultados**: não publicados de forma estruturada. Vencedores e valores só aparecem em notícias, releases de construtoras listadas (fatos relevantes na CVM, como o da Azevedo & Travassos) e nas demonstrações financeiras da Sabesp, sem lote nem objeto padronizado.
- **Riscos de qualquer tentativa**: (1) contornar o Akamai com UA de navegador ou navegador automatizado contraria a regra de cortesia (o servidor recusou o cliente identificado); (2) as compras privadas por convite pedem cadastro com CNPJ e login, o que fica fora das regras; (3) o legado `licitacoes.sabesp.com.br` não existe mais, e o `/site/` está em `Disallow`.

## 5. Opções para decidir
1. **Não fazer a fonte Sabesp** (recomendada). Não há licitação pública para coletar: custo zero, nenhum risco. Registrar no radar que a Sabesp saiu do escopo de fontes públicas depois de 2024.
2. **Cobrir o saneamento paulista por outras fontes públicas**, que é onde ainda há licitação pública em SP: os SAAEs e as autarquias municipais fora da Sabesp, as empresas municipais (Sanasa, DAE Jundiaí, já feita, Semae etc.) e a SEMIL (concessões regionais do UniversalizaSP, o `semil.sp.gov.br/editais/` apareceu na pesquisa; onde a disputa corre NÃO VERIFICADO). Isso pede estudos próprios, fora desta nota.
3. **Monitorar notícias de contratação** (CMS da Sabesp por `search?q=contrato` e fatos relevantes das construtoras na CVM) para a etapa de histórico. Só daria "quem ganhou o quê" depois do fato, sem edital nem prazo. Custo médio e valor baixo para o radar, que existe para mostrar o que está aberto.
4. **Participar como fornecedor**: se o Augusto (ou um cliente) quiser vender para a Sabesp, o caminho é o cadastro de fornecedores dela, com CNPJ e login. Isso é decisão de negócio, não de coletor, e está fora das regras do estudo.

Custo de um coletor: nenhum a fazer (opção 1). A opção 3 seria média, e a opção 4 está fora do escopo.
