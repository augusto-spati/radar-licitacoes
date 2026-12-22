import contratosExemplo from './contratos-exemplo.json';
import exemplo from './exemplo.json';
import exemploVaiSair from './exemplo-vai-sair.json';
import {
  ANOTACAO_MAX,
  DETALHE_ANOTACOES_CHEIAS,
  DETALHE_VISOES_CHEIAS,
  ITEM_CHECKLIST_MAX,
  agendaExemplo,
  alteradoHaPouco,
  chaveDeVisao,
  consultaDeVisao,
  contestacaoValida,
  erroApi,
  etapaValida,
  nomeDeVisao,
  saudeColetasExemplo,
  saudeIaExemplo,
  textoValido,
} from './exemploAcoes';
import {
  DETALHE_PERFIL_ALTERADO,
  PERFIL_FICTICIO,
  PERFIL_FICTICIO_EM,
  pendenciasExemplo,
  perfilGravadoExemplo,
} from './exemploPerfil';
import type {Fonte, Filtros} from './fonte';
import {
  ATRIBUICAO_DIARIOS,
  DIAS_DECIDIR,
  DIAS_RETA_FINAL,
  ORDEM_PADRAO,
  diasAteEncerrar,
  ehNovo,
  hojeEmBrasilia,
  instante,
  nomeCampo,
  somarDias,
  somarMeses,
} from './formatos';
import type {
  Acompanhamento,
  Adiamento,
  AlteracaoPerfil,
  Analise,
  Anotacao,
  CartaoAcompanhamento,
  Contestacao,
  ContratoAVencer,
  Criterio,
  EditalDetalhe,
  EditalResumo,
  EtapaDoQuadro,
  ItemChecklist,
  Lista,
  Painel,
  Perfil,
  PrazoDaSemana,
  Preferencias,
  Quadro,
  SecaoDoPainel,
  SugestaoChecklist,
  Triagem,
  ItemVaiSair,
  Visao,
} from './tipos';

type Dados = {atualizado_em: string | null; editais: EditalDetalhe[]};

// O exemplo.json é anterior aos campos de veredito, triagem, primeira visita, prazo a
// confirmar e dados tirados do edital: quando faltam, sem análise, sem triagem, "visto" na data
// de publicação, prazo conhecido, valor e município da fonte e sem propostas.
type Opcionais =
  | 'veredito'
  | 'triagem'
  | 'motivo_verificar'
  | 'primeiro_visto_em'
  | 'prazo_a_confirmar'
  | 'valor_do_edital'
  | 'municipio_do_edital'
  | 'orcamento_sigiloso'
  | 'mudancas'
  | 'proponentes';
type Bruto = Omit<EditalDetalhe, Opcionais> & Partial<Pick<EditalDetalhe, Opcionais>>;
const completar = (e: Bruto): EditalDetalhe => ({
  ...e,
  veredito: e.veredito ?? null,
  triagem: e.triagem ?? null,
  motivo_verificar: e.motivo_verificar ?? null,
  primeiro_visto_em: e.primeiro_visto_em ?? e.data_publicacao,
  prazo_a_confirmar: e.prazo_a_confirmar ?? false,
  valor_do_edital: e.valor_do_edital ?? false,
  municipio_do_edital: e.municipio_do_edital ?? false,
  orcamento_sigiloso: e.orcamento_sigiloso ?? false,
  mudancas: e.mudancas ?? [],
  proponentes: e.proponentes ?? [],
});
const dadosExemplo: Dados = {
  ...(exemplo as {atualizado_em: string | null; editais: Bruto[]}),
  editais: (exemplo as {editais: Bruto[]}).editais.map(completar),
};

