import type {
  Acompanhamento,
  Criterio,
  EditalResumo,
  EtapaDoQuadro,
  EstadoTriagem,
  FiltroTriagem,
  FiltroVeredito,
  FonteEdital,
  Linha,
  PrazoProcesso,
  MunicipioMercado,
  Regua,
  Triagem,
  UF,
} from './tipos';

// Datas da API sem fuso (ex.: "2026-11-27T08:00:00") são horário de Brasília.
// O Brasil não tem horário de verão desde 2019, então Brasília é UTC-3 fixo.
const DESLOCAMENTO_BRASILIA_MS = -3 * 60 * 60 * 1000;
const UM_DIA_MS = 24 * 60 * 60 * 1000;

/** Instante de um ISO com fuso ("...-03:00", "Z") ou, sem fuso, em Brasília. */
export function instante(iso: string): number {
  return Date.parse(/(?:Z|[+-]\d{2}:\d{2})$/.test(iso) ? iso : `${iso}-03:00`);
}

// Relógio de parede de Brasília: o mesmo instante deslocado, lido com getters UTC.
const paredeBrasilia = (ms: number) => new Date(ms + DESLOCAMENTO_BRASILIA_MS);
const dois = (n: number) => String(n).padStart(2, '0');
const diaMes = (d: Date) => `${dois(d.getUTCDate())}/${dois(d.getUTCMonth() + 1)}`;
const horaMinuto = (d: Date) => `${dois(d.getUTCHours())}:${dois(d.getUTCMinutes())}`;
const diaCalendario = (d: Date) => Math.floor(d.getTime() / UM_DIA_MS);

/** Dias de calendário de Brasília de `agora` até o prazo; 0 = hoje. */
export const diasAteEncerrar = (iso: string, agora: Date): number =>
  diaCalendario(paredeBrasilia(instante(iso))) - diaCalendario(paredeBrasilia(agora.getTime()));

/** Janela do bloco Decidir do painel (a mesma do `encerra_em_dias` da Lista). */
export const DIAS_DECIDIR = 20;
/** Janela da Reta final do painel (a mesma do `encerra_em_dias` da Lista). */
export const DIAS_RETA_FINAL = 7;
/** Um edital é novo até esta quantidade de dias depois de visto pela primeira vez. */
export const DIAS_NOVO = 3;

/** Visto pela primeira vez há no máximo 3 dias (inclusive); sem data não é novo. */
export const ehNovo = (primeiroVistoEm: string | null, agora: Date): boolean =>
  primeiroVistoEm !== null && instante(primeiroVistoEm) >= agora.getTime() - DIAS_NOVO * UM_DIA_MS;

/** O prazo do cartão; sem prazo, "data a confirmar" se o edital foi adiado sem data nova. */
export function formatarPrazo(iso: string | null, agora: Date, aConfirmar = false): string {
  if (iso === null) return aConfirmar ? 'data a confirmar' : '—';
  const alvo = instante(iso);
  const parede = paredeBrasilia(alvo);
  if (alvo < agora.getTime()) return `encerrado · ${diaMes(parede)}`;
  const dias = diasAteEncerrar(iso, agora);
  if (dias === 0) return `encerra hoje · ${horaMinuto(parede)}`;
  if (dias === 1) return `encerra amanhã · ${diaMes(parede)}`;
  return `encerra em ${dias} dias · ${diaMes(parede)}`;
}

const diaMesAno = (d: Date) => `${diaMes(d)}/${d.getUTCFullYear()}`;

/** "dd/mm/aaaa HH:MM" no relógio de Brasília; nulo vira travessão. */
export function formatarDataHora(iso: string | null): string {
  if (iso === null) return '—';
  const parede = paredeBrasilia(instante(iso));
  return `${diaMesAno(parede)} ${horaMinuto(parede)}`;
}

/** "dd/mm/aaaa" no relógio de Brasília; nulo vira travessão. */
export const formatarData = (iso: string | null): string =>
  iso === null ? '—' : diaMesAno(paredeBrasilia(instante(iso)));

