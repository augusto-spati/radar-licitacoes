import type {
  Analise,
  ContratosAVencer,
  AvisosDiario,
  Contestaveis,
  Criterio,
  EditalDetalhe,
  EstadoTriagem,
  FiltroTriagem,
  FiltroVeredito,
  Historico,
  Linha,
  Lista,
  Mercado,
  MercadoEdital,
  OrdenacaoMercado,
  Painel,
  Planilha,
  Precos,
  Preferencias,
  Status,
  TalvezInteresse,
  Triagem,
  UF,
  VaiSair,
} from './tipos';
import {fonteApi} from './fonteApi';
import {fonteExemplo} from './fonteExemplo';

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
}

// VITE_FONTE='api' usa a API; qualquer outro valor (ou nenhum) usa o exemplo.
export const fonte: Fonte = import.meta.env.VITE_FONTE === 'api' ? fonteApi : fonteExemplo;