// Análise FICTÍCIA (o exemplo é público), só do primeiro edital: campos com acerto medido e
// campos lidos pela IA ainda não conferidos (`medido: false`), como a API devolve.
const TRECHO_EXEMPLO = {documento: 'edital-exemplo.pdf', verificacao: '' as const};
function analiseExemplo(id: string): Analise {
  return {
    id_publico: id,
    modelo: 'amazon.nova-lite-v1:0',
    versao_prompt: 'exemplo',
    criada_em: '2026-11-26T09:00:00-03:00',
    veredito: 'verificar',
    incompleta: false,
    aviso:
      'Exigências extraídas do edital por IA. Se a IA deixou passar alguma, ela não aparece aqui. Confira cada item no trecho e na página indicados.',
    documentos_lidos: 1,
    documentos_disponiveis: 1,
    itens: [
      {
        ...TRECHO_EXEMPLO,
        campo: 'capital_social_minimo',
        situacao: 'atende',
        exigido: 'R$ 150.000,00',
        perfil: 'R$ 1.000.000,00',
        motivo: 'perfil ≥ exigido',
        trecho: 'capital social mínimo de R$ 150.000,00',
        pagina: 12,
        medido: true,
      },
      {
        ...TRECHO_EXEMPLO,
        campo: 'consorcio',
        situacao: 'atende',
        exigido: 'permitido',
        perfil: 'participa sozinha',
        motivo: 'sem impedimento',
        trecho: 'será admitida a participação de empresas reunidas em consórcio',
        pagina: 8,
        medido: true,
      },
      {
        ...TRECHO_EXEMPLO,
        campo: 'subcontratacao',
        situacao: 'verificar',
        exigido: 'vedada',
        perfil: 'não informado',
        motivo: 'o perfil não informa',
        trecho: 'é vedada a subcontratação do objeto',
        pagina: 21,
        medido: false,
      },
      {
        ...TRECHO_EXEMPLO,
        campo: 'indice_lg',
        situacao: 'atende',
        exigido: 'LG ≥ 1',
        perfil: 'LG = 1,8',
        motivo: 'dentro do limite',
        trecho: 'Liquidez Geral (LG) igual ou superior a 1,00',
        pagina: 14,
        medido: false,
      },
    ],
    riscos: [
      {
        documento: 'edital-exemplo.pdf',
        campo: 'pagamento',
        tipo: '',
        texto: 'medição mensal; prazo de 30 dias',
        numero: '30',
        unidade: 'dias',
        conflito: false,
        numero_a_conferir: false,
        trecho: 'o pagamento será efetuado em até 30 dias após a medição mensal',
        pagina: 30,
        medido: false,
      },
    ],
    prazos_processo: [
      {
        documento: 'edital-exemplo.pdf',
        tipo: 'impugnacao',
        data: null,
        hora: null,
        data_hora: null,
        data_fim: null,
        dias_antes: 3,
        dias_uteis: true,
        trecho: 'até 3 dias úteis antes da data de abertura',
        pagina: 2,
        medido: false,
      },
    ],
    documentos: [
      {
        titulo: 'edital-exemplo.pdf',
        url: 'https://exemplo.invalid/edital-exemplo.pdf',
        paginas: 40,
        paginas_total: 40,
        status: 'extraido',
        baixado: true,
        zip_sem_edital: false,
      },
    ],
  };
}

// Rescindidos ficam na lista por 12 meses (radar.coleta.contratos_pncp.MESES_RESCINDIDOS).
const MESES_RESCINDIDOS = 12;
// Mesmo tamanho de seção do painel do back (radar.editais.painel.LIMITE_SECAO).
const LIMITE_SECAO = 30;
// E o de "Não vamos" recentes (radar.editais.painel.LIMITE_NAO_VAMOS).
const LIMITE_NAO_VAMOS = 5;
// E o tamanho máximo do motivo (radar.editais.triagem.MOTIVO_MAX).
const MOTIVO_MAX = 200;
// E a folga dos atrasados do "Vai sair" (radar.pca.consulta.DIAS_ATRASO).
const DIAS_ATRASO_PCA = 90;
const DIA_MS = 24 * 60 * 60 * 1000;
// "Ver depois" vai de amanhã a 60 dias à frente (radar.editais.acoes.DIAS_ADIAR_MAX).
const DIAS_ADIAR_MAX = 60;
// Tetos por edital e por usuário (radar.editais: ITENS_CHECKLIST_MAX, ANOTACOES_POR_AUTOR_MAX,
// CONTESTACOES_MAX e VISOES_MAX).
const ITENS_CHECKLIST_MAX = 100;
const ANOTACOES_MAX = 50;
const CONTESTACOES_MAX = 100;
const VISOES_MAX = 10;
// O resultado fica no quadro por 90 dias e o "Vamos participar" encerrado, por uma semana
// (radar.editais.acompanhamento).
const DIAS_RESULTADO_NO_QUADRO = 90;
const DIAS_PARTICIPAR_ENCERRADO = 7;
// Quem grava na fonte de exemplo.
const QUEM = 'local';

// Mesma semântica de GET /api/editais: linha pelos itens de `linhas`, UFs por
// pertencimento (sem diferenciar caixa), sem `todos` só os abertos (situação
// "aberta" e prazo futuro; sem prazo só o "data a confirmar"), ordenado por encerramento
// crescente com nulos por último. O recorte (encerra em N dias, novos, vereditos) segue as
// regras do back: dias de calendário de Brasília, 3 dias de novo, sem_analise = veredito nulo,
// `triagens` (com "sem" = sem triagem) ou, sem elas, "Não vamos" escondido salvo `naoVamos`.
// "sem" é a fila de decisão: o adiado ("ver depois") fica fora dela, salvo na reta final.
const diasDoPrazo = (e: EditalResumo, agora: Date): number =>
  e.data_encerramento_proposta === null
    ? Infinity
    : diasAteEncerrar(e.data_encerramento_proposta, agora);

