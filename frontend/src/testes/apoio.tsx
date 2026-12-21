// Apoio dos testes de tela: fonte simulada, edital de exemplo e render com
// roteador em memória. Não é arquivo *.test.* para poder ser importado.
import type {ReactElement, ReactNode} from 'react';
import {act, cleanup, fireEvent, render, renderHook, screen, within} from '@testing-library/react';
import {afterEach, beforeEach, vi} from 'vitest';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router';
import {LayerProvider} from '@astryxdesign/core/Layer';
import {LinkProvider} from '@astryxdesign/core/Link';
import {Theme} from '@astryxdesign/core/theme';
import {neutralTheme} from '@astryxdesign/theme-neutral/built';
import {LinkDoRoteador} from '../App';
import type {Fonte} from '../dados/fonte';
import {FonteContext} from '../dados/FonteContext';
import {ATRIBUICAO_DIARIOS} from '../dados/formatos';
import type {
  Analise,
  CartaoAcompanhamento,
  Criterio,
  DadosPerfil,
  EditalDetalhe,
  MunicipioMercado,
} from '../dados/tipos';

/** Relógio parado em `agora` em cada teste (só o Date; os timers seguem reais), com limpeza da tela. */
export function fixarRelogio(agora: Date) {
  beforeEach(() => {
    vi.useFakeTimers({toFake: ['Date']});
    vi.setSystemTime(agora);
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });
}

const TODOS_OS_CRITERIOS: Criterio[] = ['prazo', 'aderencia', 'valor', 'local'];
// Quando a fonte falsa diz que gravou.
const QUANDO = '2026-11-26T12:00:00-03:00';

export function fonteFalsa(parcial: Partial<Fonte> = {}): Fonte {
  return {
    listar: async () => ({
      atualizado_em: new Date().toISOString(),
      editais: [],
      perfil_exemplo: false,
    }),
    obter: async () => null,
    analise: async () => null,
    historico: async () => null,
    precos: async () => null,
    contestaveis: async () => null,
    planilha: async () => null,
    status: async () => ({atualizado_em: null}),
    triar: async (_id, estado, motivo) => ({
      estado,
      motivo: motivo ?? null,
      alterado_por: 'ana',
      alterado_em: QUANDO,
    }),
    limparTriagem: async () => undefined,
    painel: async () => ({
      atualizado_em: null,
      perfil_exemplo: false,
      coleta: [],
      contadores: {abertos: 0, decidir: 0, novos: 0, reta_final: 0},
      secoes: [
        {chave: 'reta_final', total: 0, editais: []},
        {chave: 'decidir', total: 0, editais: []},
        {chave: 'acompanhando', total: 0, editais: []},
        {chave: 'mais_adiante', total: 0, editais: []},
        {chave: 'nao_vamos', total: 0, editais: []},
      ],
    }),
    preferencias: async () => ({
      prioridade: TODOS_OS_CRITERIOS,
      disponiveis: TODOS_OS_CRITERIOS,
    }),
    salvarPrioridade: async prioridade => ({prioridade, disponiveis: TODOS_OS_CRITERIOS}),
    vaiSair: async ({meses}) => ({lido_em: null, meses, total: 0, truncado: false, itens: []}),
    talvezInteresse: async () => ({
      dias: 30,
      calculado_em: null,
      metodo: null,
      rotulos: 0,
      itens: [],
    }),
    contratosAVencer: async ({meses}) => ({
      hoje: '2026-11-26',
      meses,
      total: 0,
      limite: 1000,
      contratos: [],
    }),
    mercado: async () => ({total: 0, municipios: []}),
    mercadoDoEdital: async () => null,
    avisosDiario: async dias => ({...ATRIBUICAO_DIARIOS, dias, cortada: false, avisos: []}),
    saudeColetas: async () => ({fontes: []}),
    saudeIa: async () => null,
    acompanhamento: async () => ({etapas: [], semana: []}),
    marcarEtapa: async (_id, {etapa, resultado = null, motivo = null, observacao = null}) => ({
      etapa,
      resultado,
      motivo,
      observacao,
      alterado_por: 'ana',
      alterado_em: QUANDO,
    }),
    limparEtapa: async () => undefined,
    checklist: async () => ({itens: [], sugestoes: []}),
    marcarItem: async (_id, item, feito) => ({item, feito, por: 'ana', em: QUANDO}),
    tirarItem: async () => undefined,
    adiar: async (_id, ate) => ({ate, por: 'ana', em: QUANDO}),
    desfazerAdiar: async () => undefined,
    anotacoes: async () => [],
    anotar: async (_id, texto) => ({id: 1, texto, por: 'ana', em: QUANDO, minha: true}),
    apagarAnotacao: async () => undefined,
    contestar: async (_id, {campo, trecho = '', tipo, texto = null}) => ({
      campo,
      trecho,
      tipo,
      texto,
      por: 'ana',
      em: QUANDO,
    }),
    agendaDoEdital: async () => new Blob([], {type: 'text/calendar'}),
    visoes: async () => [],
    salvarVisao: async (nome, consulta) => ({nome, consulta}),
    apagarVisao: async () => undefined,
    perfil: async () => ({
      dados: null,
      alterado_por: null,
      alterado_em: null,
      recalculo_pendente: false,
      pode_editar: true,
    }),
    salvarPerfil: async dados => ({
      dados: dados as DadosPerfil,
      alterado_por: 'ana',
      alterado_em: QUANDO,
      recalculo_pendente: true,
      pode_editar: true,
    }),
    pendenciasDoPerfil: async () => [],
    historicoDoPerfil: async () => [],
    ...parcial,
  };
}

