// Regras das ações da fase 2 na fonte de exemplo, sem estado: as mesmas validações da API
// (o estado em memória fica em `fonteExemplo.ts`). Tudo aqui é FICTÍCIO: o exemplo é público.
import {ErroFonte} from './fonteApi';
import {LINHAS, NOMES_FONTE, UFS, instante} from './formatos';
import type {
  ContestacaoIn,
  EditalDetalhe,
  EtapaIn,
  FiltroTriagem,
  FiltroVeredito,
  FonteEdital,
  MetricasIa,
  SaudeColetas,
  SaudeIa,
} from './tipos';

/** O erro que a fonte da API daria para esse status. */
export const erroApi = (status: number, detalhe?: string) =>
  new ErroFonte(`A API respondeu ${status}`, status, detalhe);

// Os mesmos textos de radar.api.app para os tetos que a tela mostra como vieram.
// No exemplo toda anotação é de quem usa: o teto que aparece é o por autor.
export const DETALHE_ANOTACOES_CHEIAS =
  'você já tem 50 anotações neste edital: apague alguma das suas antes de escrever outra';
export const DETALHE_VISOES_CHEIAS =
  'você já tem 10 visões salvas: exclua alguma antes de salvar outra';

// Limites de texto do back (radar.editais.modelos).
export const ITEM_CHECKLIST_MAX = 120;
export const ANOTACAO_MAX = 1000;
const OBSERVACAO_MAX = 200;
const CAMPO_CONTESTACAO_MAX = 80;
const TRECHO_CONTESTACAO_MAX = 500;
const TEXTO_CONTESTACAO_MAX = 500;
const NOME_VISAO_MAX = 40;
const CONSULTA_VISAO_MAX = 500;

/** Texto aparado; vazio ou acima de `max` dá 422, como na API. */
export function textoValido(texto: string, max: number): string {
  const limpo = texto.trim();
  if (limpo === '' || limpo.length > max) throw erroApi(422);
  return limpo;
}

const aparado = (texto: string | null | undefined): string | null => (texto ?? '').trim() || null;

/** Mesma coerência de radar.editais.acompanhamento._campos_validos; devolve o que é gravado. */
export function etapaValida({etapa, resultado = null, motivo = null, observacao}: EtapaIn) {
  const limpa = aparado(observacao);
  const incoerente =
    (etapa === 'resultado') !== (resultado !== null) ||
    (motivo !== null && resultado !== 'perdemos') ||
    (limpa !== null && (limpa.length > OBSERVACAO_MAX || etapa !== 'resultado'));
  if (incoerente) throw erroApi(422);
  return {etapa, resultado, motivo, observacao: limpa};
}

/** Mesmas regras de radar.editais.acoes.contestar: campo, trecho e texto aparados e no limite. */
export function contestacaoValida({campo, trecho = '', tipo, texto}: ContestacaoIn) {
  const limpo = {campo: campo.trim(), trecho: trecho.trim(), tipo, texto: aparado(texto)};
  const invalida =
    limpo.campo === '' ||
    limpo.campo.length > CAMPO_CONTESTACAO_MAX ||
    limpo.trecho.length > TRECHO_CONTESTACAO_MAX ||
    (limpo.texto?.length ?? 0) > TEXTO_CONTESTACAO_MAX ||
    (tipo === 'faltou' && limpo.trecho === '' && limpo.texto === null);
  if (invalida) throw erroApi(422);
  return limpo;
}

/**
 * O nome da visão como é gravado (radar.editais.visoes): espaços reduzidos a um, NFC, de 1 a
 * 40 caracteres, sem caractere de controle e diferente de `.` e `..` (422 fora disso).
 */
export function nomeDeVisao(nome: string): string {
  const limpo = nome.split(/\s+/).filter(Boolean).join(' ').normalize('NFC');
  const tamanho = [...limpo].length;
  const soPonto = limpo === '.' || limpo === '..';
  if (tamanho < 1 || tamanho > NOME_VISAO_MAX || soPonto || /\p{Cc}|\p{Cs}|\p{Co}/u.test(limpo)) {
    throw erroApi(422);
  }
  return limpo;
}

/** Maiúsculas e minúsculas não distinguem visões ("Obras SP" e "obras sp" são a mesma). */
export const chaveDeVisao = (nome: string): string =>
  nome.split(/\s+/).filter(Boolean).join(' ').normalize('NFC').toLowerCase();

const VEREDITOS = ['apto', 'verificar', 'inapto', 'sem_analise'] satisfies FiltroVeredito[];
const TRIAGENS = ['avaliando', 'participar', 'nao_vamos', 'sem'] satisfies FiltroTriagem[];
const ENCERRA_EM_DIAS_MAX = 365;

// Cada regra recebe os valores da chave e devolve os normalizados (422 no que a lista recusa).
const daLista =
  (validos: readonly string[], repete: boolean) =>
  (valores: string[]): string[] => {
    if (valores.some(v => !validos.includes(v)) || (!repete && valores.length > 1)) {
      throw erroApi(422);
    }
    return validos.filter(v => valores.includes(v));
  };
const booleano = (valores: string[]): string[] =>
  daLista(['true', 'false'], false)(valores).filter(v => v === 'true');
const inteiro = ([valor, ...resto]: string[]): string[] => {
  if (resto.length > 0 || !/^\d{1,3}$/.test(valor) || Number(valor) > ENCERRA_EM_DIAS_MAX) {
    throw erroApi(422);
  }
  return [String(Number(valor))];
};