/** Data sem hora da API ("2026-12-10") como "10/12/2026", sem passar por fuso; nulo vira
 * travessão. */
export const formatarDia = (dia: string | null): string =>
  dia === null ? '—' : dia.split('-').reverse().join('/');

/** Data sem hora da API ("2026-12-10") como "10/12", para selo e aviso curtos. */
export const formatarDiaMes = (dia: string): string => dia.split('-').reverse().slice(0, 2).join('/');

/**
 * Prazo do processo em uma linha: "10/12/2026 às 09:30", "de 01/12/2026 a 05/12/2026",
 * "até 3 dias úteis antes da abertura". Data e prazo relativo juntos saem os dois.
 */
export function textoDoPrazo(prazo: PrazoProcesso): string {
  const partes: string[] = [];
  if (prazo.data !== null && prazo.data_fim !== null) {
    partes.push(`de ${formatarDia(prazo.data)} a ${formatarDia(prazo.data_fim)}`);
  } else if (prazo.data !== null) {
    partes.push(`${formatarDia(prazo.data)}${prazo.hora === null ? '' : ` às ${prazo.hora}`}`);
  }
  if (prazo.dias_antes !== null) {
    const dias = prazo.dias_antes === 1 ? 'dia' : 'dias';
    const uteis = prazo.dias_uteis ? (prazo.dias_antes === 1 ? ' útil' : ' úteis') : '';
    partes.push(`até ${prazo.dias_antes} ${dias}${uteis} antes da abertura`);
  }
  return partes.join('; ');
}

// Folga contra o erro de ponto flutuante: 0.285 * 100 dá 28.499999999999996.
const FOLGA_ARREDONDAMENTO = 1e-9;

/**
 * Fração da API ("0.2415") em percentual inteiro ("24%"), meio para cima
 * ("0.285" → "29%"); nulo ou inválido vira travessão.
 */
export function formatarPercentual(fracao: string | null | undefined): string {
  // `== null` cobre também o campo ausente (front novo com API antiga).
  const n = fracao == null || fracao.trim() === '' ? NaN : Number(fracao);
  return Number.isFinite(n) ? `${Math.round(n * 100 + FOLGA_ARREDONDAMENTO)}%` : '—';
}

/** "HH:MM" no relógio de Brasília. */
export const formatarHora = (iso: string): string => horaMinuto(paredeBrasilia(instante(iso)));

export function formatarCnpj(cnpj: string | null): string {
  if (cnpj === null) return '—';
  const m = /^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/.exec(cnpj);
  return m === null ? cnpj : `${m[1]}.${m[2]}.${m[3]}/${m[4]}-${m[5]}`;
}

/** Só endereço http(s) vira link; vazio ou outro esquema (javascript:, ftp:...) dá nulo. */
export function linkHttp(link: string | null | undefined): string | null {
  const aparado = (link ?? '').trim();
  return /^https?:\/\//i.test(aparado) ? aparado : null;
}

const numero = (v: number, casas: number) =>
  v.toLocaleString('pt-BR', {minimumFractionDigits: casas, maximumFractionDigits: casas});

// A partir daqui "mil" arredondaria para "R$ 1.000 mil": vira "R$ 1,00 mi".
const LIMIAR_MILHAO = 999_500;

export function formatarValor(v: string | null): string {
  if (v === null || v.trim() === '') return '—';
  const n = Number(v);
  if (!Number.isFinite(n)) return '—';
  if (n >= LIMIAR_MILHAO) return `R$ ${numero(n / 1_000_000, 2)} mi`;
  if (n >= 1_000) return `R$ ${numero(n / 1_000, 0)} mil`;
  return reais(n);
}

// Valor ou município que a IA leu no edital (a fonte não publica): sem acerto medido, a conferir.
export const LIDO_PELA_IA = 'lido pela IA no edital, a conferir';
const DO_EDITAL = ` (${LIDO_PELA_IA})`;

