// O formulário do perfil da empresa, sem tela: o rascunho (tudo em texto, como se digita), a
// conversão de ida e volta com a API, o destino de cada recusa (422) e de cada pendência.
//
// A regra que manda aqui: salvar envia o perfil INTEIRO. O que a tela não edita (pesos, linhas,
// ajustes, faixas de valor e tipos de cliente da aderência, as coordenadas de uma base) e o que
// não foi tocado saem exatamente como vieram, até no texto do número ("2000000.00" não vira
// "2000000"). Só o campo cujo texto mudou é convertido.
import {nomeCampo} from './formatos';
import type {AtestadoPerfil, BasePerfil, DadosPerfil, DadosPerfilIn} from './tipos';

export type SecaoPerfil =
  | 'gerais'
  | 'indices'
  | 'atestados'
  | 'qualificacoes'
  | 'condicoes'
  | 'encaixe';

/** As seções do formulário, na ordem da tela; `curto` é o nome nos atalhos e no índice. */
export const SECOES: readonly {id: SecaoPerfil; titulo: string; curto: string}[] = [
  {id: 'gerais', titulo: 'Dados gerais', curto: 'Dados gerais'},
  {id: 'indices', titulo: 'Índices contábeis', curto: 'Índices contábeis'},
  {id: 'atestados', titulo: 'Atestados técnicos', curto: 'Atestados'},
  {id: 'qualificacoes', titulo: 'Qualificações e documentos', curto: 'Qualificações e documentos'},
  {
    id: 'condicoes',
    titulo: 'Garantia, visita técnica, consórcio e subcontratação',
    curto: 'Garantia e condições',
  },
  {id: 'encaixe', titulo: 'Encaixe', curto: 'Encaixe'},
];

/** A seção com esse id (o tipo garante que existe). */
export const secaoPorId = (id: SecaoPerfil) => SECOES.find(s => s.id === id) ?? SECOES[0];

// Onde se preenche o que cada campo da análise compara (o único lugar que liga os dois).
const SECAO_DA_PENDENCIA: Record<string, SecaoPerfil> = {
  capital_social_minimo: 'gerais',
  patrimonio_liquido_minimo: 'gerais',
  me_epp: 'gerais',
  atestados: 'atestados',
  documentos: 'qualificacoes',
  qualificacao_pessoal: 'qualificacoes',
  garantia_proposta_percentual: 'condicoes',
  garantia_contratual_percentual: 'condicoes',
  visita_tecnica: 'condicoes',
  consorcio: 'condicoes',
  subcontratacao: 'condicoes',
};

/** A seção do formulário que resolve a pendência desse campo da análise; null se nenhuma. */
export function secaoDaPendencia(campo: string): SecaoPerfil | null {
  if (Object.hasOwn(SECAO_DA_PENDENCIA, campo)) return SECAO_DA_PENDENCIA[campo];
  return campo.startsWith('indice_') ? 'indices' : null;
}

export type Porte = DadosPerfil['porte'];
/** O tipo vem do enum da API: porte novo ou removido faz o tsc falhar aqui. */
export const PORTES: Record<Porte, string> = {
  me: 'Microempresa (ME)',
  epp: 'Empresa de pequeno porte (EPP)',
  demais: 'Médio ou grande porte',
};

export const INDICES = ['lg', 'lc', 'sg', 'eg'] as const;
export type Indice = (typeof INDICES)[number];
/** O mesmo nome da tela da análise ("Liquidez geral (LG)"). */
export const nomeDoIndice = (indice: Indice): string => nomeCampo(`indice_${indice}`);

// A sede e as bases podem ficar em qualquer UF, não só nas do filtro de editais.
export const UFS_DO_BRASIL = [
  'AC', 'AL', 'AM', 'AP', 'BA', 'CE', 'DF', 'ES', 'GO', 'MA', 'MG', 'MS', 'MT', 'PA',
  'PB', 'PE', 'PI', 'PR', 'RJ', 'RN', 'RO', 'RR', 'RS', 'SC', 'SE', 'SP', 'TO',
] as const;

// As duas listas fechadas do perfil (QUALIFICACOES e DOCUMENTOS de radar.analise.exigencias).
// O OpenAPI as publica como `string[]`, sem enum: quem acusa a diferença é `perfil.test.ts`,
// que lê o arquivo do back. Valor do perfil fora daqui aparece na tela pelo próprio nome e é
// mantido.
export const QUALIFICACOES: Record<string, string> = {
  registro_crea: 'Registro no CREA',
  registro_cau: 'Registro no CAU',
  certificacao_abendi: 'Certificação ABENDI',
  outra_certificacao: 'Outra certificação profissional',
  responsavel_tecnico: 'Responsável técnico',
  vinculo_profissional: 'Vínculo do profissional com a empresa',
};

