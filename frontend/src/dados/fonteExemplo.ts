import exemplo from './exemplo.json';
import {ErroFonte} from './fonteApi';
import type {Fonte, Filtros} from './fonte';
import {DIAS_DECIDIR, DIAS_RETA_FINAL, diasAteEncerrar, ehNovo, instante} from './formatos';
import type {EditalDetalhe, Lista, Painel, SecaoDoPainel, Triagem} from './tipos';

type Dados = {atualizado_em: string | null; editais: EditalDetalhe[]};

// O exemplo.json é anterior aos campos de veredito, triagem e primeira visita: quando faltam,
// sem análise, sem triagem e "visto" na data de publicação.
type Opcionais = 'veredito' | 'triagem' | 'motivo_verificar' | 'primeiro_visto_em';
type Bruto = Omit<EditalDetalhe, Opcionais> & Partial<Pick<EditalDetalhe, Opcionais>>;
const completar = (e: Bruto): EditalDetalhe => ({
  ...e,
  veredito: e.veredito ?? null,
  triagem: e.triagem ?? null,
  motivo_verificar: e.motivo_verificar ?? null,
  primeiro_visto_em: e.primeiro_visto_em ?? e.data_publicacao,
});
const dadosExemplo: Dados = {
  ...(exemplo as {atualizado_em: string | null; editais: Bruto[]}),
  editais: (exemplo as {editais: Bruto[]}).editais.map(completar),
};

// Mesmo tamanho de seção do painel do back (radar.editais.painel.LIMITE_SECAO).
const LIMITE_SECAO = 30;
// E o de "Não vamos" recentes (radar.editais.painel.LIMITE_NAO_VAMOS).
const LIMITE_NAO_VAMOS = 5;
// E o tamanho máximo do motivo (radar.editais.triagem.MOTIVO_MAX).
const MOTIVO_MAX = 200;

// Mesma semântica de GET /api/editais: linha pelos itens de `linhas`, UFs por
// pertencimento (sem diferenciar caixa), sem `todos` só os abertos (situação
// "aberta" e prazo futuro; sem prazo não é aberto), ordenado por encerramento
// crescente com nulos por último. O recorte (encerra em N dias, novos, vereditos) segue as
// regras do back: dias de calendário de Brasília, 3 dias de novo, sem_analise = veredito nulo,
// `triagens` (com "sem" = sem triagem) ou, sem elas, "Não vamos" escondido salvo `naoVamos`.
const estaAberto = (e: EditalDetalhe, agora: Date) =>
  e.situacao_normalizada === 'aberta' &&
  e.data_encerramento_proposta !== null &&
  instante(e.data_encerramento_proposta) > agora.getTime();

function selecionar(
  editais: EditalDetalhe[],
  {linha, ufs, todos = false, encerraEmDias, novos = false, vereditos, triagens, naoVamos}: Filtros,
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
        ? triagens.includes(e.triagem?.estado ?? 'sem')
        : naoVamos === true || e.triagem?.estado !== 'nao_vamos',
    )
    .sort((a, b) => chave(a) - chave(b));
}

const secao = (chave: SecaoDoPainel['chave'], editais: EditalDetalhe[], limite: number) => ({
  chave,
  total: editais.length,
  editais: editais.slice(0, limite),
});

// Mesmas regras de radar.editais.painel.separar_painel (sem veredito: o exemplo não tem análise).
function separarPainel(base: EditalDetalhe[], hoje: Date) {
  const dias = (e: EditalDetalhe) =>
    e.data_encerramento_proposta === null
      ? Infinity
      : diasAteEncerrar(e.data_encerramento_proposta, hoje);
  const triados = base.filter(e => e.triagem !== null);
  const naoVamos = triados.filter(e => e.triagem?.estado === 'nao_vamos');
  const seguindo = triados.filter(e => !naoVamos.includes(e));
  const reta = seguindo.filter(e => dias(e) <= DIAS_RETA_FINAL);
  const livres = base.filter(e => e.triagem === null);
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

export function criarFonteExemplo(
  agora: () => Date = () => new Date(),
  dados: Dados = dadosExemplo,
): Fonte {
  const triagens = new Map<string, Triagem>();
  const editais = () =>
    dados.editais.map(e => ({...e, triagem: triagens.get(e.id_publico) ?? null}));
  const existe = (id: string) => dados.editais.some(e => e.id_publico === id);
  const exigir = (id: string) => {
    if (!existe(id)) throw new ErroFonte('A API respondeu 404', 404);
  };
  return {
    listar: async (f): Promise<Lista> => ({
      atualizado_em: dados.atualizado_em,
      editais: selecionar(editais(), f, agora()),
      perfil_exemplo: true,
    }),
    painel: async (): Promise<Painel> => {
      const hoje = agora();
      const base = selecionar(editais(), {naoVamos: true}, hoje);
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
    obter: async id => editais().find(e => e.id_publico === id) ?? null,
    // O exemplo não traz análise por IA: o detalhe mostra "ainda não analisado".
    analise: async () => null,
    // Nem histórico do órgão: o detalhe mostra "sem histórico".
    historico: async () => null,
    // Nem preços de referência: o detalhe mostra "sem preços".
    precos: async () => null,
    status: async () => ({atualizado_em: dados.atualizado_em}),
    // Triagem só em memória: some ao recarregar a página.
    triar: async (id, estado, motivo) => {
      exigir(id);
      // Como radar.editais.triagem._motivo_valido: aparado, vazio vira nulo, até 200 caracteres
      // e só com "Não vamos" (a API responde 422).
      const limpo = (motivo ?? '').trim() || null;
      if (limpo !== null && (limpo.length > MOTIVO_MAX || estado !== 'nao_vamos')) {
        throw new ErroFonte('A API respondeu 422', 422);
      }
      const triagem: Triagem = {
        estado,
        motivo: limpo,
        alterado_por: 'local',
        alterado_em: agora().toISOString(),
      };
      triagens.set(id, triagem);
      return triagem;
    },
    limparTriagem: async id => {
      exigir(id);
      triagens.delete(id);
    },
  };
}

export const fonteExemplo = criarFonteExemplo();