/** Mesma regra de radar.editais.filtro.fora_da_fila. */
const foraDaFila = (e: EditalResumo, agora: Date): boolean =>
  (e.adiado_ate ?? null) !== null && diasDoPrazo(e, agora) > DIAS_RETA_FINAL;

const naTriagem = (e: EditalResumo, triagens: NonNullable<Filtros['triagens']>, agora: Date) =>
  e.triagem ? triagens.includes(e.triagem.estado) : triagens.includes('sem') && !foraDaFila(e, agora);

const estaAberto = (e: EditalDetalhe, agora: Date) =>
  e.situacao_normalizada === 'aberta' &&
  (e.data_encerramento_proposta === null
    ? e.prazo_a_confirmar
    : instante(e.data_encerramento_proposta) > agora.getTime());

function selecionar(
  editais: EditalDetalhe[],
  {
    linha,
    ufs,
    todos = false,
    encerraEmDias,
    novos = false,
    vereditos,
    triagens,
    naoVamos,
    adiados,
  }: Filtros,
  agora: Date,
): EditalDetalhe[] {
  const ufsPedidas = ufs && ufs.length > 0 ? new Set(ufs.map(u => u.toUpperCase())) : null;
  const chave = (e: EditalDetalhe) =>
    e.data_encerramento_proposta === null ? Infinity : instante(e.data_encerramento_proposta);
  return editais
    .filter(e => linha === undefined || e.linhas.includes(linha))
    .filter(e => ufsPedidas === null || (e.uf !== null && ufsPedidas.has(e.uf.toUpperCase())))
    .filter(e => todos || estaAberto(e, agora))
    .filter(
      e =>
        encerraEmDias === undefined ||
        (e.data_encerramento_proposta !== null &&
          diasAteEncerrar(e.data_encerramento_proposta, agora) <= encerraEmDias),
    )
    .filter(e => !novos || ehNovo(e.primeiro_visto_em ?? null, agora))
    .filter(
      e =>
        vereditos === undefined ||
        vereditos.length === 0 ||
        vereditos.includes(e.veredito ?? 'sem_analise'),
    )
    .filter(e =>
      triagens !== undefined && triagens.length > 0
        ? naTriagem(e, triagens, agora)
        : naoVamos === true || e.triagem?.estado !== 'nao_vamos',
    )
    .filter(e => adiados !== true || (e.adiado_ate ?? null) !== null)
    .sort((a, b) => chave(a) - chave(b));
}

const secao = (chave: SecaoDoPainel['chave'], editais: EditalDetalhe[], limite: number) => ({
  chave,
  total: editais.length,
  editais: editais.slice(0, limite),
});

// Mesmas regras de radar.editais.painel.separar_painel (sem veredito: o exemplo não tem análise).
function separarPainel(base: EditalDetalhe[], hoje: Date) {
  const dias = (e: EditalDetalhe) => diasDoPrazo(e, hoje);
  const triados = base.filter(e => e.triagem !== null);
  const naoVamos = triados.filter(e => e.triagem?.estado === 'nao_vamos');
  const seguindo = triados.filter(e => !naoVamos.includes(e));
  const reta = seguindo.filter(e => dias(e) <= DIAS_RETA_FINAL);
  // O adiado fora da fila não entra em Decidir, em Mais adiante nem em "novos".
  const livres = base.filter(e => e.triagem === null && !foraDaFila(e, hoje));
  const decidir = livres.filter(e => dias(e) <= DIAS_DECIDIR);
  const recentes = [...naoVamos].sort(
    (a, b) => instante(b.triagem?.alterado_em ?? '') - instante(a.triagem?.alterado_em ?? ''),
  );
  return {
    reta,
    decidir,
    acompanhando: seguindo.filter(e => !reta.includes(e)),
    adiante: livres.filter(e => !decidir.includes(e)),
    naoVamos,
    recentes,
    livres,
  };
}

/** O que do perfil decide quais critérios valem e as faixas de Aderência, Valor e Local. */
export type PerfilOrdenacao = {
  considerarVeredito: boolean;
  ufSede: string | null;
  valorMaximoObra: number | null;
};

// Perfil FICTÍCIO (o exemplo é público e não carrega dado de ninguém). MG é uma UF do
// exemplo.json com edital em Decidir que não é o primeiro por prazo (no relógio do e2e,
// 26/11/2026 12:00, o primeiro é do PR): assim o Local muda a ordem de verdade. Sem análise,
// Aderência fica de fora.
export const PERFIL_EXEMPLO: PerfilOrdenacao = {
  considerarVeredito: false,
  ufSede: 'MG',
  valorMaximoObra: 5_000_000,
};

