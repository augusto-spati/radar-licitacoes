# Copasa: pré-requisitos do coletor (verificado em 2026-11-29)

Amostras reduzidas fora do repositório, em `%TEMP%\claude\...\scratchpad\copasa-amostras\` (comunicado de 17/06/2026, página "Processos Licitatórios", modal do Portal de Compras, órgão no PNCP, consultas 204, trecho do relatório mensal de contratos com CNPJ mascarado, topo do ato de julgamento da CPLI 05.2025/7005, log das requisições). Foram 27 GET com curl (UA `radar-licitacoes-estudo (github.com/augusto-spati/radar-licitacoes)`, 3 s ou mais entre elas, sem cookie, sem login): 3 a `www.copasa.com.br`, 9 a `wwwapp.copasa.com.br`, 1 a `www2.copasa.com.br`, 2 a `hub.copasa.com.br`, 10 ao PNCP e 2 tentativas ao `web.archive.org` que não chegaram ao servidor. Mais 9 cargas de página num navegador (Playwright, só leitura) para achar os links do portal WebSphere, que monta o menu por JS. Nenhum POST, nenhum formulário, nenhum cadastro.

**Resultado do estudo: não há o que coletar, e o coletor não foi implementado.** É o mesmo caso da Sabesp. A premissa do pedido ("estatal, Lei 13.303, portal próprio") deixou de valer: a Copasa foi privatizada em 16/06/2026 (oferta secundária de R$ 8,4 bilhões na B3; a Equatorial ficou com 30% como investidora de referência e o Estado de Minas caiu de 50,03% para 5,03%, com *golden share*). No dia seguinte, 17/06/2026, a Copasa publicou no Portal do Fornecedor um comunicado: as licitações em andamento ficaram **suspensas**, as agendadas e as com sessão iniciada **podem ser revogadas**, e "eventuais convites para participação em novos processos poderão ser encaminhados diretamente aos fornecedores selecionados". A página "Licitações" do site está vazia, o Portal de Compras (SAP SRM) exige login, e o PNCP não tem nenhuma contratação do CNPJ. As opções estão na seção 5.

## 1. Termos de uso, privacidade e robots.txt
- **robots.txt**: `www.copasa.com.br/robots.txt` devolve 404 (IBM HTTP Server), `wwwapp.copasa.com.br/robots.txt` devolve 404 (IIS, "O recurso que você está procurando foi removido...") e `www2.copasa.com.br/robots.txt` devolve 404.7 (extensão negada pelo IIS). Não há restrição declarada nem `Crawl-delay`. O `hub.copasa.com.br/robots.txt` (WordPress) só bloqueia `/wp-admin/`.
- **Termos de uso**: não localizados. As páginas internas do portal WebSphere (HCL DX) que poderiam tê-los estão quebradas (ver 3a). NÃO VERIFICADO que não existam.
- **Bloqueio de borda**: nenhum. Diferente da Sabesp, o curl com o UA do projeto recebeu 200 em todos os hosts da Copasa; não há Akamai nem captcha.
- Os documentos que ainda estão no ar são publicidade de licitação de quando a Copasa era estatal. O relatório mensal de contratos traz CPF/CNPJ do contratado (CPF em contratos com pessoa física); as amostras foram mascaradas.

## 2. PNCP e CNPJ
- **CNPJ: 17.281.106/0001-03**, no rodapé do Portal do Fornecedor. No PNCP o órgão existe (`/api/pncp/v1/orgaos/17281106000103`): "COMPANHIA DE SANEAMENTO DE MINAS GERAIS COPASA MG", natureza jurídica 2038 (sociedade de economia mista), `poderId: N`, `esferaId: N`, `validado: true`, incluído e validado em **13/05/2026**, um mês antes da privatização, e nunca atualizado.
- **Consulta por CNPJ** (`/api/consulta/v1/contratacoes/publicacao?...&cnpj=17281106000103`): **204 (vazio)** de 01/11 a 29/11/2026 nas modalidades 6 (pregão eletrônico), 4 (concorrência eletrônica) e 8 (dispensa), e de 01/05 a 29/11/2026 nas modalidades 6, 4, 8 e 13 (leilão eletrônico). As respostas levaram de 2 a 20 s.
- **Busca** (`/api/search/?q=17281106000103&tipos_documento=edital` e `q=copasa`): conexão encerrada (reset) nas duas tentativas. NÃO VERIFICADO por essa rota.
- Conclusão: a Copasa nunca publicou contratação no PNCP. Como estatal, ela seguia a Lei 13.303 e o próprio Regulamento de Contratações, fora da Lei 14.133; o cadastro de maio parece ter sido feito sem uso.

## 3. Estrutura

### 3a. Site institucional (`www.copasa.com.br/wps/portal/internet/`)
- HCL Digital Experience (antigo IBM WebSphere Portal). A raiz devolve um HTML de 762 bytes que redireciona por JS para `/wps/portal/internet/`. As URLs internas têm estado codificado (`!ut/p/z1/...`), e o menu é montado por JS.
- **"Licitações"** (`/wps/portal/internet/licitacoes-e-compras/licitacoes`, GET 200, 34 KB): a coluna de layout da página está **vazia**, sem nenhum portlet, e no navegador o conteúdo fica em `${loading}`. **"Fornecedores"** mostra "Configuração inválida localizada. Entre em contato com o administrador." Não há lista de licitações no site institucional.
- O meta CSP das páginas libera `connect-src https://www2.copasa.com.br`, mas nenhuma chamada a esse host apareceu na página de licitações.

