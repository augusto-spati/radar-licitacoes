import type {Fonte, Filtros, FiltrosContratos, FiltrosMercado} from './fonte';
import {obterToken, sair} from './sessao';
import type {
  Analise,
  Contestaveis,
  EditalDetalhe,
  Historico,
  Planilha,
  MercadoEdital,
  Precos,
  Preferencias,
  Triagem,
} from './tipos';

export class ErroFonte extends Error {
  status?: number;
  constructor(mensagem: string, status?: number) {
    super(mensagem);
    this.name = 'ErroFonte';
    this.status = status;
  }
}

// Com sessão, manda o id token; um 401 encerra a sessão e leva para a tela de entrar.
async function buscar(caminho: string, init?: RequestInit): Promise<Response> {
  let resposta: Response;
  try {
    // Falha ao renovar o token (rede) aparece como falha de conexão; a sessão fica.
    const token = await obterToken();
    const opcoes = token
      ? {...init, headers: {...init?.headers, Authorization: `Bearer ${token}`}}
      : init;
    resposta = opcoes ? await fetch(caminho, opcoes) : await fetch(caminho);
  } catch (erro) {
    throw new ErroFonte(`Sem conexão com a API: ${String(erro)}`);
  }
  if (resposta.status === 401) {
    sair();
    window.location.hash = '#/entrar';
    throw new ErroFonte('Sessão expirada: entre de novo', 401);
  }
  return resposta;
}

async function lerJson<T>(caminho: string): Promise<T> {
  const resposta = await buscar(caminho);
  if (!resposta.ok) throw new ErroFonte(`A API respondeu ${resposta.status}`, resposta.status);
  return (await resposta.json()) as T;
}

function consulta({
  linha,
  ufs,
  todos,
  encerraEmDias,
  novos,
  vereditos,
  triagens,
  naoVamos,
  ordem,
}: Filtros): string {
  const params = new URLSearchParams();
  if (linha !== undefined) params.set('linha', linha);
  for (const uf of ufs ?? []) params.append('uf', uf);
  if (todos !== undefined) params.set('todos', String(todos));
  if (encerraEmDias !== undefined) params.set('encerra_em_dias', String(encerraEmDias));
  if (novos === true) params.set('novos', 'true');
  for (const v of vereditos ?? []) params.append('veredito', v);
  for (const t of triagens ?? []) params.append('triagem', t);
  if (naoVamos === true) params.set('nao_vamos', 'true');
  for (const c of ordem ?? []) params.append('ordem', c);
  const texto = params.toString();
  return texto === '' ? '' : `?${texto}`;
}

function consultaMercado({ufs, ordenar, venceEmAnos}: FiltrosMercado): string {
  const params = new URLSearchParams();
  for (const uf of ufs ?? []) params.append('uf', uf);
  if (ordenar !== undefined) params.set('ordenar', ordenar);
  if (venceEmAnos !== undefined) params.set('vence_em_anos', String(venceEmAnos));
  // A tabela mostra até 500 municípios; o total vem na resposta.
  params.set('limite', '500');
  return `?${params.toString()}`;
}

// O id público é `<fonte>~<id>` e o id tem "/" (as rotas são {id_publico:path}):
// codifica cada trecho e mantém a barra.
const caminhoDoId = (id: string): string => id.split('/').map(encodeURIComponent).join('/');

/** JSON da resposta, ou null quando o status diz "não tem" (404, e o que mais vier em `vazios`). */
async function lerOuNulo<T>(caminho: string, vazios: number[] = [404]): Promise<T | null> {
  const resposta = await buscar(caminho);
  if (vazios.includes(resposta.status)) return null;
  if (!resposta.ok) throw new ErroFonte(`A API respondeu ${resposta.status}`, resposta.status);
  return (await resposta.json()) as T;
}

/**
 * Planilha do edital com todas as linhas: a API pagina `linhas` (500 por página) e manda o
 * resto (ABC, totais) da planilha inteira em cada página; aqui as páginas são juntadas.
 */
async function lerPlanilha(id: string): Promise<Planilha | null> {
  const caminho = `/api/planilhas/${caminhoDoId(id)}`;
  const primeira = await lerOuNulo<Planilha>(caminho);
  if (primeira === null) return null;
  const linhas = [...primeira.linhas];
  for (let pagina = 2; pagina <= primeira.paginas; pagina += 1) {
    linhas.push(...(await lerJson<Planilha>(`${caminho}?pagina=${pagina}`)).linhas);
  }
  return {...primeira, linhas, pagina: 1, paginas: 1};
}

