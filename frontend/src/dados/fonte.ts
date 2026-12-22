import type {
  Acompanhamento,
  Adiamento,
  AlteracaoPerfil,
  Analise,
  Anotacao,
  Checklist,
  Contestacao,
  ContestacaoIn,
  ContratosAVencer,
  AvisosDiario,
  Contestaveis,
  Criterio,
  DadosPerfilIn,
  EditalDetalhe,
  EstadoTriagem,
  EtapaIn,
  FiltroTriagem,
  FiltroVeredito,
  Historico,
  ItemChecklist,
  Linha,
  Lista,
  Mercado,
  MercadoEdital,
  OrdenacaoMercado,
  Painel,
  PendenciaPerfil,
  Perfil,
  Planilha,
  Precos,
  Preferencias,
  Quadro,
  SaudeColetas,
  SaudeIa,
  Status,
  TalvezInteresse,
  Triagem,
  UF,
  VaiSair,
  Visao,
} from './tipos';
import {fonteApi} from './fonteApi';
import {fonteExemplo} from './fonteExemplo';

/**
 * Quantos editais `listar` traz no máximo: o padrão de `limite` de `GET /api/editais` (o front
 * não manda outro). Uma lista com esse tamanho pode ter sido cortada.
 */
export const LIMITE_DA_LISTA = 200;

export type Filtros = {
  linha?: Linha;
  ufs?: UF[];
  todos?: boolean;
  /** Encerra em até N dias de calendário (Brasília), contando hoje. */
  encerraEmDias?: number;
  /** Só os vistos pela primeira vez nos últimos dias. */
  novos?: boolean;
  vereditos?: FiltroVeredito[];
  triagens?: FiltroTriagem[];
  /** Sem `triagens`, traz de volta os "Não vamos" (a Lista os esconde). */
  naoVamos?: boolean;
  /** Prioridade dos critérios (só os disponíveis); sem ela, a ordem padrão do servidor. */
  ordem?: Criterio[];
  /** Só os que têm "ver depois" valendo (`adiado_ate` preenchido). */
  adiados?: boolean;
};

/**
 * Recorte do "Vai sair", todo aplicado no servidor (antes do corte): meses à frente (1 a 24),
 * UFs (vazio = todas; item de UF desconhecida sempre entra), linha e "só os previstos".
 */
export type FiltrosVaiSair = {meses: number; ufs?: UF[]; linha?: Linha; previstos?: boolean};

/** Janelas da página "Contratos a vencer", em meses. */
export const JANELAS_CONTRATOS = [6, 12, 18, 24] as const;
export type JanelaContratos = (typeof JANELAS_CONTRATOS)[number];

export type FiltrosContratos = {meses: JanelaContratos; ufs?: UF[]};

export type FiltrosMercado = {
  ufs?: UF[];
  ordenar?: OrdenacaoMercado;
  /** Só delegação que termina em até N anos (as vencidas entram). */
  venceEmAnos?: number;
};