// Sem `faturamento_ou_rentabilidade`: a comparação nunca o procura no perfil (é sempre conferido
// no edital), então marcar não mudaria nada.
export const DOCUMENTOS: Record<string, string> = {
  certidao_federal: 'Certidão federal (tributos e dívida ativa)',
  certidao_fgts: 'Regularidade do FGTS',
  certidao_trabalhista: 'Certidão trabalhista (CNDT)',
  certidao_estadual: 'Certidão estadual',
  certidao_municipal: 'Certidão municipal',
  certidao_falencia: 'Certidão negativa de falência',
  balanco_patrimonial: 'Balanço patrimonial',
  registro_conselho: 'Registro no conselho profissional',
  contrato_social: 'Contrato social',
  declaracao_menor: 'Declaração de que não emprega menor',
  outro: 'Outros documentos',
};

/** As opções de uma lista fechada: as do catálogo e, depois, o que o perfil tiver fora dele. */
export function opcoesDaLista(
  catalogo: Record<string, string>,
  marcados: readonly string[],
): {valor: string; rotulo: string}[] {
  const fora = marcados.filter(v => !Object.hasOwn(catalogo, v));
  return [
    ...Object.entries(catalogo).map(([valor, rotulo]) => ({valor, rotulo})),
    ...[...new Set(fora)].map(valor => ({valor, rotulo: valor})),
  ];
}

// ---------- decimais: a API manda e aceita texto ("1234.56"); a tela usa o formato brasileiro.
// Nada aqui passa por `Number`: valor grande ou com centavos não pode arredondar.

const DECIMAL_DA_API = /^-?\d+(\.\d+)?$/;
const DECIMAL_DA_TELA = /^(-?)(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+))?$/;
const NUMERO_INVALIDO =
  'Número inválido. Use vírgula nos decimais e ponto só nos milhares (ex.: 1.234,56).';
const OBRIGATORIO = 'Campo obrigatório.';

/** "1234.56" → "1.234,56". O que não é um decimal simples ("1E+7") aparece como veio. */
export function decimalParaTela(valor: string | null | undefined): string {
  if (valor == null || valor === '') return '';
  if (!DECIMAL_DA_API.test(valor)) return valor;
  const negativo = valor.startsWith('-');
  const [inteiro, fracao] = (negativo ? valor.slice(1) : valor).split('.');
  const agrupado = inteiro.replace(/\B(?=(\d{3})+$)/g, '.');
  return `${negativo ? '-' : ''}${agrupado}${fracao === undefined ? '' : `,${fracao}`}`;
}

/**
 * "1.234,56" → "1234.56"; vazio → nulo. Ponto só vale como separador de milhar: "1.5" e
 * "1234.56" são recusados (lidos à brasileira virariam 15 e 123456 sem ninguém perceber).
 */
export function decimalDaTela(texto: string): {valor: string | null} | {erro: string} {
  const limpo = texto.trim().replace(/^R\$\s*/, '');
  if (limpo === '') return {valor: null};
  const partes = DECIMAL_DA_TELA.exec(limpo);
  if (partes === null) return {erro: NUMERO_INVALIDO};
  const [, sinal, inteiro, fracao] = partes;
  return {valor: `${sinal}${inteiro.replace(/\./g, '')}${fracao === undefined ? '' : `.${fracao}`}`};
}

// ---------- o rascunho

export type SimNao = '' | 'sim' | 'nao';
export type AtestadoRascunho = {
  /** `o<n>`: o atestado `n` do perfil carregado; outro valor: criado na tela. */
  id: string;
  descricao: string;
  /** Os termos separados por vírgula. */
  termos: string;
  quantidade: string;
  unidade: string;
};
export type BaseRascunho = {id: string; nome: string; municipio: string; uf: string; raio_km: string};

export type Rascunho = {
  porte: '' | Porte;
  uf_sede: string;
  capital_social: string;
  patrimonio_liquido: string;
  indices: Record<Indice, string>;
  atestados: AtestadoRascunho[];
  qualificacoes: string[];
  documentos: string[];
  garantia_maxima_percentual: string;
  faz_visita_tecnica: SimNao;
  depende_de_consorcio: SimNao;
  subcontratacao_percentual: string;
  valor_maximo_obra: string;
  bases: BaseRascunho[];
};