type DadosDoEdital = Pick<
  EditalResumo,
  | 'valor_estimado'
  | 'orcamento_sigiloso'
  | 'valor_do_edital'
  | 'municipio'
  | 'uf'
  | 'municipio_do_edital'
  | 'fonte'
  | 'objeto'
>;

/** O valor do cartão: sem valor e com orçamento sigiloso no edital, "sigiloso" no lugar de "—". */
export const valorDoEdital = (e: DadosDoEdital): string =>
  e.valor_estimado === null && e.orcamento_sigiloso ? 'sigiloso' : formatarValor(e.valor_estimado);

/** O detalhe diz quando o valor ou o município veio do texto do edital, e não da fonte. */
export const valorComOrigem = (e: DadosDoEdital): string =>
  valorDoEdital(e) + (e.valor_do_edital ? DO_EDITAL : '');

// Contrato regional da Sanepar ("... GERENCIA OPERACIONAL REGIONAL DE UMUARAMA - GRUM, ..."):
// não tem uma cidade só. O nome da regional vai até o travessão, o parêntese, a vírgula, o ponto
// ou a sigla (GRUM, GRPG...).
const REGIONAL_SANEPAR =
  /GER[EÊ]NCIA\s+(?:OPERACIONAL\s+)?(?:DE\s+)?REGIONAL\s+(?:DE\s+)?([\p{L} ]+?)\s*(?=[-–(,.;]|\bGR[A-Z]{2}\b|$)/iu;

// O objeto da Sanepar vem em maiúsculas sem acento.
const ACENTOS: Record<string, string> = {
  maringa: 'Maringá',
  cambe: 'Cambé',
  paranavai: 'Paranavaí',
  mourao: 'Mourão',
  beltrao: 'Beltrão',
  cornelio: 'Cornélio',
  procopio: 'Procópio',
  paranagua: 'Paranaguá',
  uniao: 'União',
  vitoria: 'Vitória',
  iguacu: 'Iguaçu',
  ivaipora: 'Ivaiporã',
  telemaco: 'Telêmaco',
};
const MINUSCULAS = new Set(['de', 'da', 'do', 'das', 'dos']);

const nomeProprio = (texto: string): string =>
  texto
    .toLowerCase()
    .split(/\s+/)
    .map((p, i) =>
      i > 0 && MINUSCULAS.has(p) ? p : (ACENTOS[p] ?? p.charAt(0).toUpperCase() + p.slice(1)),
    )
    .join(' ');

/** "Região de Umuarama" quando o edital da Sanepar é de uma gerência regional inteira. */
export function regiaoDoEdital(e: Pick<EditalResumo, 'fonte' | 'objeto'>): string | null {
  if (e.fonte !== 'sanepar') return null;
  const nome = REGIONAL_SANEPAR.exec(e.objeto)?.[1]?.trim();
  return nome ? `Região de ${nomeProprio(nome)}` : null;
}

/** Município/UF; sem município e com regional da Sanepar no objeto, a região. */
export const localidadeDoEdital = (
  e: Pick<EditalResumo, 'municipio' | 'uf' | 'fonte' | 'objeto'>,
): string => localidade(e.municipio ?? regiaoDoEdital(e), e.uf);

export const localidadeComOrigem = (e: DadosDoEdital): string => {
  if (e.municipio === null && regiaoDoEdital(e) !== null)
    return `${localidadeDoEdital(e)} (vários municípios)`;
  return localidade(e.municipio, e.uf) + (e.municipio_do_edital ? DO_EDITAL : '');
};

// O Intl do pt-BR separa "R$" do número com espaço sem quebra (U+00A0);
// trocamos por espaço comum para o texto ser comparável e copiável.
const reais = (n: number) =>
  new Intl.NumberFormat('pt-BR', {style: 'currency', currency: 'BRL'})
    .format(n)
    .replace(/\u00a0/g, ' ');

// Unidades canônicas dos serviços-padrão (config/servicos.toml); outra aparece como veio.
const UNIDADES: Record<string, string> = {m2: 'm²', m3: 'm³'};

export const nomeUnidade = (unidade: string): string => UNIDADES[unidade] ?? unidade;

/**
 * Preço unitário por extenso, sem "mil"/"mi" (o centavo importa): "R$ 1.234,50/m³";
 * nulo ou inválido vira travessão.
 */
export function formatarPrecoUnitario(v: string | null, unidade: string): string {
  const valor = formatarReais(v);
  return valor === '—' ? valor : `${valor}/${nomeUnidade(unidade)}`;
}

/** Reais por extenso, com centavos e sem "mil"/"mi": "R$ 1.234,50"; nulo ou inválido, travessão. */
export function formatarReais(v: string | number | null | undefined): string {
  const n = v == null || (typeof v === 'string' && v.trim() === '') ? NaN : Number(v);
  return Number.isFinite(n) ? reais(n) : '—';
}

/** "05/2025" de uma data ISO ("2025-05-01"): só mês e ano, sem fuso. */
export function formatarMesAno(iso: string): string {
  const m = /^(\d{4})-(\d{2})/.exec(iso);
  return m === null ? iso : `${m[2]}/${m[1]}`;
}

const LIMITE_DESATUALIZADO_MS = 36 * 60 * 60 * 1000;

export function estaDesatualizado(atualizadoEm: string | null, agora: Date): boolean {
  return (
    atualizadoEm === null || agora.getTime() - instante(atualizadoEm) > LIMITE_DESATUALIZADO_MS
  );
}

/**
 * Linhas de serviço da FR, na ordem dos filtros: valor da API → nome de tela.
 * O tipo vem do api.d.ts (enum gerado do config/filtro.toml): linha nova ou
 * removida no filtro.toml faz o tsc falhar aqui até o front acompanhar.
 */
export const LINHAS: Record<Linha, string> = {
  redes: 'Redes',
  perdas: 'Perdas',
  comercial: 'Comercial',
  consultoria: 'Consultoria',
};

// `satisfies Record<UF, ...>` reprova UF a mais ou a menos que o filtro.toml.
const ORDEM_UFS = {SP: 0, PR: 1, PE: 2, MG: 3, DF: 4} satisfies Record<UF, number>;
export const UFS = Object.keys(ORDEM_UFS) as UF[];

export const ehLinha = (v: string): v is Linha => Object.hasOwn(LINHAS, v);
const FILTROS_VEREDITO = {apto: 0, verificar: 1, inapto: 2, sem_analise: 3} satisfies Record<
  FiltroVeredito,
  number
>;
export const ehFiltroVeredito = (v: string): v is FiltroVeredito =>
  Object.hasOwn(FILTROS_VEREDITO, v);

export const ROTULOS_TRIAGEM: Record<EstadoTriagem, string> = {
  avaliando: 'Avaliando',
  participar: 'Vamos participar',
  nao_vamos: 'Não vamos',
};
const FILTROS_TRIAGEM = {avaliando: 0, participar: 1, nao_vamos: 2, sem: 3} satisfies Record<
  FiltroTriagem,
  number
>;
export const ehFiltroTriagem = (v: string): v is FiltroTriagem => Object.hasOwn(FILTROS_TRIAGEM, v);

/** "Vamos participar (ana) · 28/11/2026 10:15"; sem `alterado_por`, só o rótulo. */
export const quemTriou = (t: Triagem): string =>
  t.alterado_por === ''
    ? ROTULOS_TRIAGEM[t.estado]
    : `${ROTULOS_TRIAGEM[t.estado]} (${t.alterado_por}) · ${formatarDataHora(t.alterado_em)}`;

/** As quatro colunas do Acompanhamento: as duas triagens e as duas etapas depois delas. */
export const ROTULOS_ETAPA: Record<EtapaDoQuadro['chave'], string> = {
  avaliando: ROTULOS_TRIAGEM.avaliando,
  participar: ROTULOS_TRIAGEM.participar,
  proposta_enviada: 'Proposta enviada',
  resultado: 'Resultado',
};

export const ROTULOS_RESULTADO: Record<NonNullable<Acompanhamento['resultado']>, string> = {
  vencemos: 'Vencemos',
  perdemos: 'Perdemos',
};

/** Por que perdemos: a lista fechada da API, na ordem em que a tela oferece. */
export const MOTIVOS_PERDA: Record<NonNullable<Acompanhamento['motivo']>, string> = {
  preco: 'Preço',
  inabilitacao: 'Inabilitação',
  desclassificacao: 'Desclassificação',
  prazo_perdido: 'Prazo perdido',
  cancelada: 'Licitação cancelada',
  outro: 'Outro',
};

/** "Vamos participar" (sem etapa), "Proposta enviada", "Resultado: vencemos" ou "Resultado: perdemos". */
export function textoDaEtapa(a: Pick<Acompanhamento, 'etapa' | 'resultado'> | null): string {
  if (a === null) return ROTULOS_ETAPA.participar;
  return a.resultado === null
    ? ROTULOS_ETAPA[a.etapa]
    : `Resultado: ${ROTULOS_RESULTADO[a.resultado].toLowerCase()}`;
}

export const ehUF = (v: string): v is UF => Object.hasOwn(ORDEM_UFS, v);

export const nomeLinha = (linha: string): string => (ehLinha(linha) ? LINHAS[linha] : linha);

export function localidade(municipio: string | null, uf: string | null): string {
  return municipio === null && uf === null ? '—' : `${municipio ?? '—'}/${uf ?? '—'}`;
}

/** Nome de tela de cada fonte; o tipo vem do enum gerado: fonte nova na API faz o tsc falhar aqui. */
export const NOMES_FONTE: Record<FonteEdital, string> = {
  pncp: 'PNCP',
  sanepar: 'Sanepar',
  compesa: 'Compesa',
  dae_jundiai: 'DAE Jundiaí',
  caesb: 'Caesb',
};

/** O id da fonte dentro do id público `<fonte>~<id>` (só o primeiro "~" separa). */
export function idNaFonte(idPublico: string): string {
  const posicao = idPublico.indexOf('~');
  return posicao < 0 ? idPublico : idPublico.slice(posicao + 1);
}

// Campos da comparação (src/radar/analise/comparacao.py). Campo novo sem nome
// aqui aparece como veio da API.
const CAMPOS: Record<string, string> = {
  capital_social_minimo: 'Capital social mínimo',
  patrimonio_liquido_minimo: 'Patrimônio líquido mínimo',
  garantia_proposta_percentual: 'Garantia da proposta',
  garantia_contratual_percentual: 'Garantia contratual',
  visita_tecnica: 'Visita técnica',
  consorcio: 'Consórcio',
  me_epp: 'Participação de ME/EPP',
  prazo_execucao_dias: 'Prazo de execução',
  documentos: 'Documentos de habilitação',
  atestados: 'Atestado técnico',
  subcontratacao: 'Subcontratação',
  qualificacao_pessoal: 'Qualificação do profissional',
  indice_lg: 'Liquidez geral (LG)',
  indice_lc: 'Liquidez corrente (LC)',
  indice_sg: 'Solvência geral (SG)',
  indice_eg: 'Endividamento geral (EG)',
};

export const nomeCampo = (campo: string): string => CAMPOS[campo] ?? campo;

/** O selo de aderência em texto: "apto", "verificar: Visita técnica", "sem análise · conferir edital". */
export function rotuloAderencia(
  veredito: EditalResumo['veredito'],
  motivo: string | null,
): string {
  if (veredito === null) return 'sem análise · conferir edital';
  if (veredito === 'verificar' && motivo !== null) return `verificar: ${nomeCampo(motivo)}`;
  return veredito;
}

/** Ordem padrão dos critérios de prioridade (a mesma do back). */
export const ORDEM_PADRAO: readonly Criterio[] = ['prazo', 'aderencia', 'valor', 'local'];

export const ROTULOS_CRITERIO: Record<Criterio, string> = {
  prazo: 'Prazo',
  aderencia: 'Aderência',
  valor: 'Valor',
  local: 'Local',
};

/** Põe `c` na frente; os outros mantêm a ordem. */
export const porEmPrimeiro = (ordem: readonly Criterio[], c: Criterio): Criterio[] => [
  c,
  ...ordem.filter(o => o !== c),
];

/** A prioridade do usuário só com os critérios que valem para o perfil. */
export const ordemAplicavel = (
  prioridade: readonly Criterio[],
  disponiveis: readonly Criterio[],
): Criterio[] => prioridade.filter(c => disponiveis.includes(c));

/** Hoje no calendário de Brasília, como "aaaa-mm-dd". */
export const hojeEmBrasilia = (agora: Date): string =>
  paredeBrasilia(agora.getTime()).toISOString().slice(0, 10);

/**
 * "aaaa-mm-dd" mais `meses` (o dia cai no último do mês quando não existe: 31/01 + 1 = 28/02),
 * a mesma regra de radar.coleta.contratos_pncp.somar_meses.
 */
export function somarMeses(dia: string, meses: number): string {
  const [ano, mes, d] = dia.split('-').map(Number);
  const total = mes - 1 + meses;
  const alvoAno = ano + Math.floor(total / 12);
  const alvoMes = (((total % 12) + 12) % 12) + 1;
  const ultimo = new Date(Date.UTC(alvoAno, alvoMes, 0)).getUTCDate();
  return `${alvoAno}-${dois(alvoMes)}-${dois(Math.min(d, ultimo))}`;
}

/** "aaaa-mm-dd" mais `dias` de calendário (negativo volta). */
export const somarDias = (dia: string, dias: number): string =>
  new Date(Date.parse(`${dia}T00:00:00Z`) + dias * UM_DIA_MS).toISOString().slice(0, 10);

/** Percentual que a API já manda de 0 a 100 ("48.5") em inteiro ("49%"); nulo vira travessão. */
export function formatarPercentual100(v: string | null): string {
  const n = v === null || v.trim() === '' ? NaN : Number(v);
  return Number.isFinite(n) ? `${Math.round(n + FOLGA_ARREDONDAMENTO)}%` : '—';
}

/** "1,2 mi", "250 mil" ou "9.000" habitantes; nulo vira travessão. */
export function formatarPopulacao(n: number | null): string {
  if (n === null) return '—';
  if (n >= LIMIAR_MILHAO) return `${numero(n / 1_000_000, 1)} mi`;
  if (n >= 10_000) return `${numero(n / 1_000, 0)} mil`;
  return numero(n, 0);
}

/** Perdas por ligação ("520.3") em "520 l/lig/dia"; nulo vira travessão. */
export function formatarPerdasLigacao(v: string | null): string {
  const n = v === null || v.trim() === '' ? NaN : Number(v);
  return Number.isFinite(n) ? `${numero(n, 0)} l/lig/dia` : '—';
}

type DelegacaoMercado = Pick<
  MunicipioMercado,
  'termino_delegacao' | 'termino_generico' | 'delegacao_vencida'
>;

/**
 * Fim da delegação para a tela: "06/2028"; a data em bloco do prestador (Sanepar, Compesa...)
 * não é do município, e a vencida pode ter sido renovada depois do ano-base. Sem data, nulo.
 */
export function textoDelegacao(m: DelegacaoMercado): string | null {
  if (m.termino_delegacao === null) return null;
  if (m.termino_generico) return 'data do contrato do prestador (genérica)';
  if (m.delegacao_vencida) {
    return `vencida em ${m.termino_delegacao.slice(0, 4)}? confirmar renovação`;
  }
  return formatarMesAno(m.termino_delegacao);
}

// Sigla que não identifica ninguém: código numérico, UF ou "PREFEITURA".
const SIGLA_VAZIA = /^(?:\d+|[A-Z]{2}|PREFEITURA)$/i;

/** Sigla do prestador; o nome se a sigla não diz nada; "vários prestadores" se forem mais de um. */
export function nomePrestador(m: Pick<MunicipioMercado, 'sigla_prestador' | 'prestador'>): string {
  const sigla = m.sigla_prestador?.trim() ?? '';
  if (sigla.includes(';') || (m.prestador ?? '').includes(';')) return 'vários prestadores';
  if (sigla !== '' && !SIGLA_VAZIA.test(sigla)) return sigla;
  return m.prestador ?? (sigla === '' ? '—' : sigla);
}

/** "82", "82 (perdas estimadas)" ou "dados insuficientes": a nota é do Radar, não do SINISA. */
export function textoPotencial(m: Pick<MunicipioMercado, 'potencial' | 'perdas_estimadas'>) {
  if (m.potencial === null) return 'dados insuficientes';
  return m.perdas_estimadas ? `${m.potencial} (perdas estimadas)` : String(m.potencial);
}

type IndicadoresMercado = DelegacaoMercado &
  Pick<
    MunicipioMercado,
    'perdas_distribuicao' | 'perdas_por_ligacao' | 'hidrometracao' | 'fonte' | 'perdas_estimadas'
  >;

/**
 * Uma linha dos indicadores do município: "Perdas 48% (SINISA 2023) · 520 l/lig/dia ·
 * hidrometração 72% · delegação até 06/2028". O que não tem dado fica de fora.
 */
export function resumoMercado(m: IndicadoresMercado): string {
  const estimadas = m.perdas_estimadas ? ' estimadas' : '';
  const perdas =
    m.perdas_distribuicao === null
      ? `Sem perdas medidas (${m.fonte})`
      : `Perdas${estimadas} ${formatarPercentual100(m.perdas_distribuicao)} (${m.fonte})`;
  const delegacao = textoDelegacao(m);
  return [
    perdas,
    m.perdas_por_ligacao === null ? null : formatarPerdasLigacao(m.perdas_por_ligacao),
    m.hidrometracao === null ? null : `hidrometração ${formatarPercentual100(m.hidrometracao)}`,
    delegacao === null
      ? null
      : m.termino_generico || m.delegacao_vencida
        ? `delegação: ${delegacao}`
        : `delegação até ${delegacao}`,
  ]
    .filter(p => p !== null)
    .join(' · ');
}

/** Página oficial dos resultados do SINISA (Ministério das Cidades). */
export const LINK_SINISA =
  'https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa/resultados-sinisa';


// "mão de obra" não é obra: sai do texto antes de classificar.
const MAO_DE_OBRA = /m[ãa]o[- ]de[- ]obra/gi;
// Software ou sistema que não é de abastecimento/esgoto: não dá para saber.
const SISTEMA =
  /\bsoftware\b|\bimplanta[çc][ãa]o d[eo] sistema\b(?! (?:de )?(?:abastecimento|esgot|[áa]gua|adu[çc][ãa]o))/i;
// Verbos de serviço de engenharia: com eles, "com fornecimento de materiais" não é compra.
const SERVICO =
  /\b(?:execu[çc][ãa]o|instala[çc][ãa]o|implanta[çc][ãa]o de (?:redes?|adutoras?|ramais?)|perfura[çc][ãa]o|manuten[çc][ãa]o|assentamento|constru[çc][ãa]o)\b/i;
// Outros termos de obra ou engenharia (sem verbo de serviço).
const ENGENHARIA =
  /\b(?:obras?|engenharia|amplia[çc][ãa]o|reforma|pavimenta[çc][ãa]o|recupera[çc][ãa]o|implanta[çc][ãa]o)\b/i;
// Compra: só quando o objeto começa por ela.
const COMPRA = /^\s*(?:aquisi[çc][ãa]o|compra|fornecimento|loca[çc][ãa]o)\b/i;

/** `engenharia`, `comum` ou `indefinida` (não dá para saber pelo objeto e pelas linhas). */
export type Natureza = 'engenharia' | 'comum' | 'indefinida';

/**
 * Natureza do objeto para o piso de inexequibilidade (que só vale para obra e engenharia):
 * - `comum`: começa por aquisição, compra, fornecimento ou locação, sem verbo de serviço;
 * - `indefinida`: compra com serviço junto ("fornecimento e instalação"), sistema/software,
 *   ou nenhum sinal; a tela mostra o piso com a ressalva "se for obra/serviço de engenharia";
 * - `engenharia`: verbo de serviço, termo de obra ou linha "redes", sem sinal de compra.
 */
export function naturezaDoObjeto(e: Pick<EditalResumo, 'objeto' | 'linhas'>): Natureza {
  const texto = e.objeto.replace(MAO_DE_OBRA, ' ');
  if (SISTEMA.test(texto)) return 'indefinida';
  const servico = SERVICO.test(texto);
  if (COMPRA.test(texto)) return servico ? 'indefinida' : 'comum';
  if (servico || ENGENHARIA.test(texto) || e.linhas.includes('redes')) return 'engenharia';
  return 'indefinida';
}

/** As duas regras de piso de inexequibilidade, em texto (a régua e os preços usam o mesmo). */
export const LEI_DO_PISO = {
  lei_14133:
    'Lei 14.133 art. 59 §4º: em obras e serviços de engenharia, propostas abaixo de 75% do ' +
    'estimado serão consideradas inexequíveis (presunção relativa, segundo o TCU)',
  lei_13303:
    'Lei 13.303 art. 56 §3º: em obras e serviços de engenharia, 70% do menor valor entre o ' +
    'orçamento e a média das propostas acima de 50% do orçamento — depende das propostas',
} as const;

/**
 * Atribuição CC-BY 4.0 dos avisos dos diários (Querido Diário): a mesma de
 * radar.coleta.querido_diario (fonte, link da licença e aviso de modificação).
 */
export const ATRIBUICAO_DIARIOS = {
  atribuicao: 'Fonte: Querido Diário (Open Knowledge Brasil), licença CC-BY 4.0',
  licenca_url: 'https://creativecommons.org/licenses/by/4.0/deed.pt_BR',
  nota:
    'Só campos extraídos do diário (tipo, números, datas e órgão): o texto dele não é reproduzido; o objeto mostrado é o do edital casado.',
} as const;

/** A régua de desconto que vale para o edital: a primeira de uma linha dele, com mediana e casos. */
export function reguaDoEdital<R extends Pick<Regua, 'linha' | 'mediana' | 'poucos_casos'>>(
  linhas: readonly string[],
  reguas: readonly R[],
): R | undefined {
  return reguas.find(
    r => r.linha !== null && linhas.includes(r.linha) && r.mediana !== null && !r.poucos_casos,
  );
}

/**
 * Valor estimado menos o desconto mediano de quem vence no órgão: usa a primeira régua de
 * uma linha do edital que tenha mediana e casos suficientes. Sem valor ou sem régua, null.
 */
export function corteProvavel(
  valorEstimado: string | null,
  linhas: readonly string[],
  reguas: readonly Pick<Regua, 'linha' | 'mediana' | 'poucos_casos'>[],
): number | null {
  const valor = valorEstimado === null || valorEstimado.trim() === '' ? NaN : Number(valorEstimado);
  if (!Number.isFinite(valor)) return null;
  const regua = reguaDoEdital(linhas, reguas);
  const mediana = regua?.mediana == null ? NaN : Number(regua.mediana);
  return Number.isFinite(mediana) ? valor * (1 - mediana) : null;
}