### 3b. Portal do Fornecedor (`wwwapp.copasa.com.br/servicos/RDC/Rdc/`)
ASP.NET MVC no IIS, HTML de servidor (6 a 27 KB), sem JS para o conteúdo, sem cookie obrigatório. GET simples funciona. Cartões:
- **Portal de Compras**: abre um modal com o comunicado de 17/06/2026 (imagem `Imagens/Comunicado_Licitacao_2026.png`) e o link `srm.copasa.com.br/SAP/BC/NWBC`, o SAP SRM, descrito como "ambiente eletrônico para participação de **fornecedores convidados**". Exige login. Não acessei.
- **Processos Licitatórios** (`/Rdc/ProcessosLicitatorios`, "regidos pela Lei 13.303/2016"): **um único processo**, `05.2025/7005`, com dois PDFs abertos em `/_Documentos/ProcessosLicitatorios/`: o edital (`0520257005.pdf`, não baixado) e o "Ato de Julgamento e Encerramento" (569 KB, PDF 1.7 com filtro Crypt, mas o texto sai com `pdftotext`, `Last-Modified` de 17/11/2026). Pelo ato, de 12/05/2026, a CPLI 05.2025/7005 (17 ETEs compactas *turn-key*) foi **encerrada sem vencedor** (inabilitação e preço incompatível). Não há lista paginada, filtro, situação nem datas estruturadas: é uma página de texto com `<details>`.
- **Contratações** (`/Rdc/Contratacoes`): relatório mensal em PDF (`/_Documentos/Contratos_Copasa_<mes><aa>.pdf`), de 11/2022 a **04/2026**. O último é anterior à privatização; não há maio a novembro de 2026 (julho de 2025 também falta).
- **Credenciamento** (`/RDC/Credenciamento`): o mais recente é o 15.2026/5001 (verificador independente do contrato de concessão BH), já com ata; os outros são de 2024, 2018 e 2017. Downloads por GET (`/Credenciamento/Download?IdArquivo=<guid>`).
- **Alienação de bens** aponta para leiloeiros externos (`mgileiloes.com.br`) e para `servicos/PortalLeiloes/`. Fora do escopo do radar.
- O ato da CPLI diz que as peças recursais estão "no site da COPASA MG (www.copasa.com.br => Portal de Compras)". Ou seja, o processo completo morava no SAP SRM, com login, mesmo antes da privatização.

### 3c. Copasa HUB (`hub.copasa.com.br`)
WordPress com os editais de inovação (CPSI, chamamento público Copacademy). Não é engenharia de saneamento; não aprofundei.