const simNao = (valor: boolean | undefined): SimNao =>
  valor === undefined ? '' : valor ? 'sim' : 'nao';
const numeroParaTela = (n: number | null | undefined): string =>
  decimalParaTela(n == null ? null : String(n));

const atestadoNaTela = (a: AtestadoPerfil, i: number): AtestadoRascunho => ({
  id: `o${i}`,
  descricao: a.descricao,
  termos: a.termos.join(', '),
  quantidade: decimalParaTela(a.quantidade),
  unidade: a.unidade,
});

const baseNaTela = (b: BasePerfil, i: number): BaseRascunho => ({
  id: `o${i}`,
  nome: b.nome,
  municipio: b.municipio ?? '',
  uf: b.uf ?? '',
  raio_km: numeroParaTela(b.raio_km),
});

/** O formulário como a tela o mostra; sem perfil gravado, tudo em branco. */
export function rascunhoDe(dados: DadosPerfil | null): Rascunho {
  const indices = dados?.indices_contabeis;
  return {
    porte: dados?.porte ?? '',
    uf_sede: dados?.uf_sede ?? '',
    capital_social: decimalParaTela(dados?.capital_social),
    patrimonio_liquido: decimalParaTela(dados?.patrimonio_liquido),
    indices: {
      lg: decimalParaTela(indices?.lg),
      lc: decimalParaTela(indices?.lc),
      sg: decimalParaTela(indices?.sg),
      eg: decimalParaTela(indices?.eg),
    },
    atestados: (dados?.atestados ?? []).map(atestadoNaTela),
    qualificacoes: [...(dados?.qualificacoes ?? [])],
    documentos: [...(dados?.documentos ?? [])],
    garantia_maxima_percentual: decimalParaTela(dados?.garantia_maxima_percentual),
    faz_visita_tecnica: simNao(dados?.faz_visita_tecnica),
    depende_de_consorcio: simNao(dados?.depende_de_consorcio),
    subcontratacao_percentual: decimalParaTela(dados?.subcontratacao_percentual),
    valor_maximo_obra: decimalParaTela(dados?.valor_maximo_obra),
    bases: (dados?.aderencia?.bases ?? []).map(baseNaTela),
  };
}

let criados = 0;
/** Id de uma linha criada na tela (atestado ou base): nunca começa por `o`. */
export const idNovo = (): string => `n${(criados += 1)}`;

export const atestadoEmBranco = (): AtestadoRascunho => ({
  id: idNovo(),
  descricao: '',
  termos: '',
  quantidade: '',
  unidade: '',
});
export const baseEmBranco = (): BaseRascunho => ({
  id: idNovo(),
  nome: '',
  municipio: '',
  uf: '',
  raio_km: '',
});

/** Há alteração por salvar. */
export const rascunhoMudou = (atual: Rascunho, inicial: Rascunho): boolean =>
  JSON.stringify(atual) !== JSON.stringify(inicial);

/** Quantos dos dados que a comparação com o edital usa já estão informados. */
export function preenchimento(r: Rascunho): {feitos: number; total: number} {
  const informados = [
    r.porte,
    r.uf_sede,
    r.capital_social,
    r.patrimonio_liquido,
    ...INDICES.map(i => r.indices[i]),
    r.garantia_maxima_percentual,
    r.faz_visita_tecnica,
    r.depende_de_consorcio,
    r.subcontratacao_percentual,
  ].map(texto => texto.trim() !== '');
  const listas = [r.atestados, r.qualificacoes, r.documentos].map(lista => lista.length > 0);
  const todos = [...informados, ...listas];
  return {feitos: todos.filter(Boolean).length, total: todos.length};
}

// ---------- do rascunho para a API

/** Mensagem por campo. A chave é o caminho do campo na API (`atestados.0.descricao`). */
export type ErrosPerfil = Record<string, string>;
export type ResultadoPerfil = {dados: DadosPerfilIn} | {erros: ErrosPerfil};

const mesmaLista = (a: readonly string[], b: readonly string[]): boolean =>
  a.length === b.length && a.every((v, i) => v === b[i]);

/** O original de uma linha do rascunho (`o<n>`), se ela veio do perfil carregado. */
function origem<T>(id: string, lista: readonly T[] | undefined): T | undefined {
  return /^o\d+$/.test(id) ? lista?.[Number(id.slice(1))] : undefined;
}

type Campos = Record<string, unknown>;

/**
 * O perfil inteiro a enviar, ou os erros por campo (obrigatório em branco, número mal escrito).
 * Parte de uma cópia de `base` (o perfil carregado) e troca só o campo cujo texto mudou.
 */