/** Mesmas regras de radar.editais.prioridade.criterios_disponiveis (Prazo e Valor valem sempre). */
export const disponiveisDe = (p: PerfilOrdenacao): Criterio[] =>
  ORDEM_PADRAO.filter(
    c =>
      c === 'prazo' ||
      (c === 'aderencia' && p.considerarVeredito) ||
      c === 'valor' ||
      (c === 'local' && p.ufSede !== null),
  );

const erro422 = () => erroApi(422);

/**
 * Mesmas regras de radar.editais.prioridade.resolver_prioridade: critério repetido ou
 * indisponível dá 422; o que falta é completado na ordem padrão; sem ordem, os disponíveis.
 */
export function resolverOrdem(ordem: Criterio[] | undefined, disponiveis: Criterio[]): Criterio[] {
  const escolhidos: Criterio[] = [];
  for (const c of ordem ?? []) {
    if (escolhidos.includes(c) || !disponiveis.includes(c)) throw erro422();
    escolhidos.push(c);
  }
  return [...escolhidos, ...disponiveis.filter(c => !escolhidos.includes(c))];
}

const VEREDITO_FAIXA: Record<string, number> = {apto: 0, verificar: 1};
const SEM_ANALISE = 2;
const INAPTO = 3;

const prazoExato = (e: EditalResumo) =>
  e.data_encerramento_proposta === null ? Infinity : instante(e.data_encerramento_proposta);

// Faixa de cada critério (menor vem antes); as mesmas do back (radar.editais.filtro).
function faixa(c: Criterio, e: EditalResumo, p: PerfilOrdenacao): number[] {
  // Prazo exato, como o back: a faixa deixava "encerra amanhã" atrás de um de 7 dias.
  if (c === 'prazo') return [prazoExato(e)];
  if (c === 'aderencia') {
    if (e.veredito === null || e.veredito === undefined) return [SEM_ANALISE];
    return [VEREDITO_FAIXA[e.veredito] ?? INAPTO];
  }
  if (c === 'valor') {
    // Com teto: faixa, depois o maior valor primeiro só dentro de "cabe"; fora dela a chave
    // empata. Sem teto: com valor, do maior para o menor; sem valor por último.
    if (e.valor_estimado === null) return p.valorMaximoObra === null ? [1, 0] : [2, 0];
    const valor = Number(e.valor_estimado);
    if (p.valorMaximoObra === null) return [0, -valor];
    return valor <= p.valorMaximoObra ? [0, -valor] : [1, 0];
  }
  return [e.uf !== null && e.uf === p.ufSede ? 0 : 1];
}

/**
 * Ordena pelas faixas dos critérios, na ordem dada (já resolvida); desempate pelo prazo
 * exato (nulo por último), depois `fonte` e `id_publico`.
 */
export function ordenarPorPrioridade<T extends EditalResumo>(
  editais: T[],
  ordem: Criterio[],
  perfil: PerfilOrdenacao,
): T[] {
  const faixas = new Map(editais.map(e => [e, ordem.flatMap(c => faixa(c, e, perfil))]));
  return [...editais].sort((a, b) => {
    const fa = faixas.get(a) ?? [];
    const fb = faixas.get(b) ?? [];
    for (let i = 0; i < fa.length; i += 1) if (fa[i] !== fb[i]) return fa[i] - fb[i];
    const pa = prazoExato(a);
    const pb = prazoExato(b);
    if (pa !== pb) return pa < pb ? -1 : 1;
    if (a.fonte !== b.fonte) return a.fonte < b.fonte ? -1 : 1;
    return a.id_publico < b.id_publico ? -1 : a.id_publico > b.id_publico ? 1 : 0;
  });
}

const PERMUTACAO_ERRADA = (p: Criterio[]) =>
  p.length !== ORDEM_PADRAO.length || ORDEM_PADRAO.some(c => !p.includes(c));