async function escrever(caminho: string, init: RequestInit): Promise<Response> {
  const resposta = await buscar(caminho, init);
  if (!resposta.ok) throw new ErroFonte(`A API respondeu ${resposta.status}`, resposta.status);
  return resposta;
}

/**
 * Prazo do PUT da prioridade. Os PUTs dela saem um de cada vez (usePrioridade): um pendurado
 * travaria todos os toques seguintes. Passado o prazo, o fetch é abortado e vira erro; a tela
 * volta à última ordem confirmada, avisa, e a fila anda.
 */
export const PRAZO_PRIORIDADE_MS = 15_000;

function consultaContratos({meses, ufs}: FiltrosContratos): string {
  const params = new URLSearchParams({meses: String(meses)});
  for (const uf of ufs ?? []) params.append('uf', uf);
  return `?${params.toString()}`;
}

export const fonteApi: Fonte = {
  listar: f => lerJson(`/api/editais${consulta(f)}`),
  contratosAVencer: f => lerJson(`/api/contratos-a-vencer${consultaContratos(f)}`),
  status: () => lerJson('/api/status'),
  mercado: f => lerJson(`/api/mercado${consultaMercado(f)}`),
  // 404: edital não encontrado; município sem indicador vem com `municipio` nulo (200).
  mercadoDoEdital: id => lerOuNulo<MercadoEdital>(`/api/mercado/editais/${caminhoDoId(id)}`),
  painel: ordem => lerJson(`/api/painel${consulta({ordem})}`),
  talvezInteresse: () => lerJson('/api/talvez-interesse'),
  preferencias: () => lerJson('/api/preferencias'),
  avisosDiario: dias => lerJson(`/api/avisos-diario?dias=${dias}`),
  salvarPrioridade: async prioridade => {
    const controle = new AbortController();
    const prazo = setTimeout(() => controle.abort(), PRAZO_PRIORIDADE_MS);
    try {
      const resposta = await escrever('/api/preferencias', {
        method: 'PUT',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({prioridade}),
        signal: controle.signal,
      });
      return (await resposta.json()) as Preferencias;
    } finally {
      clearTimeout(prazo);
    }
  },
  obter: id => lerOuNulo<EditalDetalhe>(`/api/editais/${caminhoDoId(id)}`),
  // 404: edital ainda não analisado; 503: a API está sem modelo de IA configurado.
  analise: id => lerOuNulo<Analise>(`/api/analises/${caminhoDoId(id)}`, [404, 503]),
  // 404: edital não encontrado; órgão sem contratações vem vazio (200).
  historico: id => lerOuNulo<Historico>(`/api/historicos/${caminhoDoId(id)}`),
  // 404: edital não encontrado; sem preços para as linhas vem lista vazia (200).
  precos: id => lerOuNulo<Precos>(`/api/precos/${caminhoDoId(id)}`),
  // 404: edital não encontrado; 503: a API está sem o catálogo. Sem análise vem só o prazo (200).
  contestaveis: id =>
    lerOuNulo<Contestaveis>(`/api/contestaveis/${caminhoDoId(id)}`, [404, 503]),
  // 404: edital não encontrado; sem planilha lida vem vazia (200).
  planilha: lerPlanilha,
  triar: async (id, estado, motivo) => {
    const corpo = motivo ? {estado, motivo} : {estado};
    const resposta = await escrever(`/api/triagem/${caminhoDoId(id)}`, {
      method: 'PUT',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(corpo),
    });
    return (await resposta.json()) as Triagem;
  },
  limparTriagem: async id => {
    await escrever(`/api/triagem/${caminhoDoId(id)}`, {method: 'DELETE'});
  },
  vaiSair: ({meses, ufs, linha, previstos}) => {
    const params = new URLSearchParams({meses: String(meses)});
    for (const uf of ufs ?? []) params.append('uf', uf);
    if (linha !== undefined) params.set('linha', linha);
    if (previstos === true) params.set('previstos', 'true');
    return lerJson(`/api/vai-sair?${params.toString()}`);
  },
};