export function dadosDoRascunho(r: Rascunho, base: DadosPerfil | null): ResultadoPerfil {
  const erros: ErrosPerfil = {};
  const antes = rascunhoDe(base);
  const novo = base === null;

  const decimal = (chave: string, texto: string): string | null => {
    const lido = decimalDaTela(texto);
    if ('erro' in lido) {
      erros[chave] = lido.erro;
      return null;
    }
    return lido.valor;
  };
  const exigido = <T>(chave: string, valor: T | null): T | null => {
    if (valor === null && !Object.hasOwn(erros, chave)) erros[chave] = OBRIGATORIO;
    return valor;
  };
  const texto = (chave: string, valor: string, falta: string): string => {
    const limpo = valor.trim();
    if (limpo === '') erros[chave] = falta;
    return limpo;
  };
  const escolha = (valor: SimNao): boolean | null => (valor === '' ? null : valor === 'sim');
  /** Põe `valor()` em `alvo[campo]` só se o campo mudou (sem perfil carregado, tudo "mudou"). */
  const trocar = (alvo: Campos, campo: string, mudou: boolean, valor: () => unknown): void => {
    if (mudou) alvo[campo] = valor();
  };

  const dados: Campos = novo ? {} : {...base};
  trocar(dados, 'porte', novo || r.porte !== antes.porte, () =>
    exigido('porte', r.porte === '' ? null : r.porte),
  );
  trocar(dados, 'uf_sede', novo || r.uf_sede !== antes.uf_sede, () => r.uf_sede || null);
  for (const campo of [
    'capital_social',
    'patrimonio_liquido',
    'subcontratacao_percentual',
    'valor_maximo_obra',
  ] as const) {
    trocar(dados, campo, novo || r[campo] !== antes[campo], () => decimal(campo, r[campo]));
  }
  trocar(
    dados,
    'garantia_maxima_percentual',
    novo || r.garantia_maxima_percentual !== antes.garantia_maxima_percentual,
    () =>
      exigido(
        'garantia_maxima_percentual',
        decimal('garantia_maxima_percentual', r.garantia_maxima_percentual),
      ),
  );
  for (const campo of ['faz_visita_tecnica', 'depende_de_consorcio'] as const) {
    trocar(dados, campo, novo || r[campo] !== antes[campo], () =>
      exigido(campo, escolha(r[campo])),
    );
  }
  trocar(dados, 'documentos', novo || !mesmaLista(r.documentos, antes.documentos), () => [
    ...r.documentos,
  ]);
  // Nulo quer dizer "não informado" (a exigência fica a verificar); lista vazia, "nenhuma".
  trocar(dados, 'qualificacoes', novo || !mesmaLista(r.qualificacoes, antes.qualificacoes), () =>
    novo && r.qualificacoes.length === 0 ? null : [...r.qualificacoes],
  );

  const indices: Campos = novo ? {} : {...base.indices_contabeis};
  for (const i of INDICES) {
    trocar(indices, i, novo || r.indices[i] !== antes.indices[i], () =>
      decimal(`indices_contabeis.${i}`, r.indices[i]),
    );
  }
  dados.indices_contabeis = indices;

  dados.atestados = r.atestados.map((a, n) => {
    const original = origem(a.id, base?.atestados);
    const eraAssim = original === undefined ? null : atestadoNaTela(original, n);
    const mudou = (campo: keyof AtestadoRascunho) => eraAssim === null || a[campo] !== eraAssim[campo];
    const atestado: Campos = {...original};
    trocar(atestado, 'descricao', mudou('descricao'), () =>
      texto(`atestados.${n}.descricao`, a.descricao, 'Diga qual é o serviço do atestado.'),
    );
    trocar(atestado, 'termos', mudou('termos'), () =>
      a.termos
        .split(',')
        .map(termo => termo.trim())
        .filter(termo => termo !== ''),
    );
    trocar(atestado, 'quantidade', mudou('quantidade'), () =>
      exigido(`atestados.${n}.quantidade`, decimal(`atestados.${n}.quantidade`, a.quantidade)),
    );
    trocar(atestado, 'unidade', mudou('unidade'), () => a.unidade.trim());
    return atestado;
  });

  const bases = r.bases.map((b, n) => {
    const original = origem(b.id, base?.aderencia?.bases);
    const eraAssim = original === undefined ? null : baseNaTela(original, n);
    const mudou = (campo: keyof BaseRascunho) => eraAssim === null || b[campo] !== eraAssim[campo];
    const saida: Campos = {...original};
    trocar(saida, 'nome', mudou('nome'), () =>
      texto(`aderencia.bases.${n}.nome`, b.nome, 'Dê um nome à base.'),
    );
    trocar(saida, 'municipio', mudou('municipio'), () => b.municipio.trim() || null);
    trocar(saida, 'uf', mudou('uf'), () => b.uf || null);
    trocar(saida, 'raio_km', mudou('raio_km'), () => {
      const raio = decimal(`aderencia.bases.${n}.raio_km`, b.raio_km);
      // O raio é número de ponto flutuante na API (quilômetros, sem centavos a preservar).
      return raio === null ? null : Number(raio);
    });
    return saida;
  });
  if (base?.aderencia != null) dados.aderencia = {...base.aderencia, bases};
  else if (bases.length > 0) {
    dados.aderencia = {pesos: {}, linhas: {}, ajustes: {}, tipos_cliente: [], bases};
  } else if (novo) dados.aderencia = null;

  return Object.keys(erros).length > 0 ? {erros} : {dados: dados as DadosPerfilIn};
}