export interface Fonte {
  listar(f: Filtros): Promise<Lista>;
  obter(id: string): Promise<EditalDetalhe | null>;
  /** Análise por IA do edital; null quando ele ainda não foi analisado. */
  analise(id: string): Promise<Analise | null>;
  /** Histórico do órgão do edital (vazio sem contratações); null se o edital não existe. */
  historico(id: string): Promise<Historico | null>;
  /** Preços de referência das linhas do edital (lista vazia sem casos); null se o edital não existe. */
  precos(id: string): Promise<Precos | null>;
  /** Pontos contestáveis e prazo-limite; null se o edital não existe ou o catálogo está fora. */
  contestaveis(id: string): Promise<Contestaveis | null>;
  /** Planilha orçamentária inteira (vazia sem planilha lida); null se o edital não existe. */
  planilha(id: string): Promise<Planilha | null>;
  status(): Promise<Status>;
  /** Mapa de prospecção: indicadores de água (SINISA) dos municípios das UFs. */
  mercado(f: FiltrosMercado): Promise<Mercado>;
  /** Indicadores do município do edital (`municipio` nulo sem dados); null se o edital não existe. */
  mercadoDoEdital(id: string): Promise<MercadoEdital | null>;
  /** Grava (ou troca) a triagem do edital; devolve o que ficou gravado. */
  triar(id: string, estado: EstadoTriagem, motivo?: string | null): Promise<Triagem>;
  /** Volta o edital a "sem triagem". */
  limparTriagem(id: string): Promise<void>;
  /** Home: Decidir e Mais adiante, contadores da base e falhas da coleta. */
  painel(ordem?: Criterio[]): Promise<Painel>;
  /** A prioridade de quem usa e os critérios que valem para o perfil. */
  preferencias(): Promise<Preferencias>;
  /** Grava a ordem dos quatro critérios; devolve o que ficou gravado. */
  salvarPrioridade(prioridade: Criterio[]): Promise<Preferencias>;
  /** Itens do PCA com data desejada até `meses` à frente (e atrasados de até 90 dias). */
  vaiSair(f: FiltrosVaiSair): Promise<VaiSair>;
  /** Editais fora do filtro de palavras parecidos com os triados (janela do config/ia.toml). */
  talvezInteresse(): Promise<TalvezInteresse>;
  /** Contratos do PNCP com vigência efetiva de hoje a `meses` à frente, do que vence antes. */
  contratosAVencer(f: FiltrosContratos): Promise<ContratosAVencer>;
  /** Avisos dos diários oficiais dos últimos `dias` dias (não são editais). */
  avisosDiario(dias: number): Promise<AvisosDiario>;
  /** Saúde das coletas: uma linha por fonte, inclusive a que nunca rodou. */
  saudeColetas(): Promise<SaudeColetas>;
  /** Saúde da IA (7 e 30 dias, por fonte); null quando a API está sem modelo de IA. */
  saudeIa(): Promise<SaudeIa | null>;
  /** O quadro de acompanhamento: quatro etapas e os prazos dos próximos 7 dias. */
  acompanhamento(): Promise<Quadro>;
  /** Grava (ou troca) a etapa depois de "Vamos participar"; 409 se a triagem não é essa. */
  marcarEtapa(id: string, etapa: EtapaIn): Promise<Acompanhamento>;
  /** Desfaz a etapa: o edital volta a "Vamos participar". */
  limparEtapa(id: string): Promise<void>;
  /** Itens do checklist e sugestões da análise; null se o edital não existe. */
  checklist(id: string): Promise<Checklist | null>;
  /** Põe o item no checklist ou troca a marca dele (item de até 120 caracteres). */
  marcarItem(id: string, item: string, feito: boolean): Promise<ItemChecklist>;
  /** Tira o item do checklist; o que não está lá não é erro. */
  tirarItem(id: string, item: string): Promise<void>;
  /** "Ver depois": adia o edital sem triagem até o dia `ate` ("aaaa-mm-dd", de amanhã a 60 dias). */
  adiar(id: string, ate: string): Promise<Adiamento>;
  /** Desfaz o "ver depois": o edital volta para a fila agora. */
  desfazerAdiar(id: string): Promise<void>;
  /** Anotações da empresa no edital, da mais antiga para a mais nova; null se ele não existe. */
  anotacoes(id: string): Promise<Anotacao[] | null>;
  /** Acrescenta uma anotação (até 1000 caracteres). */
  anotar(id: string, texto: string): Promise<Anotacao>;
  /** Apaga a anotação (só quem escreveu; 403 para os outros). */
  apagarAnotacao(id: string, idAnotacao: number): Promise<void>;
  /** "A análise está errada": registra o ponto contestado; não muda o veredito. */
  contestar(id: string, contestacao: ContestacaoIn): Promise<Contestacao>;
  /** Os prazos do edital em iCalendar (`.ics`), para baixar ("pôr na agenda"). */
  agendaDoEdital(id: string): Promise<Blob>;
  /** As visões salvas de quem usa, na ordem em que foram criadas. */
  visoes(): Promise<Visao[]>;
  /** Salva o recorte com um nome (até 40 caracteres); `consulta` é a query string dos filtros. */
  salvarVisao(nome: string, consulta: string): Promise<Visao>;
  /** Apaga a visão com esse nome; a que não existe não é erro. */
  apagarVisao(nome: string): Promise<void>;
  /** O perfil da empresa (`dados` nulo enquanto ninguém gravou) e se quem pede pode editar. */
  perfil(): Promise<Perfil>;
  /**
   * Grava o perfil inteiro. `alteradoEm` é o `alterado_em` do perfil que a tela carregou (nulo
   * se ainda não havia perfil): se o gravado já for outro, 409. 403 para quem não é editor, 422
   * com `"<campo>: <motivo>"`.
   */
  salvarPerfil(dados: DadosPerfilIn, alteradoEm: string | null): Promise<Perfil>;
  /** O que os editais abertos pedem e o perfil não informa, do mais pedido para o menos. */
  pendenciasDoPerfil(): Promise<PendenciaPerfil[]>;
  /** As últimas alterações do perfil (quem e quando), da mais nova para a mais velha. */
  historicoDoPerfil(): Promise<AlteracaoPerfil[]>;
}

// VITE_FONTE='api' usa a API; qualquer outro valor (ou nenhum) usa o exemplo.
export const fonte: Fonte = import.meta.env.VITE_FONTE === 'api' ? fonteApi : fonteExemplo;