export function criarFonteExemplo(
  agora: () => Date = () => new Date(),
  dados: Dados = dadosExemplo,
  perfil: PerfilOrdenacao = PERFIL_EXEMPLO,
): Fonte {
  const disponiveis = disponiveisDe(perfil);
  // Preferência só em memória: some ao recarregar a página.
  let prioridade: Criterio[] = [...ORDEM_PADRAO];
  const preferencias = (): Preferencias => ({prioridade: [...prioridade], disponiveis});
  const triagens = new Map<string, Triagem>();
  // O resto do que a empresa grava, também só em memória.
  const etapas = new Map<string, Acompanhamento>();
  const adiamentos = new Map<string, Adiamento>();
  const checklists = new Map<string, ItemChecklist[]>();
  const anotacoes = new Map<string, Anotacao[]>();
  const contestacoes = new Map<string, Contestacao[]>();
  let visoes: Visao[] = [];
  // O perfil da empresa (fictício) e quem o alterou, do mais novo para o mais velho.
  let perfilDaEmpresa: Perfil = {
    dados: PERFIL_FICTICIO,
    alterado_por: 'exemplo',
    alterado_em: PERFIL_FICTICIO_EM,
    recalculo_pendente: false,
    pode_editar: true,
  };
  let alteracoesDoPerfil: AlteracaoPerfil[] = [{por: 'exemplo', em: PERFIL_FICTICIO_EM}];
  let proximaAnotacao = 1;
  const hoje = () => hojeEmBrasilia(agora());
  // O adiamento vale até a véspera do dia de volta; vencido, fica sem efeito.
  const adiadoAte = (id: string): string | null => {
    const ate = adiamentos.get(id)?.ate;
    return ate !== undefined && ate > hoje() ? ate : null;
  };
  const editais = () =>
    dados.editais.map(e => ({
      ...e,
      triagem: triagens.get(e.id_publico) ?? null,
      adiado_ate: adiadoAte(e.id_publico),
      // Como o resumo da API: a etapa gravada, que trava a triagem.
      etapa: etapas.get(e.id_publico)?.etapa ?? null,
    }));
  const existe = (id: string) => dados.editais.some(e => e.id_publico === id);
  const exigir = (id: string) => {
    if (!existe(id)) throw erroApi(404);
  };
  const temAnalise = (id: string) => id === dados.editais[0]?.id_publico;
  // Como radar.editais.acompanhamento._sugestoes: "<nome do campo>: <exigido>", sem o que já
  // está na lista.
  const sugestoes = (id: string): SugestaoChecklist[] => {
    const naLista = new Set((checklists.get(id) ?? []).map(i => i.item));
    return (temAnalise(id) ? analiseExemplo(id).itens : [])
      .map(({campo, exigido}) => ({campo, exigido, texto: `${nomeCampo(campo)}: ${exigido}`}))
      .filter(s => !naLista.has(s.texto));
  };
  const cartao = (e: EditalDetalhe, momento: Date): CartaoAcompanhamento => {
    const itens = checklists.get(e.id_publico) ?? [];
    return {
      ...e,
      acompanhamento: etapas.get(e.id_publico) ?? null,
      checklist_feitos: itens.filter(i => i.feito).length,
      checklist_total: itens.length,
      alterado: alteradoHaPouco(e.mudou_em, momento),
    };
  };
  // Mesmas colunas de radar.editais.acompanhamento.quadro: com etapa gravada o edital fica na
  // coluna dela (aberto ou não; resultado, só o dos últimos 90 dias); sem ela, na da triagem
  // se está aberto ou é um "Vamos participar" encerrado há até uma semana.
  const quadro = (momento: Date): Quadro => {
    const todos = editais();
    const abertos = selecionar(todos, {triagens: ['avaliando', 'participar']}, momento);
    const desde = (dias: number) => momento.getTime() - dias * DIA_MS;
    const recemEncerrado = (e: EditalDetalhe) =>
      e.triagem?.estado === 'participar' &&
      e.data_encerramento_proposta !== null &&
      instante(e.data_encerramento_proposta) >= desde(DIAS_PARTICIPAR_ENCERRADO);
    const colunas: Record<EtapaDoQuadro['chave'], EditalDetalhe[]> = {
      avaliando: [],
      participar: [],
      proposta_enviada: [],
      resultado: [],
    };
    for (const e of todos) {
      const linha = etapas.get(e.id_publico);
      const estado = e.triagem?.estado;
      if (linha !== undefined) {
        const noQuadro =
          linha.etapa !== 'resultado' ||
          instante(linha.alterado_em) >= desde(DIAS_RESULTADO_NO_QUADRO);
        if (noQuadro) colunas[linha.etapa].push(e);
      } else if (
        estado !== undefined &&
        estado !== 'nao_vamos' &&
        (abertos.includes(e) || recemEncerrado(e))
      ) {
        colunas[estado].push(e);
      }
    }
    const porPrazo = (lista: EditalDetalhe[]) => ordenarPorPrioridade(lista, ['prazo'], perfil);
    const registradoEm = (e: EditalDetalhe) => instante(etapas.get(e.id_publico)?.alterado_em ?? '');
    const ordenadas: typeof colunas = {
      avaliando: porPrazo(colunas.avaliando),
      participar: porPrazo(colunas.participar),
      proposta_enviada: porPrazo(colunas.proposta_enviada),
      resultado: [...colunas.resultado].sort((a, b) => registradoEm(b) - registradoEm(a)),
    };
    // A semana cobre as três primeiras etapas; o exemplo só conhece o encerramento.
    const comPrazo = [...ordenadas.avaliando, ...ordenadas.participar, ...ordenadas.proposta_enviada];
    const semana: PrazoDaSemana[] = comPrazo
      .flatMap(e => (e.data_encerramento_proposta === null ? [] : [{e, quando: e.data_encerramento_proposta}]))
      .filter(
        ({e, quando}) =>
          instante(quando) >= momento.getTime() && diasDoPrazo(e, momento) <= DIAS_RETA_FINAL,
      )
      .map(({e, quando}) => ({
        id_publico: e.id_publico,
        objeto: e.objeto,
        orgao_nome: e.orgao_nome,
        tipo: 'encerramento' as const,
        quando,
        ate: null,
        dia_inteiro: false,
        a_conferir: false,
      }))
      .sort((a, b) => a.quando.localeCompare(b.quando));
    const chaves = Object.keys(ordenadas) as EtapaDoQuadro['chave'][];
    return {
      etapas: chaves.map(chave => ({chave, editais: ordenadas[chave].map(e => cartao(e, momento))})),
      semana,
    };
  };
  return {
    listar: async (f): Promise<Lista> => ({
      atualizado_em: dados.atualizado_em,
      editais: ordenarPorPrioridade(
        selecionar(editais(), f, agora()),
        resolverOrdem(f.ordem, disponiveis),
        perfil,
      ),
      perfil_exemplo: true,
    }),
    painel: async (ordem): Promise<Painel> => {
      const hoje = agora();
      const base = ordenarPorPrioridade(
        selecionar(editais(), {naoVamos: true}, hoje),
        resolverOrdem(ordem, disponiveis),
        perfil,
      );
      const p = separarPainel(base, hoje);
      return {
        atualizado_em: dados.atualizado_em,
        perfil_exemplo: true,
        coleta: [],
        contadores: {
          abertos: base.length - p.naoVamos.length,
          decidir: p.decidir.length,
          novos: p.livres.filter(e => ehNovo(e.primeiro_visto_em ?? null, hoje)).length,
          reta_final: p.reta.length,
        },
        secoes: [
          secao('reta_final', p.reta, LIMITE_SECAO),
          secao('decidir', p.decidir, LIMITE_SECAO),
          secao('acompanhando', p.acompanhando, LIMITE_SECAO),
          secao('mais_adiante', p.adiante, LIMITE_SECAO),
          {
            chave: 'nao_vamos',
            total: p.naoVamos.length,
            editais: p.recentes.slice(0, LIMITE_NAO_VAMOS),
          },
        ],
      };
    },
    preferencias: async () => preferencias(),
    // O exemplo não tem embeddings: a seção mostra que a lista ainda não foi calculada.
    talvezInteresse: async () => ({
      dias: 30,
      calculado_em: null,
      metodo: null,
      rotulos: 0,
      itens: [],
    }),
    // O exemplo não traz avisos de diário: a página mostra a lista vazia (com a atribuição).
    avisosDiario: async dias => ({...ATRIBUICAO_DIARIOS, dias, cortada: false, avisos: []}),
    salvarPrioridade: async nova => {
      // Como PreferenciasIn: só uma permutação dos quatro critérios (a API responde 422).
      if (PERMUTACAO_ERRADA(nova)) throw erro422();
      prioridade = [...nova];
      return preferencias();
    },
    obter: async id => {
      const achado = editais().find(e => e.id_publico === id);
      return achado ? {...achado, acompanhamento: etapas.get(id) ?? null} : null;
    },
    // Só o primeiro edital tem análise (fictícia); os outros mostram "ainda não analisado".
    analise: async id =>
      temAnalise(id) ? {...analiseExemplo(id), contestacoes: contestacoes.get(id) ?? []} : null,
    // Nem histórico do órgão: o detalhe mostra "sem histórico".
    historico: async () => null,
    // Nem preços de referência: o detalhe mostra "sem preços".
    precos: async () => null,
    // Nem pontos contestáveis (dependem da análise).
    contestaveis: async () => null,
    // Nem planilha orçamentária: o detalhe mostra "sem planilha".
    planilha: async () => null,
    status: async () => ({atualizado_em: dados.atualizado_em}),
    // Contratos FICTÍCIOS (o exemplo é público); mesma janela, UF e ordem da API.
    // Rescindidos há até 12 meses primeiro (do mais recente), depois a janela pela vigência.
    contratosAVencer: async ({meses, ufs}) => {
      const hoje = hojeEmBrasilia(agora());
      const fim = somarMeses(hoje, meses);
      const desde = somarMeses(hoje, -MESES_RESCINDIDOS);
      const pedidas = ufs && ufs.length > 0 ? new Set<string>(ufs) : null;
      const entra = (c: ContratoAVencer) =>
        c.rescindido_em !== null
          ? c.rescindido_em >= desde
          : c.vigencia_fim_efetiva >= hoje && c.vigencia_fim_efetiva <= fim;
      const chave = (c: ContratoAVencer) =>
        c.rescindido_em === null ? `1${c.vigencia_fim_efetiva}` : `0${9e7 - Number(c.rescindido_em.replaceAll('-', ''))}`;
      const contratos = (contratosExemplo.contratos as ContratoAVencer[])
        .filter(entra)
        .filter(c => pedidas === null || (c.uf !== null && pedidas.has(c.uf)))
        .sort((a, b) => chave(a).localeCompare(chave(b)));
      return {hoje, meses, total: contratos.length, limite: 1000, contratos};
    },
    // O exemplo é público e não traz os indicadores do SINISA: tabela vazia e sem selo.
    mercado: async () => ({total: 0, municipios: []}),
    mercadoDoEdital: async () => null,
    // Triagem só em memória: some ao recarregar a página.
    triar: async (id, estado, motivo) => {
      exigir(id);
      // Como radar.editais.triagem._motivo_valido: aparado, vazio vira nulo, até 200 caracteres
      // e só com "Não vamos" (a API responde 422).
      const limpo = (motivo ?? '').trim() || null;
      if (limpo !== null && (limpo.length > MOTIVO_MAX || estado !== 'nao_vamos')) {
        throw erro422();
      }
      // Com etapa registrada a triagem não muda: a etapa tem de ser desfeita antes (409).
      if (etapas.has(id) && estado !== 'participar') throw erroApi(409);
      const triagem: Triagem = {
        estado,
        motivo: limpo,
        alterado_por: 'local',
        alterado_em: agora().toISOString(),
      };
      triagens.set(id, triagem);
      // Triar apaga o "ver depois": quem desfaz a triagem recebe o edital de volta na fila.
      adiamentos.delete(id);
      return triagem;
    },
    limparTriagem: async id => {
      exigir(id);
      if (etapas.has(id)) throw erroApi(409);
      triagens.delete(id);
    },
    saudeColetas: async () => saudeColetasExemplo(dados),
    saudeIa: async () => saudeIaExemplo(dados.editais[0], agora()),
    acompanhamento: async () => quadro(agora()),
    marcarEtapa: async (id, etapa) => {
      const valida = etapaValida(etapa);
      exigir(id);
      // A etapa só existe depois de "Vamos participar" (409).
      if (triagens.get(id)?.estado !== 'participar') throw erroApi(409);
      const gravada = {...valida, alterado_por: QUEM, alterado_em: agora().toISOString()};
      etapas.set(id, gravada);
      return gravada;
    },
    limparEtapa: async id => {
      exigir(id);
      etapas.delete(id);
    },
    checklist: async id =>
      existe(id) ? {itens: [...(checklists.get(id) ?? [])], sugestoes: sugestoes(id)} : null,
    // Item novo entra no fim; o que já está na lista só troca a marca (e fica no lugar).
    marcarItem: async (id, item, feito) => {
      const novo = {item: textoValido(item, ITEM_CHECKLIST_MAX), feito, por: QUEM, em: agora().toISOString()};
      exigir(id);
      const lista = checklists.get(id) ?? [];
      const jaTem = lista.some(i => i.item === novo.item);
      if (!jaTem && lista.length >= ITENS_CHECKLIST_MAX) throw erroApi(409);
      checklists.set(
        id,
        jaTem ? lista.map(i => (i.item === novo.item ? novo : i)) : [...lista, novo],
      );
      return novo;
    },
    tirarItem: async (id, item) => {
      exigir(id);
      checklists.set(id, (checklists.get(id) ?? []).filter(i => i.item !== item.trim()));
    },
    // Como radar.editais.acoes.adiar: de amanhã a 60 dias (422), só edital sem triagem (409).
    adiar: async (id, ate) => {
      const dia = hoje();
      if (!/^\d{4}-\d{2}-\d{2}$/.test(ate) || ate <= dia || ate > somarDias(dia, DIAS_ADIAR_MAX)) {
        throw erro422();
      }
      exigir(id);
      if (triagens.has(id)) throw erroApi(409);
      const adiamento = {ate, por: QUEM, em: agora().toISOString()};
      adiamentos.set(id, adiamento);
      return adiamento;
    },
    desfazerAdiar: async id => {
      exigir(id);
      adiamentos.delete(id);
    },
    anotacoes: async id => (existe(id) ? [...(anotacoes.get(id) ?? [])] : null),
    anotar: async (id, texto) => {
      const limpo = textoValido(texto, ANOTACAO_MAX);
      exigir(id);
      const lista = anotacoes.get(id) ?? [];
      if (lista.length >= ANOTACOES_MAX) throw erroApi(409, DETALHE_ANOTACOES_CHEIAS);
      const nova = {id: proximaAnotacao, texto: limpo, por: QUEM, em: agora().toISOString(), minha: true};
      proximaAnotacao += 1;
      anotacoes.set(id, [...lista, nova]);
      return nova;
    },
    // No exemplo toda anotação é de quem usa: não há o 403 de "anotação de outro".
    apagarAnotacao: async (id, idAnotacao) => {
      exigir(id);
      anotacoes.set(id, (anotacoes.get(id) ?? []).filter(a => a.id !== idAnotacao));
    },
    // A mesma pessoa no mesmo ponto (campo, trecho e tipo) só troca o texto, no mesmo lugar.
    contestar: async (id, contestacao) => {
      const nova = {...contestacaoValida(contestacao), por: QUEM, em: agora().toISOString()};
      exigir(id);
      const lista = contestacoes.get(id) ?? [];
      const mesmoPonto = (c: Contestacao) =>
        c.campo === nova.campo && c.trecho === nova.trecho && c.tipo === nova.tipo;
      const repetida = lista.some(mesmoPonto);
      if (!repetida && lista.length >= CONTESTACOES_MAX) throw erroApi(409);
      contestacoes.set(
        id,
        repetida ? lista.map(c => (mesmoPonto(c) ? nova : c)) : [...lista, nova],
      );
      return nova;
    },
    agendaDoEdital: async id => {
      const achado = dados.editais.find(e => e.id_publico === id);
      if (achado === undefined) throw erroApi(404);
      return agendaExemplo(achado, agora());
    },
    visoes: async () => [...visoes],
    // Nome que já existe (sem distinguir maiúsculas) troca a consulta e a grafia, no lugar.
    salvarVisao: async (nome, consulta) => {
      const nova = {nome: nomeDeVisao(nome), consulta: consultaDeVisao(consulta)};
      const mesma = (v: Visao) => chaveDeVisao(v.nome) === chaveDeVisao(nova.nome);
      const jaTem = visoes.some(mesma);
      if (!jaTem && visoes.length >= VISOES_MAX) throw erroApi(409, DETALHE_VISOES_CHEIAS);
      visoes = jaTem ? visoes.map(v => (mesma(v) ? nova : v)) : [...visoes, nova];
      return nova;
    },
    perfil: async () => perfilDaEmpresa,
    salvarPerfil: async (dados, alteradoEm) => {
      // Quem carregou um perfil que já não é o gravado não passa por cima (409).
      if (alteradoEm !== null && alteradoEm !== perfilDaEmpresa.alterado_em) {
        throw erroApi(409, DETALHE_PERFIL_ALTERADO);
      }
      const em = agora().toISOString();
      // Como na API: os vereditos só mudam na próxima análise.
      perfilDaEmpresa = {
        dados: perfilGravadoExemplo(dados),
        alterado_por: QUEM,
        alterado_em: em,
        recalculo_pendente: true,
        pode_editar: true,
      };
      alteracoesDoPerfil = [{por: QUEM, em}, ...alteracoesDoPerfil];
      return perfilDaEmpresa;
    },
    pendenciasDoPerfil: async () =>
      pendenciasExemplo(
        dados.editais
          .filter(e => estaAberto(e, agora()) && temAnalise(e.id_publico))
          .map(e => analiseExemplo(e.id_publico).itens),
      ),
    historicoDoPerfil: async () => [...alteracoesDoPerfil],
    apagarVisao: async nome => {
      visoes = visoes.filter(v => chaveDeVisao(v.nome) !== chaveDeVisao(nome));
    },
    // Como GET /api/vai-sair: data desejada de 90 dias atrás até `meses` à frente, por data;
    // UF desconhecida entra com qualquer UF; "previstos" tira só o publicado.
    vaiSair: async ({meses, ufs, linha, previstos}) => {
      const hoje = agora();
      const inicio = new Date(hoje.getTime() - DIAS_ATRASO_PCA * DIA_MS).toISOString().slice(0, 10);
      const fim = new Date(hoje.getFullYear(), hoje.getMonth() + meses, hoje.getDate())
        .toISOString()
        .slice(0, 10);
      const pedidas = new Set<string>(ufs ?? []);
      const itens = (exemploVaiSair.itens as ItemVaiSair[])
        .filter(i => i.data_desejada >= inicio && i.data_desejada <= fim)
        .filter(i => pedidas.size === 0 || i.uf === null || pedidas.has(i.uf))
        .filter(i => linha === undefined || i.linhas.includes(linha))
        .filter(i => previstos !== true || i.casamento !== 'publicado')
        .sort((a, b) => a.data_desejada.localeCompare(b.data_desejada));
      return {lido_em: exemploVaiSair.lido_em, meses, total: itens.length, truncado: false, itens};
    },
  };
}

export const fonteExemplo = criarFonteExemplo();