// As chaves de filtro de GET /api/editais, na ordem em que a consulta é guardada
// (radar.api.modelos_visoes.CHAVES).
const REGRAS_DA_CONSULTA: Record<string, (valores: string[]) => string[]> = {
  linha: daLista(Object.keys(LINHAS), false),
  uf: daLista(UFS, true),
  encerra_em_dias: inteiro,
  novos: booleano,
  veredito: daLista(VEREDITOS, true),
  triagem: daLista(TRIAGENS, true),
  nao_vamos: booleano,
  adiados: booleano,
};

/**
 * A consulta de uma visão, validada e normalizada como em radar.api.modelos_visoes: só as
 * chaves de filtro da lista, na ordem fixa, repetidos sem duplicata e na ordem do enum,
 * booleano só quando verdadeiro. Chave ou valor fora disso dá 422.
 */
export function consultaDeVisao(texto: string): string {
  const lidos = new Map<string, string[]>();
  for (const [chave, valor] of new URLSearchParams(texto.trim().replace(/^\?/, ''))) {
    if (!Object.hasOwn(REGRAS_DA_CONSULTA, chave)) throw erroApi(422);
    lidos.set(chave, [...(lidos.get(chave) ?? []), valor]);
  }
  const params = new URLSearchParams();
  for (const [chave, regra] of Object.entries(REGRAS_DA_CONSULTA)) {
    const valores = lidos.get(chave);
    for (const valor of valores === undefined ? [] : regra(valores)) params.append(chave, valor);
  }
  const normalizada = params.toString();
  if (normalizada.length > CONSULTA_VISAO_MAX) throw erroApi(422);
  return normalizada;
}

const soDigitos = (iso: string): string => iso.replace(/[-:]/g, '').slice(0, 15);

/** Calendário iCalendar com o encerramento do edital (sem prazo, um calendário sem eventos). */
export function agendaExemplo(e: EditalDetalhe, agora: Date): Blob {
  const prazo = e.data_encerramento_proposta;
  const evento =
    prazo === null
      ? []
      : [
          'BEGIN:VEVENT',
          `UID:encerramento-${e.id_publico}@radar-exemplo`,
          `DTSTAMP:${soDigitos(agora.toISOString())}Z`,
          `DTSTART;TZID=America/Sao_Paulo:${soDigitos(prazo)}`,
          `SUMMARY:Encerramento das propostas: ${e.objeto.replace(/[,;\\]/g, ' ')}`,
          'END:VEVENT',
        ];
  const linhas = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//Radar FR//exemplo//PT-BR',
    ...evento,
    'END:VCALENDAR',
  ];
  return new Blob([`${linhas.join('\r\n')}\r\n`], {type: 'text/calendar; charset=utf-8'});
}

type DadosDaColeta = {atualizado_em: string | null; editais: Pick<EditalDetalhe, 'fonte'>[]};

/**
 * Saúde das coletas do exemplo: toda fonte em dia, com a data do arquivo como último dado
 * (o painel do exemplo também não acusa falha); sem data no arquivo, "sem leitura".
 */
export function saudeColetasExemplo({atualizado_em, editais}: DadosDaColeta): SaudeColetas {
  const fontes = Object.keys(NOMES_FONTE) as FonteEdital[];
  return {
    fontes: fontes.map(fonte => ({
      fonte,
      situacao: atualizado_em === null ? 'sem_leitura' : 'em_dia',
      dados_de: atualizado_em,
      ultima_execucao: atualizado_em,
      ultimo_status: atualizado_em === null ? null : 'concluida',
      problema: null,
      registros: atualizado_em === null ? null : editais.filter(e => e.fonte === fonte).length,
      pendentes: 0,
    })),
  };
}

const metricasExemplo = (fonte: string): MetricasIa => ({
  fonte,
  editais: 1,
  custo_registrado_usd: '0.01',
  custo_registrado_por_edital_usd: '0.01',
  vereditos: {verificar: 1},
  incompletas: 0,
  truncadas: 0,
  trechos: 4,
  trechos_invalidos: 0,
  achados_descartados: 0,
  evidencias_numericas: 2,
  sem_lastro: 0,
  taxa_sem_lastro: 0,
  verificar_por_campo: [],
  verificacao_por_campo: [],
  documentos_lidos: 1,
  documentos_disponiveis: 1,
  cobertura_leitura: 1,
  editais_leitura_parcial: 0,
  editais_sem_registro_leitura: 0,
  reanalises_versao_nova: 0,
  reexecucoes_mesma_versao: 0,
  versao_antiga: 0,
});

/** Saúde da IA do exemplo: a única análise (fictícia) do primeiro edital, nas duas janelas. */
export function saudeIaExemplo(
  primeiro: Pick<EditalDetalhe, 'fonte'> | undefined,
  agora: Date,
): SaudeIa {
  const fontes = primeiro === undefined ? [] : ['todas', primeiro.fonte].map(metricasExemplo);
  return {
    modelo: 'amazon.nova-lite-v1:0',
    gerado_em: agora.toISOString(),
    janelas: [7, 30].map(dias => ({dias, fontes, gasto: null})),
    versao_atual: 'exemplo',
    versoes: primeiro === undefined ? [] : [{versao: 'exemplo', editais: 1, atual: true}],
    editais_versao_antiga: 0,
    editais_versao_antiga_por_fonte: {},
  };
}

/** Mudança relevante do edital nos últimos 7 dias (o selo "Edital alterado" do quadro). */
export const alteradoHaPouco = (mudouEm: string | null | undefined, agora: Date): boolean =>
  typeof mudouEm === 'string' && instante(mudouEm) >= agora.getTime() - 7 * 24 * 60 * 60 * 1000;
