import type {components} from './api';

export type EditalResumo = components['schemas']['EditalResumoOut'];
export type EditalDetalhe = components['schemas']['EditalDetalheOut'];
export type FonteEdital = components['schemas']['Fonte'];
export type Lista = components['schemas']['ListaOut'];
export type Painel = components['schemas']['PainelOut'];
export type SecaoDoPainel = components['schemas']['SecaoPainelOut'];
export type FalhaColeta = components['schemas']['FalhaColetaOut'];
export type FiltroVeredito = components['schemas']['FiltroVeredito'];
// Triagem do edital (etapa 8b): estado, motivo opcional e quem/quando alterou.
export type Triagem = components['schemas']['TriagemOut'];
export type EstadoTriagem = components['schemas']['EstadoTriagem'];
export type FiltroTriagem = components['schemas']['FiltroTriagem'];
export type Status = components['schemas']['StatusOut'];
// Linhas de serviço e UFs do config/filtro.toml, via OpenAPI (enums da API).
export type Linha = components['schemas']['Linha'];
export type UF = components['schemas']['UF'];
// Análise por IA do edital (etapa 6): veredito, exigências e documentos lidos.
export type Analise = components['schemas']['AnaliseOut'];
export type ItemAnalise = components['schemas']['ItemAnaliseOut'];
export type DocumentoAnalise = components['schemas']['DocumentoAnaliseOut'];
// Ficha "Riscos e pagamento" e prazos do processo: informativos, fora do veredito.
export type RiscoAnalise = components['schemas']['RiscoOut'];
export type PrazoProcesso = components['schemas']['PrazoProcessoOut'];
// Histórico do órgão do edital (etapa 7a): contagens, vencedores, últimas e régua de desconto.
export type Historico = components['schemas']['HistoricoOut'];
export type ContratacaoPassada = components['schemas']['ContratacaoPassadaOut'];
export type Vencedor = components['schemas']['VencedorOut'];
export type Regua = components['schemas']['ReguaOut'];
// Preços de referência por serviço-padrão (etapa 7b): estimado do órgão e contratado (TCE-PE).
export type Precos = components['schemas']['PrecosOut'];
export type ReferenciaPreco = components['schemas']['ReferenciaOut'];
// Pontos contestáveis (catálogo fechado, sem IA): prazo-limite, teses e a minuta por modelo.
export type Contestaveis = components['schemas']['ContestaveisOut'];
export type PontoContestavel = components['schemas']['PontoContestavelOut'];
export type EvidenciaContestavel = components['schemas']['EvidenciaOut'];
export type FundamentoContestavel = components['schemas']['FundamentoPonto'];
export type PrazoContestavel = components['schemas']['PrazoOut'];
// Prioridade da ordenação (etapa 8c): critérios fechados e a preferência de quem usa.
export type Criterio = components['schemas']['Criterio'];
export type Preferencias = components['schemas']['PreferenciasOut'];
// Planilha orçamentária inteira do edital (tabela de custos): linhas na ordem da curva ABC.
export type Planilha = components['schemas']['PlanilhaOut'];
export type LinhaPlanilha = components['schemas']['LinhaPlanilhaOut'];
// Propostas de todas as proponentes da licitação (Sanepar), no detalhe do edital.
export type Proposta = components['schemas']['PropostaOut'];
// "Vai sair": itens do Plano de Contratações Anual (PCA) dos órgãos, antes do edital.
export type VaiSair = components['schemas']['VaiSairOut'];
export type ItemVaiSair = components['schemas']['ItemVaiSairOut'];
export type MotivoPca = components['schemas']['MotivoPca'];
// Encaixe com a empresa (0-100, sem IA; `aderencia` na API): quebra por critério, portas e
// critérios estimados por falta de dado.
export type AderenciaEmpresa = components['schemas']['AderenciaOut'];
// Talvez interesse: fora do filtro de palavras, parecidos com os triados (embeddings).
export type TalvezInteresse = components['schemas']['TalvezOut'];
export type ItemTalvez = components['schemas']['ItemTalvezOut'];
// Contratos do PNCP que vencem na janela (contratos a vencer): vigência efetiva, aditivos e link.
export type ContratosAVencer = components['schemas']['ContratosAVencerOut'];
export type ContratoAVencer = components['schemas']['ContratoAVencerOut'];
// Mapa de prospecção: indicadores de água (SINISA) por município e os do município do edital.
export type Mercado = components['schemas']['MercadoOut'];
export type MunicipioMercado = components['schemas']['MunicipioMercadoOut'];
export type MercadoEdital = components['schemas']['MercadoEditalOut'];
export type OrdenacaoMercado = components['schemas']['OrdenacaoMercado'];
// Avisos dos diários oficiais (Querido Diário, CC-BY 4.0): não são editais.
export type AvisosDiario = components['schemas']['AvisosDiarioOut'];
export type AvisoDiario = components['schemas']['AvisoDiarioOut'];
export type TipoAvisoDiario = components['schemas']['TipoAvisoDiario'];
// Saúde das coletas (uma linha por fonte, com a categoria do problema e nunca o texto do erro)
// e saúde da IA (análises gravadas, por janela e por fonte).
export type SaudeColetas = components['schemas']['SaudeColetasOut'];
export type SaudeFonte = components['schemas']['SaudeFonteOut'];
export type SaudeIa = components['schemas']['SaudeIAOut'];
export type MetricasIa = components['schemas']['MetricasIAOut'];
// Acompanhamento: a etapa depois de "Vamos participar", o quadro e os prazos da semana.
export type Acompanhamento = components['schemas']['AcompanhamentoOut'];
export type EtapaIn = components['schemas']['AcompanhamentoIn'];
export type Quadro = components['schemas']['QuadroOut'];
export type EtapaDoQuadro = components['schemas']['EtapaDoQuadroOut'];
export type CartaoAcompanhamento = components['schemas']['CartaoAcompanhamentoOut'];
export type PrazoDaSemana = components['schemas']['PrazoDaSemanaOut'];
// Checklist do edital: itens livres e sugestões tiradas das exigências da análise.
export type Checklist = components['schemas']['ChecklistOut'];
export type ItemChecklist = components['schemas']['ItemChecklistOut'];
export type SugestaoChecklist = components['schemas']['SugestaoChecklistOut'];
// "Ver depois", anotações e "a análise está errada".
export type Adiamento = components['schemas']['AdiamentoOut'];
export type Anotacao = components['schemas']['AnotacaoOut'];
export type Contestacao = components['schemas']['ContestacaoOut'];
// `trecho` tem padrão ("") na API; o tipo gerado o marca como obrigatório, e aqui ele é opcional.
export type ContestacaoIn = Omit<components['schemas']['ContestacaoIn'], 'trecho'> & {
  trecho?: string;
};
// Visões salvas da lista: um nome e a consulta (query string dos filtros), por usuário.
export type Visao = components['schemas']['VisaoOut'];
// Perfil da empresa (mora no banco): o que a API devolve e o que a tela grava, as pendências
// (o que os editais abertos pedem e o perfil não informa) e quem alterou.
export type Perfil = components['schemas']['PerfilOut'];
export type DadosPerfil = components['schemas']['DadosPerfil-Output'];
export type DadosPerfilIn = components['schemas']['DadosPerfil-Input'];
export type AtestadoPerfil = components['schemas']['AtestadoPerfil-Output'];
export type BasePerfil = components['schemas']['BasePerfil'];
export type PendenciaPerfil = components['schemas']['PendenciaPerfilOut'];
export type AlteracaoPerfil = components['schemas']['AlteracaoPerfilOut'];