export function edital(parcial: Partial<EditalDetalhe> = {}): EditalDetalhe {
  return {
    fonte: 'pncp',
    id_publico: 'pncp~13127340000120-1-000036/2025',
    objeto: 'Execução de rede de esgoto no bairro Centro',
    orgao_nome: 'SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO',
    orgao_cnpj: '13127340000120',
    uf: 'SP',
    municipio: 'Holambra',
    modalidade_id: 4,
    modalidade_nome: 'Concorrência - Eletrônica',
    valor_estimado: '845000',
    data_publicacao: '2026-11-20T10:16:40',
    data_abertura_proposta: '2026-11-21T08:00:00',
    data_encerramento_proposta: '2026-12-10T08:00:00',
    situacao_nome: 'Divulgada no PNCP',
    situacao_normalizada: 'aberta',
    link_origem: 'https://compras.exemplo.gov.br/edital/36',
    linhas: ['redes'],
    veredito: null,
    triagem: null,
    motivo_verificar: null,
    primeiro_visto_em: '2026-11-01T10:00:00-03:00',
    prazo_a_confirmar: false,
    valor_do_edital: false,
    municipio_do_edital: false,
    orcamento_sigiloso: false,
    mudancas: [],
    proponentes: [],
    ...parcial,
  };
}

/** Cartão do Acompanhamento com esse objeto (o id sai do objeto), sem etapa nem checklist. */
export const cartaoAcompanhamento = (
  objeto: string,
  parcial: Partial<CartaoAcompanhamento> = {},
): CartaoAcompanhamento => ({
  ...edital({objeto, id_publico: `pncp~${objeto}`}),
  acompanhamento: null,
  checklist_feitos: 0,
  checklist_total: 0,
  alterado: false,
  ...parcial,
});

/**
 * Abre o menu "Ações" do cartão (ou da linha) desse edital e devolve as consultas dentro dele.
 * O menu de cada cartão fica no DOM mesmo fechado (é um popover, que o jsdom não abre): os
 * itens saem do menu que o botão controla (`aria-controls`) e com `hidden: true`.
 */
export async function abrirMenuDoCartao(objeto: string) {
  const gatilho = screen.getByRole('button', {name: `Ações: ${objeto}`});
  await act(async () => fireEvent.click(gatilho));
  return within(document.getElementById(gatilho.getAttribute('aria-controls') ?? '') as HTMLElement);
}

/** Abre o menu do cartão (ou da linha) e escolhe a ação. */
export async function escolherNoMenuDoCartao(objeto: string, acao: string) {
  const menu = await abrirMenuDoCartao(objeto);
  await act(async () => fireEvent.click(menu.getByRole('menuitem', {name: acao, hidden: true})));
}

/** Indicadores FICTÍCIOS de um município (o repositório é público). */
export function municipioMercado(parcial: Partial<MunicipioMercado> = {}): MunicipioMercado {
  return {
    codigo_ibge: 3599901,
    ano: 2023,
    uf: 'SP',
    municipio: 'Holambra',
    fonte: 'SINISA 2023',
    prestador: 'Serviço Autônomo de Água do Exemplo',
    sigla_prestador: 'SAAE-EX',
    natureza_juridica: 'Autarquia',
    populacao_total: 250000,
    populacao_atendida: 240000,
    perdas_distribuicao: '48.5',
    perdas_por_ligacao: '520.3',
    hidrometracao: '72.1',
    perdas_faturamento: '41.0',
    instrumento_delegacao: 'Contrato de Programa',
    termino_delegacao: '2028-06-01',
    termino_generico: false,
    delegacao_vencida: false,
    anos_ate_termino: '1.5',
    potencial: 82,
    perdas_estimadas: false,
    editais_abertos: 1,
    editais_total: 3,
    ...parcial,
  };
}

// Mostra a URL atual, para conferir o que foi parar na consulta.
function Endereco() {
  const {pathname, search} = useLocation();
  return <output aria-label="endereço">{pathname + search}</output>;
}

/** `outras`: rotas a mais (caminho → tela), para seguir um redirecionamento. */
type Opcoes = {
  fonte: Fonte;
  endereco?: string;
  padrao?: string;
  outras?: Record<string, ReactElement>;
};