// ---------- a recusa da API e onde cada campo mora na tela

const FALHA_AO_SALVAR = 'Não foi possível salvar o perfil. Tente de novo.';
const CAMPOS_SIMPLES = new Set([
  'porte',
  'uf_sede',
  'capital_social',
  'patrimonio_liquido',
  'garantia_maxima_percentual',
  'faz_visita_tecnica',
  'depende_de_consorcio',
  'subcontratacao_percentual',
  'valor_maximo_obra',
]);
const LISTAS = new Set(['documentos', 'qualificacoes']);
const CAMPOS_DO_ATESTADO = new Set(['descricao', 'termos', 'quantidade', 'unidade']);
const CAMPOS_DA_BASE = new Set(['nome', 'municipio', 'uf', 'raio_km']);
const ehIndice = (texto: string | undefined): boolean => /^\d+$/.test(texto ?? '');

/** O caminho de um campo da API reduzido ao campo que a tela tem; null se ela não o mostra. */
function campoDaTela(caminho: string): string | null {
  const [a, b, c, d] = caminho.split('.');
  if (LISTAS.has(a)) return a;
  if (CAMPOS_SIMPLES.has(a)) return b === undefined ? a : null;
  if (a === 'indices_contabeis') return INDICES.some(i => i === b) ? caminho : null;
  // O limite de itens de uma lista inteira (`atestados: no máximo 100 itens`).
  if (b === undefined && a === 'atestados') return a;
  if (c === undefined && a === 'aderencia' && b === 'bases') return caminho;
  if (a === 'atestados' && ehIndice(b)) {
    if (c === undefined) return `atestados.${b}`;
    return CAMPOS_DO_ATESTADO.has(c) ? `atestados.${b}.${c}` : null;
  }
  if (a === 'aderencia' && b === 'bases' && ehIndice(c)) {
    if (d === undefined) return `aderencia.bases.${c}`;
    return CAMPOS_DA_BASE.has(d) ? `aderencia.bases.${c}.${d}` : null;
  }
  return null;
}

const comoFrase = (texto: string): string => {
  const frase = texto.charAt(0).toUpperCase() + texto.slice(1);
  return /[.!?]$/.test(frase) ? frase : `${frase}.`;
};

/**
 * O 422 do `PUT /api/perfil` (`"<campo>: <motivo>"`) separado em campo da tela e motivo. Sem
 * campo que a tela mostre (ou sem detalhe), `campo` é nulo e a frase vai inteira para o aviso.
 */
export function erroDoPerfil(detalhe: string | undefined): {campo: string | null; motivo: string} {
  if (detalhe === undefined || detalhe === '') return {campo: null, motivo: FALHA_AO_SALVAR};
  const corte = detalhe.indexOf(': ');
  const campo = corte < 0 ? null : campoDaTela(detalhe.slice(0, corte));
  return campo === null
    ? {campo: null, motivo: comoFrase(detalhe)}
    : {campo, motivo: comoFrase(detalhe.slice(corte + 2))};
}

/** A seção em que o campo (chave de `ErrosPerfil`) é preenchido. */
export function secaoDoCampo(chave: string): SecaoPerfil {
  const [a] = chave.split('.');
  if (a === 'indices_contabeis') return 'indices';
  if (a === 'atestados') return 'atestados';
  if (LISTAS.has(a)) return 'qualificacoes';
  if (a === 'aderencia' || a === 'valor_maximo_obra') return 'encaixe';
  if (['porte', 'uf_sede', 'capital_social', 'patrimonio_liquido'].includes(a)) return 'gerais';
  return 'condicoes';
}