### Lista, detalhe, download e identificador
- **Lista de abertas**: não existe publicamente. O que havia (a página "Licitações" do WebSphere) está vazia, e o processo corre no SAP SRM com login.
- **Detalhe**: só o da página de texto "Processos Licitatórios" (número `NN.AAAA/NNNN`, nome do arquivo). Sem objeto, datas, situação, valor nem município estruturados.
- **Edital**: PDF aberto por GET quando publicado no Portal do Fornecedor (`/_Documentos/ProcessosLicitatorios/<numero sem ponto e barra>.pdf`), hoje só para um processo encerrado.
- **Identificador**: o número CPLI (`05.2025/7005`, `05.2026/0031`), que aparece também no relatório mensal de contratos.

## 4. Volume, resultados e riscos
- **Volume de abertas: 0 visíveis.** O comunicado suspendeu tudo o que estava em andamento em 17/06/2026, e desde então não apareceu nenhum processo novo em lugar público (Portal do Fornecedor, PNCP, site institucional). Não dá para medir o que a Copasa contrata hoje por convite.
- **Relevância antes da privatização (referência)**: no relatório de 04/2026, 41 das cerca de 241 linhas eram contratos vindos de licitação pela Lei 13.303 (o resto eram aditivos e contratações diretas). Entre eles há exatamente o recorte do radar, por exemplo "serviços comerciais de cortes e religações de água, substituições de hidrômetros e verificação de fraudes em cavaletes e hidrômetros" (Gerência Regional de Ubá, 24 meses, R$ 4,57 milhões, licitação 05.2026/0031). A Copasa era uma boa fonte, e deixou de ser pública.
- **Vencedor e valor**: publicados, mas só como **relatório mensal em PDF** (contratado, CPF/CNPJ, objeto, data de assinatura, prazo, valor, número do processo SAP, número da licitação, modalidade e enquadramento legal), e esse relatório parou em 04/2026. O ato de julgamento da CPLI traz o resultado em texto.
- **Riscos de qualquer tentativa**: (1) a lista e os detalhes reais estão no SAP SRM com login de fornecedor cadastrado (CNPJ), fora das regras; (2) o comunicado diz que os novos processos podem ser por convite direto, sem publicidade; (3) o Portal do Fornecedor ainda diz "regidos pela Lei 13.303/2016", mas a lei deixou de se aplicar quando o Estado perdeu o controle (NÃO VERIFICADO se a Copasa adotou regulamento privado público); (4) o WebSphere está meio quebrado, e um layout novo (ou um site novo da Equatorial) pode aparecer sem aviso.

## 5. Opções para decidir
1. **Não fazer a fonte Copasa** (recomendada). Não há licitação pública aberta para coletar: custo zero, nenhum risco. Registrar no radar que a Copasa (e a Copanor, subsidiária dela; NÃO VERIFICADO em separado) saiu das fontes públicas em 17/06/2026, como a Sabesp em 2024.
2. **Vigiar por GET a página "Processos Licitatórios" e o comunicado** (custo pequeno: 2 GET por semana, sem lista nem reconciliação). Serviria só para saber se a Copasa volta a publicar processos ali. Não alimenta o radar de abertas.
3. **Histórico pelo relatório mensal de contratos** (custo médio: PDF de 600 KB com tabela em layout, CPF/CNPJ que não pode ser republicado). Dá vencedor e valor de 11/2022 a 04/2026, útil para a etapa de histórico e para mapear quem ganha serviços comerciais e de redes em Minas. Não traz nada novo depois de 04/2026.
4. **Cobrir o saneamento mineiro por outras fontes públicas**: os SAAEs e autarquias municipais de Minas que não são Copasa e as empresas municipais (Cesama de Juiz de Fora, que publica no Portal de Compras Públicas, por exemplo). Também as concessões regionais que o Estado vai licitar (bacia do Rio Doce, edital previsto para 2027, segundo o Diário do Comércio). Pede estudos próprios.
5. **Participar como fornecedor convidado**: cadastro no SAP SRM da Copasa, com CNPJ e login. É decisão de negócio do Augusto, não de coletor, e está fora das regras do estudo.

Custo de um coletor de abertas: nenhum a fazer (opção 1). Opção 2 pequena, opção 3 média.