export function renderizar(
  tela: ReactElement,
  {fonte, endereco = '/', padrao = '/', outras = {}}: Opcoes,
) {
  return render(
    <Theme theme={neutralTheme}>
      <LayerProvider>
        <FonteContext value={fonte}>
          <MemoryRouter initialEntries={[endereco]}>
            <LinkProvider component={LinkDoRoteador}>
              <Routes>
                <Route path={padrao} element={tela} />
                {Object.entries(outras).map(([caminho, elemento]) => (
                  <Route key={caminho} path={caminho} element={elemento} />
                ))}
              </Routes>
              <Endereco />
            </LinkProvider>
          </MemoryRouter>
        </FonteContext>
      </LayerProvider>
    </Theme>,
  );
}

/** Renderiza um componente solto (sem rota nem dados): fonte falsa padrão, endereço "/". */
export const montarSolto = (tela: ReactElement) => renderizar(tela, {fonte: fonteFalsa()});

/** `a` vem antes de `b` na ordem do documento (a ordem em que a tela é lida). */
export const vemAntes = (a: Element, b: Element): boolean =>
  (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;

/** Resposta JSON (da API ou do Cognito) para um `fetch` simulado. */
export const respostaJson = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), {status, headers: {'Content-Type': 'application/json'}});

/** Simula o `fetch` devolvendo as respostas na ordem; devolve o mock. */
export function simularFetch(...respostas: Response[]) {
  const mock = vi.fn();
  for (const r of respostas) mock.mockResolvedValueOnce(r);
  vi.stubGlobal('fetch', mock);
  return mock;
}

/** Corpo JSON enviado ao Cognito na chamada `n` do mock. */
export const corpoEnviado = (mock: ReturnType<typeof vi.fn>, n: number) =>
  JSON.parse((mock.mock.calls[n][1] as RequestInit).body as string) as Record<string, unknown>;

export const desafioCognito = {ChallengeName: 'EMAIL_OTP', Session: 'sessao-1'};
export const tokensCognito = {
  AuthenticationResult: {IdToken: 'id-token-1', RefreshToken: 'refresh-1', ExpiresIn: 3600},
};

/** Roda um hook dentro do contexto de uma fonte falsa (com o que `parcial` trocar). */
export function renderizarHook<T>(hook: () => T, parcial: Partial<Fonte>) {
  const fonte = fonteFalsa(parcial);
  const wrapper = ({children}: {children: ReactNode}) => (
    <FonteContext value={fonte}>{children}</FonteContext>
  );
  return renderHook(hook, {wrapper});
}

/** Promessa que o teste resolve ou rejeita quando quiser. */
export function pendente<T>() {
  let resolver!: (v: T) => void;
  let rejeitar!: (e: unknown) => void;
  const promessa = new Promise<T>((ok, no) => {
    resolver = ok;
    rejeitar = no;
  });
  return {promessa, resolver, rejeitar};
}

/**
 * O jsdom não tem `showModal`/`close` do `<dialog>` nem `CSS.escape`, e o `Dialog` do Astryx usa
 * os três. Chame no topo do arquivo de teste que abre um diálogo.
 */
export function simularDialogo() {
  beforeEach(() => {
    vi.stubGlobal('CSS', {escape: (texto: string) => texto.replace(/[^\w-]/g, c => `\\${c}`)});
    const dialogo = HTMLDialogElement.prototype;
    dialogo.showModal = function mostrar(this: HTMLDialogElement) {
      this.setAttribute('open', '');
    };
    dialogo.close = function fechar(this: HTMLDialogElement) {
      this.removeAttribute('open');
      this.dispatchEvent(new Event('close'));
    };
  });
  afterEach(() => vi.unstubAllGlobals());
}

/** Simula o download pelo link temporário: devolve o Blob baixado, o link clicado e o clique. */
export function prepararDownload() {
  const criar = vi.fn<(blob: Blob) => string>(() => 'blob:editais');
  const soltar = vi.fn();
  const clique = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  Object.assign(URL, {createObjectURL: criar, revokeObjectURL: soltar});
  return {
    soltar,
    clique,
    blob: () => criar.mock.calls[0]![0],
    nome: () => (clique.mock.contexts[0] as HTMLAnchorElement).download,
  };
}

/** Análise "a verificar" lida de um documento, sem itens: cada teste põe os seus em `parcial`. */
export const analiseSemItens = (idPublico: string, parcial: Partial<Analise> = {}): Analise => ({
  id_publico: idPublico,
  modelo: 'amazon.nova-lite-v1:0',
  versao_prompt: 'v1',
  criada_em: '2026-11-27T12:05:00+00:00',
  veredito: 'verificar',
  incompleta: false,
  aviso: 'Segundo o que foi extraído do edital por IA.',
  documentos_lidos: 1,
  documentos_disponiveis: 1,
  itens: [],
  riscos: [],
  prazos_processo: [],
  documentos: [],
  contestacoes: [],
  ...parcial,
});
