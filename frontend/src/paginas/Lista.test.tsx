// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {POR_PAGINA} from '../componentes/TabelaEditais';
import type {Fonte} from '../dados/fonte';
import {ErroFonte} from '../dados/fonteApi';
import type {EditalResumo, Visao} from '../dados/tipos';
import {
  edital,
  fixarRelogio,
  fonteFalsa,
  pendente,
  prepararDownload,
  renderizar,
  simularDialogo,
} from '../testes/apoio';
import {Lista} from './Lista';

// 26/11/2026 12:00 em Brasília.
const AGORA = new Date('2026-11-26T12:00:00-03:00');

fixarRelogio(AGORA);
simularDialogo();

const recente = '2026-11-26T09:00:00-03:00';
const ORDEM = ['prazo', 'aderencia', 'valor', 'local'];
const OBJETO = 'Execução de rede de esgoto no bairro Centro';
const NAO_VAMOS = 'Não vamos';
const MOSTRAR_TODOS = 'Mostrar todos';
const TRIAGEM_COM_ETAPA =
  'Este edital tem etapa registrada: desfaça a etapa no edital antes de mudar a triagem.';

type Resposta = Awaited<ReturnType<Fonte['listar']>>;
const resposta = (editais: EditalResumo[], parcial: Partial<Resposta> = {}): Resposta => ({
  atualizado_em: recente,
  perfil_exemplo: false,
  editais,
  ...parcial,
});

/** Abre a lista em `/editais` + consulta; devolve o `listar` simulado, para conferir os filtros. */
function abrir(consulta = '', dados: Resposta = resposta([edital()]), parcial: Partial<Fonte> = {}) {
  const listar = vi.fn<Fonte['listar']>(async () => dados);
  renderizar(<Lista />, {
    fonte: fonteFalsa({listar, ...parcial}),
    endereco: `/editais${consulta}`,
    padrao: '/editais',
  });
  return listar;
}

const endereco = () => screen.getByRole('status', {name: 'endereço'}).textContent;
const tabela = () => screen.findByRole('table', {name: 'Editais'});
const linhas = () => screen.getAllByRole('row').slice(1);
const linhaDe = (objeto: string) => screen.getByRole('link', {name: objeto}).closest('tr')!;
const objetos = () => linhas().map(l => within(l).getByRole('link').textContent);
const cabecalho = (nome: string) => screen.getByRole('columnheader', {name: nome});
const ordenarPor = (nome: string) => fireEvent.click(within(cabecalho(nome)).getByRole('button'));
// As abas são a primeira navegação da tela; a paginação da tabela, quando há, é a última.
const navegacao = (qual: 0 | -1) => within(screen.getAllByRole('navigation').at(qual)!);
const abas = () => navegacao(0).getAllByRole('button');
const aba = (nome: string) => navegacao(0).getByRole('button', {name: nome});
// Enquanto a lista recarrega, a aba "Aptos" sai da tela: espera a aba existir antes de clicar.
const irParaAba = async (nome: string) =>
  fireEvent.click(await navegacao(0).findByRole('button', {name: nome}));
const abaMarcada = () =>
  abas()
    .filter(a => a.getAttribute('aria-current') === 'true')
    .map(a => a.textContent);
const botao = (nome: string) => screen.getByRole('button', {name: nome});
const semBotao = (nome: string) => expect(screen.queryByRole('button', {name: nome})).toBeNull();
const marcar = (objeto: string) => fireEvent.click(within(linhaDe(objeto)).getByRole('checkbox'));
const escolherOrdem = (criterio: string) => {
  fireEvent.click(screen.getByRole('combobox', {name: 'Ordem'}));
  fireEvent.click(screen.getByRole('option', {name: `Ordem: ${criterio}`}));
};
const ultimaChamada = (listar: ReturnType<typeof abrir>, filtros: object) =>
  vi.waitFor(() => expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, ufs: [], ...filtros}));

const tres = [
  edital({
    id_publico: 'pncp~a',
    objeto: 'Rede de esgoto no Centro',
    orgao_nome: 'SAAE Beta',
    valor_estimado: '845000',
    data_encerramento_proposta: '2026-11-27T08:00:00',
    veredito: 'verificar',
    motivo_verificar: 'visita_tecnica',
    linhas: ['redes', 'perdas'],
  }),
  edital({
    fonte: 'compesa',
    id_publico: 'compesa~b',
    objeto: 'Controle de perdas; "lote 2"',
    orgao_nome: 'Compesa Alfa',
    municipio: null,
    uf: 'PE',
    valor_estimado: null,
    modalidade_nome: 'Pregão - Eletrônico',
    data_encerramento_proposta: '2026-12-10T08:00:00',
    veredito: 'apto',
    linhas: [],
  }),
  edital({
    id_publico: 'pncp~c',
    objeto: 'Hidrometria',
    orgao_nome: 'DAE Gama',
    valor_estimado: '1500000',
    data_encerramento_proposta: '2026-12-01T08:00:00',
    veredito: null,
  }),
];
const [REDE, PERDAS, HIDRO] = tres.map(e => e.objeto);
const abrirTres = (consulta = '', parcial: Partial<Fonte> = {}) => abrir(consulta, resposta(tres), parcial);

// Abre o seletor de linha de serviço e escolhe a opção.
const escolherLinha = async (rotulo: string) => {
  await act(async () => fireEvent.click(screen.getByRole('combobox', {name: 'Linha de serviço'})));
  await act(async () => fireEvent.click(screen.getByRole('option', {name: rotulo})));
};

describe('Lista', () => {
  it('sem parâmetros marca a aba "Abertos" e mostra a tabela na ordem da fonte', async () => {
    abrir('', resposta([edital({objeto: 'Rede de esgoto'}), ...tres.slice(1)]));

    await tabela();
    expect(screen.getByRole('heading', {level: 1, name: 'Editais'})).toBeTruthy();
    expect(abas().map(a => a.textContent)).toEqual([
      expect.stringContaining('Abertos'),
      expect.stringContaining('Novos'),
      expect.stringContaining('Encerram em 7 dias'),
      expect.stringContaining('Aptos'),
      expect.stringContaining('Descartados'),
      expect.stringContaining('Adiados'),
    ]);
    expect(aba('Abertos').getAttribute('aria-current')).toBe('true');
    expect(abaMarcada()).toHaveLength(1);
    // A tela antiga tinha cartões e um botão para trocar de visão.
    semBotao('Ver em tabela');
    expect(screen.queryAllByRole('link', {name: /^Abrir edital/})).toHaveLength(0);
    for (const nome of ['Prazo', 'Objeto e órgão', 'Linha', 'Valor estimado', 'Aderência', 'Triagem'])
      expect(cabecalho(nome)).toBeTruthy();
    for (const nome of ['Prior.', 'Fonte', 'Modalidade', 'Objeto', 'Órgão/UF'])
      expect(screen.queryByRole('columnheader', {name: nome})).toBeNull();

    // A ordem é a da fonte (a prioridade), de cima para baixo.
    expect(objetos()).toEqual(['Rede de esgoto', PERDAS, HIDRO]);
    // O id tem barra: vai num segmento só, codificado.
    expect(screen.getByRole('link', {name: 'Rede de esgoto'}).getAttribute('href')).toBe(
      '/edital/pncp~13127340000120-1-000036%2F2025',
    );
    expect(screen.getByRole('link', {name: PERDAS}).getAttribute('href')).toBe('/edital/compesa~b');
    // Sem município e sem valor: travessão, sem quebrar.
    const semLocal = within(linhaDe(PERDAS));
    expect(semLocal.getByText('Compesa Alfa · —/PE · Compesa')).toBeTruthy();
    expect(semLocal.getByText('encerra em 14 dias · 10/12')).toBeTruthy();
    expect(semLocal.getAllByText('—').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/reordena só os 3 editais carregados/)).toBeTruthy();
    expect(screen.queryByText(/desatualizad/)).toBeNull();
  });

  it('cada linha mostra prazo, objeto com órgão, local e fonte, linhas, valor, aderência e triagem', async () => {
    abrirTres();
    await tabela();
    const celulas = within(linhaDe(REDE));
    expect(celulas.getByText('encerra amanhã · 27/11')).toBeTruthy();
    expect(celulas.getByText('SAAE Beta · Holambra/SP · PNCP')).toBeTruthy();
    // Tokens das linhas dentro da linha da tabela (os filtros também dizem Redes/Perdas).
    expect(celulas.getByText('Redes')).toBeTruthy();
    expect(celulas.getByText('Perdas')).toBeTruthy();
    expect(celulas.getByText('R$ 845 mil')).toBeTruthy();
    expect(celulas.getByText('verificar: Visita técnica')).toBeTruthy();
    expect(celulas.getByText('sem triagem')).toBeTruthy();
    expect(celulas.getByRole('link').getAttribute('href')).toBe('/edital/pncp~a');
  });

  it('marca o prazo da linha: até 3 dias, até 7 dias e nada para os mais distantes', async () => {
    abrirTres();
    await tabela();
    const status = (objeto: string) =>
      within(linhaDe(objeto))
        .queryAllByRole('img')
        .map(i => i.getAttribute('aria-label'));
    expect(status(REDE)).toEqual(['Encerra em até 3 dias']);
    expect(status(HIDRO)).toEqual(['Encerra em até 7 dias']);
    expect(status(PERDAS)).toEqual([]);
  });

  it('lê os filtros da URL, repassa à fonte e leva a consulta ao detalhe', async () => {
    const listar = abrir('?linha=redes&uf=SP&uf=PR');

    await tabela();
    await ultimaChamada(listar, {linha: 'redes', ufs: ['SP', 'PR']});
    expect(screen.getByRole('link', {name: OBJETO}).getAttribute('href')).toBe(
      '/edital/pncp~13127340000120-1-000036%2F2025?linha=redes&uf=SP&uf=PR',
    );
    expect(abaMarcada()).toEqual([expect.stringContaining('Abertos')]);
  });

  it('ignora linha e UF da URL que não estão no contrato da API', async () => {
    // A API responderia 422; a lista mostra o que é válido em vez de dar erro.
    const listar = abrir('?linha=inexistente&uf=BA&uf=SP');

    await tabela();
    await ultimaChamada(listar, {ufs: ['SP']});
  });

  it('trocar a linha atualiza a URL e recarrega', async () => {
    const listar = abrir('?uf=SP');
    await tabela();

    await escolherLinha('Perdas');

    await ultimaChamada(listar, {linha: 'perdas', ufs: ['SP']});
    expect(endereco()).toBe('/editais?uf=SP&linha=perdas');

    await escolherLinha('Todas as linhas');
    await ultimaChamada(listar, {ufs: ['SP']});
    expect(endereco()).toBe('/editais?uf=SP');
  });

  it('trocar a ordem recarrega sem esqueleto; trocar filtro mostra o esqueleto', async () => {
    const esperas: Array<ReturnType<typeof pendente<void>>> = [];
    const listar = vi.fn<Fonte['listar']>(async () => {
      if (listar.mock.calls.length > 1) {
        const espera = pendente<void>();
        esperas.push(espera);
        await espera.promessa;
      }
      return resposta([edital()]);
    });
    renderizar(<Lista />, {fonte: fonteFalsa({listar}), endereco: '/editais', padrao: '/editais'});
    const antes = await tabela();
    expect(antes.getAttribute('aria-busy')).toBe('false');

    escolherOrdem('Local');
    await vi.waitFor(() => expect(listar).toHaveBeenCalledTimes(2));
    expect(antes.isConnected).toBe(true);
    expect(antes.getAttribute('aria-busy')).toBe('true');
    expect(screen.queryByLabelText('Carregando editais')).toBeNull();
    await act(async () => esperas.shift()!.resolver());

    await escolherLinha('Redes');
    expect(await screen.findByLabelText('Carregando editais')).toBeTruthy();
    expect(screen.queryByRole('table')).toBeNull();
    await act(async () => esperas.shift()!.resolver());
  });

  it('mostra "data a confirmar" no adiado sem data', async () => {
    const adiado = edital({
      fonte: 'dae_jundiai',
      id_publico: 'dae_jundiai~MDF-2026/00017',
      data_encerramento_proposta: null,
      prazo_a_confirmar: true,
    });
    abrir('', resposta([adiado]));
    expect(await screen.findByText('data a confirmar')).toBeTruthy();
  });

  it('lista vazia mostra o estado vazio, sem tabela', async () => {
    abrir('', resposta([]));
    expect(await screen.findByText('Nenhum edital com esses filtros')).toBeTruthy();
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('mostra o esqueleto enquanto carrega', () => {
    renderizar(<Lista />, {fonte: fonteFalsa({listar: () => pendente<Resposta>().promessa})});
    expect(screen.getByLabelText('Carregando editais')).toBeTruthy();
  });

  it('erro mostra "Tentar de novo" e recarrega', async () => {
    const listar = vi
      .fn<Fonte['listar']>()
      .mockRejectedValueOnce(new Error('A API respondeu 500'))
      .mockResolvedValueOnce(resposta([edital()]));
    renderizar(<Lista />, {fonte: fonteFalsa({listar})});

    expect(await screen.findByText('Não foi possível carregar os editais')).toBeTruthy();
    fireEvent.click(botao('Tentar de novo'));

    expect(await screen.findByText(OBJETO)).toBeTruthy();
    expect(listar).toHaveBeenCalledTimes(2);
    expect(screen.queryByText('Não foi possível carregar os editais')).toBeNull();
  });

  it('lista desatualizada mostra o aviso', async () => {
    abrir('', resposta([edital()], {atualizado_em: null}));
    expect(await screen.findByText('Os dados podem estar desatualizados')).toBeTruthy();
    expect(screen.getByText('Nenhuma coleta foi concluída ainda.')).toBeTruthy();
  });

  it('aviso de desatualizado diz quando foi a última coleta', async () => {
    abrir('', resposta([edital()], {atualizado_em: '2026-11-24T08:30:00-03:00'}));
    expect(await screen.findByText('Última atualização em 24/11/2026 08:30.')).toBeTruthy();
  });

  it('selo de aderência e aba "Aptos" só aparecem com perfil real', async () => {
    const editais = [
      edital({id_publico: 'pncp~a', objeto: 'Edital A', veredito: 'apto'}),
      edital({id_publico: 'pncp~i', objeto: 'Edital I', veredito: 'inapto'}),
      edital({id_publico: 'pncp~v', objeto: 'Edital V', veredito: 'verificar'}),
      edital({id_publico: 'pncp~s', objeto: 'Edital S'}),
    ];
    const selos = () =>
      editais.map(e => within(linhaDe(e.objeto)).queryByText(/^(apto|inapto|verificar|sem análise)/)?.textContent);

    abrir('', resposta(editais));
    await tabela();
    expect(selos()).toEqual(['apto', 'inapto', 'verificar', 'sem análise · conferir edital']);
    expect(aba('Aptos')).toBeTruthy();
    cleanup();

    abrir('', resposta(editais, {perfil_exemplo: true}));
    await tabela();
    expect(selos()).toEqual([undefined, undefined, undefined, undefined]);
    semBotao('Aptos');
    expect(abas()).toHaveLength(5);
  });

  it('manda a ordem junto com os filtros; trocar a ordem recarrega e não entra na URL', async () => {
    const listar = abrir('?uf=SP');
    await tabela();
    await ultimaChamada(listar, {ufs: ['SP']});

    escolherOrdem('Valor');
    await ultimaChamada(listar, {ordem: ['valor', 'prazo', 'aderencia', 'local'], ufs: ['SP']});
    expect(endereco()).toBe('/editais?uf=SP');
  });
});

describe('Lista: abas e recorte', () => {
  it('clicar em "Encerram em 7 dias" põe o recorte na URL e pede à fonte', async () => {
    const listar = abrir();
    await tabela();

    fireEvent.click(aba('Encerram em 7 dias'));

    await vi.waitFor(() => expect(endereco()).toBe('/editais?encerra_em_dias=7'));
    await ultimaChamada(listar, {encerraEmDias: 7});
    await vi.waitFor(() => expect(abaMarcada()).toEqual([expect.stringContaining('Encerram em 7 dias')]));
  });

  it.each([
    ['Novos', 'novos=true', {novos: true}],
    ['Encerram em 7 dias', 'encerra_em_dias=7', {encerraEmDias: 7}],
    ['Aptos', 'veredito=apto', {vereditos: ['apto']}],
    ['Descartados', 'triagem=nao_vamos', {triagens: ['nao_vamos']}],
  ])('a aba "%s" é o recorte %s, lido também da URL', async (nome, consulta, filtros) => {
    const listar = abrir(`?${consulta}`);
    await tabela();
    await ultimaChamada(listar, filtros);
    expect(abaMarcada()).toEqual([expect.stringContaining(nome)]);
    // A aba já diz o recorte: a linha de texto com "Mostrar todos" é só para os outros.
    semBotao(MOSTRAR_TODOS);
  });

  it('trocar de aba tira o recorte anterior e mantém linha, UF e ordenação', async () => {
    const fixos = 'linha=redes&uf=SP&ordenar=valor&sentido=desc';
    const listar = abrir(`?${fixos}&encerra_em_dias=20&novos=true&veredito=inapto&triagem=sem&nao_vamos=true`);
    await tabela();
    const base = {linha: 'redes', ufs: ['SP']};

    await irParaAba('Descartados');
    await vi.waitFor(() => expect(endereco()).toBe(`/editais?${fixos}&triagem=nao_vamos`));
    await ultimaChamada(listar, {...base, triagens: ['nao_vamos']});

    await irParaAba('Aptos');
    await vi.waitFor(() => expect(endereco()).toBe(`/editais?${fixos}&veredito=apto`));
    await ultimaChamada(listar, {...base, vereditos: ['apto']});

    await irParaAba('Novos');
    await vi.waitFor(() => expect(endereco()).toBe(`/editais?${fixos}&novos=true`));
    await ultimaChamada(listar, {...base, novos: true});

    await irParaAba('Abertos');
    await vi.waitFor(() => expect(endereco()).toBe(`/editais?${fixos}`));
    await ultimaChamada(listar, base);
  });

  it('?visao=tabela, da tela antiga, é ignorado sem erro', async () => {
    const listar = abrir('?visao=tabela');
    await tabela();
    await ultimaChamada(listar, {});
    expect(listar).toHaveBeenCalledTimes(1);
    expect(abaMarcada()).toEqual([expect.stringContaining('Abertos')]);
    semBotao(MOSTRAR_TODOS);
  });

  it('outro recorte na URL não marca aba: mostra o recorte e "Mostrar todos"', async () => {
    const listar = abrir('?encerra_em_dias=20&triagem=sem');
    await tabela();

    await ultimaChamada(listar, {encerraEmDias: 20, triagens: ['sem']});
    expect(abaMarcada()).toEqual([]);
    expect(screen.getByText('Só os que encerram em até 20 dias · triagem: sem triagem')).toBeTruthy();
    expect(botao(MOSTRAR_TODOS)).toBeTruthy();
    expect(screen.getByRole('link', {name: OBJETO}).getAttribute('href')).toContain(
      '?encerra_em_dias=20&triagem=sem',
    );
  });

  it.each([
    [
      '?encerra_em_dias=20&novos=true',
      {encerraEmDias: 20, novos: true},
      'Só os que encerram em até 20 dias · só os novos',
    ],
    [
      '?veredito=apto&veredito=verificar&veredito=sem_analise',
      {vereditos: ['apto', 'verificar', 'sem_analise']},
      'aderência: apto, verificar, sem análise',
    ],
    [
      '?triagem=sem&nao_vamos=true',
      {triagens: ['sem'], naoVamos: true},
      'triagem: sem triagem · com os que não vamos',
    ],
    [
      '?triagem=participar&triagem=avaliando',
      {triagens: ['participar', 'avaliando']},
      'triagem: vamos participar, avaliando',
    ],
  ])('lê o recorte %s da URL e diz o que está filtrando', async (consulta, filtros, texto) => {
    const listar = abrir(consulta);
    await tabela();
    await ultimaChamada(listar, filtros);
    expect(screen.getByText(texto)).toBeTruthy();
    expect(abaMarcada()).toEqual([]);
  });

  it('"Mostrar todos" limpa o recorte e mantém a linha', async () => {
    const listar = abrir('?linha=redes&encerra_em_dias=20&novos=true&veredito=apto&nao_vamos=true');
    await tabela();

    fireEvent.click(botao(MOSTRAR_TODOS));

    await vi.waitFor(() => expect(endereco()).toBe('/editais?linha=redes'));
    await ultimaChamada(listar, {linha: 'redes'});
    semBotao(MOSTRAR_TODOS);
    expect(abaMarcada()).toEqual([expect.stringContaining('Abertos')]);
  });

  it.each([
    '?encerra_em_dias=abc&veredito=talvez&novos=sim',
    '?encerra_em_dias=366',
    '?triagem=talvez&nao_vamos=sim',
  ])('ignora o recorte inválido %s', async consulta => {
    const listar = abrir(consulta);
    await tabela();
    await ultimaChamada(listar, {});
    semBotao(MOSTRAR_TODOS);
  });
});

describe('Lista: ordenação e CSV', () => {
  it('ordenar pelo cabeçalho reordena só o carregado, com aria-sort e nulo no fim', async () => {
    const listar = abrirTres();
    await tabela();
    const valor = () => cabecalho('Valor estimado');
    ordenarPor('Valor estimado');
    expect(valor().getAttribute('aria-sort')).toBe('ascending');
    // A ordenação vai para a URL (sobrevive ao "Voltar"), sem recarregar.
    expect(endereco()).toBe('/editais?ordenar=valor&sentido=asc');
    expect(objetos()).toEqual([REDE, HIDRO, PERDAS]);
    ordenarPor('Valor estimado');
    expect(valor().getAttribute('aria-sort')).toBe('descending');
    expect(endereco()).toBe('/editais?ordenar=valor&sentido=desc');
    expect(objetos()).toEqual([HIDRO, REDE, PERDAS]);

    // "Objeto e órgão" ordena pelo nome do órgão.
    ordenarPor('Objeto e órgão');
    expect(objetos()).toEqual([PERDAS, HIDRO, REDE]);
    ordenarPor('Aderência');
    expect(objetos()).toEqual([PERDAS, REDE, HIDRO]);
    ordenarPor('Prazo');
    expect(objetos()).toEqual([REDE, HIDRO, PERDAS]);
    // A prioridade continua a do servidor: ordenar não pede nada à API.
    expect(listar).toHaveBeenCalledTimes(1);
  });

  it('a ordenação vem da URL e o link do detalhe a leva junto; coluna desconhecida é ignorada', async () => {
    abrirTres('?ordenar=valor&sentido=desc');
    await tabela();
    expect(cabecalho('Valor estimado').getAttribute('aria-sort')).toBe('descending');
    expect(objetos()).toEqual([HIDRO, REDE, PERDAS]);
    expect(within(linhas()[0]!).getByRole('link').getAttribute('href')).toBe(
      '/edital/pncp~c?ordenar=valor&sentido=desc',
    );
    cleanup();

    abrirTres('?ordenar=inexistente&sentido=desc');
    await tabela();
    expect(objetos()).toEqual([REDE, PERDAS, HIDRO]);
  });

  it('exportar CSV baixa o que está na tela: ";", BOM e na ordem da tabela', async () => {
    const {soltar, clique, blob} = prepararDownload();
    abrirTres();
    await tabela();
    ordenarPor('Prazo');
    ordenarPor('Prazo');
    fireEvent.click(botao('Exportar CSV'));

    expect(clique).toHaveBeenCalledTimes(1);
    await vi.waitFor(() => expect(soltar).toHaveBeenCalledWith('blob:editais'));
    const bytes = new Uint8Array(await blob().arrayBuffer());
    // BOM UTF-8 (EF BB BF) na frente, para o Excel ler os acentos.
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    const csv = new TextDecoder().decode(bytes).split('\r\n');
    // O CSV continua com prioridade, fonte e modalidade, que saíram das colunas da tela.
    expect(csv[0]).toBe(
      'Prioridade;Encerramento;Dias restantes;Órgão;Município/UF;Origem do município;Objeto;' +
        'Fonte;Modalidade;' +
        'Valor estimado (R$);Origem do valor;Aderência;Triagem;Id',
    );
    // Prazo decrescente: 10/12, 01/12, 27/11. Aspas e ";" do objeto vão entre aspas.
    expect(csv[1]).toBe(
      '2;10/12/2026 08:00;14;Compesa Alfa;—/PE;;"Controle de perdas; ""lote 2""";Compesa;' +
        'Pregão - Eletrônico;;;apto;sem triagem;compesa~b',
    );
    expect(csv[2]!.startsWith('3;01/12/2026 08:00;5;DAE Gama;')).toBe(true);
    expect(csv[2]).toContain(';1500000,00;fonte;sem análise · conferir edital;');
    expect(csv[3]).toContain(';845000,00;fonte;verificar: Visita técnica;');
    expect(csv).toHaveLength(5);
    expect(csv[4]).toBe('');
    clique.mockRestore();
  });

  const lidosPelaIa = [
    edital({
      id_publico: 'pncp~x',
      objeto: '=HYPERLINK("http://x";"clique")',
      orgao_nome: '-Órgão',
      data_encerramento_proposta: null,
      prazo_a_confirmar: true,
      valor_estimado: null,
      orcamento_sigiloso: true,
    }),
    edital({
      id_publico: 'pncp~y',
      objeto: '@soma',
      valor_do_edital: true,
      municipio: 'Curitiba',
      municipio_do_edital: true,
    }),
  ];

  it('o CSV neutraliza fórmula no texto e diz prazo a confirmar, sigiloso e valor e município a conferir', async () => {
    const {clique, blob} = prepararDownload();
    abrir('', resposta(lidosPelaIa));
    await tabela();
    fireEvent.click(botao('Exportar CSV'));

    const texto = await blob().text();
    const [, x, y] = texto.replace(/^\uFEFF/, '').split('\r\n');
    expect(x).toBe(
      `1;a confirmar;;'-Órgão;Holambra/SP;fonte;"'=HYPERLINK(""http://x"";""clique"")";PNCP;` +
        'Concorrência - Eletrônica;;sigiloso;sem análise · conferir edital;sem triagem;pncp~x',
    );
    expect(y).toContain(";'@soma;");
    // Valor e município que a IA leu no edital: "a conferir", nunca como dado da fonte.
    expect(y).toContain(';Curitiba/SP;lido pela IA no edital, a conferir;');
    expect(y).toContain(';845000,00;lido pela IA no edital, a conferir;');
    clique.mockRestore();
  });

  it('a linha marca valor e local a conferir só no edital lido pela IA', async () => {
    abrir('', resposta(lidosPelaIa));
    await tabela();
    const selos = (objeto: string) =>
      within(linhaDe(objeto))
        .queryAllByText(/a conferir$/)
        .map(s => s.textContent);
    expect(selos('@soma')).toEqual(['local a conferir', 'valor a conferir']);
    expect(selos('=HYPERLINK("http://x";"clique")')).toEqual([]);
  });
});

describe('Lista: seleção, triagem em lote e páginas', () => {
  const gravada = (estado: Parameters<Fonte['triar']>[1]) => ({
    estado,
    motivo: null,
    alterado_por: 'ana',
    alterado_em: '2026-11-26T12:00:00-03:00',
  });
  const triarOk = () => vi.fn<Fonte['triar']>(async (_id, estado) => gravada(estado));
  const barra = () => within(screen.getByRole('toolbar', {name: 'Triagem em lote'}));
  const triarMarcados = (rotulo: string) =>
    act(async () => fireEvent.click(barra().getByRole('button', {name: rotulo})));
  // O texto do aviso também sai na região viva; a consulta fica dentro do viewport dos avisos.
  const avisos = async () => within(await screen.findByRole('region', {hidden: true}));

  it('a barra de seleção só aparece com linha marcada e conta os selecionados', async () => {
    abrirTres();
    await tabela();
    expect(screen.queryByRole('toolbar', {name: 'Triagem em lote'})).toBeNull();

    marcar(REDE);
    expect(barra().getByText('1 selecionado')).toBeTruthy();
    for (const rotulo of ['Avaliando', 'Vamos participar', NAO_VAMOS])
      expect(barra().getByRole('button', {name: rotulo})).toBeTruthy();
    marcar(HIDRO);
    expect(barra().getByText('2 selecionados')).toBeTruthy();

    fireEvent.click(barra().getByRole('button', {name: 'Limpar seleção'}));
    expect(screen.queryByRole('toolbar', {name: 'Triagem em lote'})).toBeNull();
  });

  it('"Não vamos" na barra tria os dois selecionados, que somem, e avisa uma vez só', async () => {
    const triar = triarOk();
    abrirTres('', {triar});
    await tabela();
    marcar(REDE);
    marcar(HIDRO);

    await triarMarcados(NAO_VAMOS);

    expect(triar).toHaveBeenCalledTimes(2);
    expect(triar.mock.calls.map(([id, estado]) => [id, estado])).toEqual([
      ['pncp~a', 'nao_vamos'],
      ['pncp~c', 'nao_vamos'],
    ]);
    expect(objetos()).toEqual([PERDAS]);
    expect((await avisos()).getAllByText('2 marcados como Não vamos.')).toHaveLength(1);
    expect((await avisos()).queryByText(/gravad/)).toBeNull();
    expect(screen.queryByRole('toolbar', {name: 'Triagem em lote'})).toBeNull();
    expect(screen.getByText(/reordena só os 1 editais carregados/)).toBeTruthy();
  });

  it('"Desfazer" do lote devolve cada edital ao estado em que estava', async () => {
    const triar = triarOk();
    const limparTriagem = vi.fn<Fonte['limparTriagem']>(async () => undefined);
    abrirTres('', {triar, limparTriagem});
    await tabela();
    marcar(REDE);
    marcar(HIDRO);
    await triarMarcados(NAO_VAMOS);
    expect(objetos()).toEqual([PERDAS]);

    // No jsdom o viewport dos avisos fica fora da árvore acessível: o botão sai pelo texto.
    const desfazer = (await screen.findByText('Desfazer')).closest('button');
    fireEvent.click(desfazer as HTMLElement);
    // Os dois estavam sem triagem: voltar é limpar a triagem de cada um.
    await vi.waitFor(() => expect(limparTriagem).toHaveBeenCalledTimes(2));
    await vi.waitFor(() => expect(objetos()).toHaveLength(3));
  });

  it('"Sem triagem" na barra limpa a triagem dos selecionados', async () => {
    const limparTriagem = vi.fn<Fonte['limparTriagem']>(async () => undefined);
    abrirTres('', {limparTriagem});
    await tabela();
    marcar(REDE);
    await triarMarcados('Sem triagem');
    expect(limparTriagem).toHaveBeenCalledTimes(1);
    expect((await avisos()).getAllByText('1 marcados como Sem triagem.')).toHaveLength(1);
  });
  it('com uma das duas gravações falhando, uma linha fica e o aviso diz "1 não foi gravado"', async () => {
    const triar = vi.fn<Fonte['triar']>(async (id, estado) => {
      if (id === 'pncp~c') throw new Error('A API respondeu 500');
      return gravada(estado);
    });
    abrirTres('', {triar});
    await tabela();
    marcar(REDE);
    marcar(HIDRO);

    await triarMarcados(NAO_VAMOS);

    expect(triar).toHaveBeenCalledTimes(2);
    expect((await avisos()).getAllByText('1 não foi gravado. Tente de novo.')).toHaveLength(1);
    expect(objetos()).toEqual([PERDAS, HIDRO]);
    expect(within(linhaDe(HIDRO)).getByText('sem triagem')).toBeTruthy();
    expect((await avisos()).queryByText(/marcados como/)).toBeNull();
  });

  it('com as duas gravações falhando, as linhas voltam e o aviso vai no plural', async () => {
    const triar = vi.fn<Fonte['triar']>().mockRejectedValue(new Error('A API respondeu 500'));
    abrirTres('', {triar});
    await tabela();
    marcar(REDE);
    marcar(PERDAS);

    await triarMarcados(NAO_VAMOS);

    expect((await avisos()).getByText('2 não foram gravados. Tente de novo.')).toBeTruthy();
    expect(objetos()).toEqual([REDE, PERDAS, HIDRO]);
  });

  it('409 de edital com etapa registrada: o aviso do lote diz para desfazer a etapa', async () => {
    const comEtapa = () => Promise.reject(new ErroFonte('A API respondeu 409', 409));
    const triar = vi.fn<Fonte['triar']>(comEtapa);
    abrirTres('', {triar});
    await tabela();
    marcar(REDE);
    await triarMarcados(NAO_VAMOS);
    expect((await avisos()).getAllByText(TRIAGEM_COM_ETAPA)).toHaveLength(1);
    expect((await avisos()).queryByText(/Tente de novo/)).toBeNull();
    expect(objetos()).toEqual([REDE, PERDAS, HIDRO]);
    cleanup();

    // Dois selecionados, um com etapa e um que grava: só o travado fica, com a explicação.
    const misto = vi.fn<Fonte['triar']>((id, estado) =>
      id === 'pncp~c' ? comEtapa() : Promise.resolve(gravada(estado)),
    );
    abrirTres('', {triar: misto});
    await tabela();
    marcar(REDE);
    marcar(HIDRO);
    await triarMarcados(NAO_VAMOS);
    expect((await avisos()).getByText(TRIAGEM_COM_ETAPA)).toBeTruthy();
    expect(objetos()).toEqual([PERDAS, HIDRO]);
    cleanup();

    // Dois travados e um que falha por outro motivo.
    const tresFalhas = vi.fn<Fonte['triar']>(id =>
      id === 'compesa~b' ? Promise.reject(new Error('A API respondeu 500')) : comEtapa(),
    );
    abrirTres('', {triar: tresFalhas});
    await tabela();
    for (const objeto of [REDE, PERDAS, HIDRO]) marcar(objeto);
    await triarMarcados(NAO_VAMOS);
    expect(
      (await avisos()).getByText(
        '3 não foram gravados: 2 têm etapa registrada. Desfaça a etapa no edital antes de mudar a triagem.',
      ),
    ).toBeTruthy();
  });

  it('o lote pula quem tem etapa registrada e diz quantos pulou', async () => {
    const participando = {...gravada('participar')};
    const comEtapa = (indice: number) =>
      ({...tres[indice], triagem: participando, etapa: 'proposta_enviada'}) as const;
    const triar = triarOk();
    abrir('', resposta([comEtapa(0), tres[1], comEtapa(2)]), {triar});
    await tabela();
    for (const objeto of [REDE, PERDAS, HIDRO]) marcar(objeto);
    await triarMarcados(NAO_VAMOS);
    expect(triar.mock.calls.map(([id]) => id)).toEqual(['compesa~b']);
    expect(
      (await avisos()).getByText('1 marcados como Não vamos. 2 pulados: têm etapa registrada.'),
    ).toBeTruthy();
    expect(objetos()).toEqual([REDE, HIDRO]);
    expect(within(linhaDe(REDE)).getByText('Vamos participar')).toBeTruthy();

    // Só quem tem etapa selecionado: nada é pedido à API e o aviso diz o que fazer.
    marcar(REDE);
    await triarMarcados('Avaliando');
    expect(triar).toHaveBeenCalledTimes(1);
    expect(
      (await avisos()).getByText(
        '1 pulado: tem etapa registrada. Desfaça a etapa no edital antes de mudar a triagem.',
      ),
    ).toBeTruthy();
  });

  it('"Avaliando" e "Vamos participar" em lote mudam a coluna Triagem e a linha fica', async () => {
    const triar = triarOk();
    abrirTres('', {triar});
    await tabela();
    marcar(REDE);
    marcar(PERDAS);
    await triarMarcados('Avaliando');
    expect((await avisos()).getByText('2 marcados como Avaliando.')).toBeTruthy();
    expect(within(linhaDe(REDE)).getByText('Avaliando')).toBeTruthy();
    expect(within(linhaDe(PERDAS)).getByText('Avaliando')).toBeTruthy();

    marcar(HIDRO);
    await triarMarcados('Vamos participar');
    expect(within(linhaDe(HIDRO)).getByText('Vamos participar')).toBeTruthy();
    expect(objetos()).toEqual([REDE, PERDAS, HIDRO]);
    expect(triar).toHaveBeenCalledTimes(3);
  });

  it.each(['?triagem=nao_vamos', '?nao_vamos=true'])(
    'com %s na URL o marcado como "Não vamos" continua na tela',
    async consulta => {
      abrir(consulta);
      await tabela();
      marcar(OBJETO);
      await triarMarcados(NAO_VAMOS);
      expect(within(linhaDe(OBJETO)).getByText(NAO_VAMOS)).toBeTruthy();
    },
  );

  it('o único edital marcado como "Não vamos" some e fica o estado vazio', async () => {
    abrir();
    await tabela();
    marcar(OBJETO);
    await triarMarcados(NAO_VAMOS);
    expect(screen.queryByText(OBJETO)).toBeNull();
    expect(screen.getByText('Nenhum edital com esses filtros')).toBeTruthy();
  });

  const trinta = Array.from({length: POR_PAGINA + 5}, (_, i) =>
    edital({id_publico: `pncp~${i + 1}`, objeto: `Edital ${String(i + 1).padStart(2, '0')}`}),
  );

  it('com 30 editais a primeira página mostra 25 linhas e a segunda, as outras 5', async () => {
    abrir('', resposta(trinta));
    await tabela();
    expect(POR_PAGINA).toBe(25);
    expect(linhas()).toHaveLength(25);
    expect(objetos()[0]).toBe('Edital 01');
    expect(objetos()[24]).toBe('Edital 25');
    expect(screen.getByText(/reordena só os 30 editais carregados/)).toBeTruthy();

    // O último botão da paginação é o de ir para a página seguinte.
    fireEvent.click(navegacao(-1).getAllByRole('button').at(-1)!);
    // A página vai para a URL (`?pagina=2`), para o caminho de volta do edital cair nela.
    await vi.waitFor(() => expect(linhas()).toHaveLength(5));
    expect(objetos()[0]).toBe('Edital 26');
    expect(endereco()).toContain('pagina=2');
  });
});

describe('Lista: adiados', () => {
  it('a aba "Adiados" vem depois de "Descartados", vai para a URL e pede só os adiados', async () => {
    const adiado = edital({id_publico: 'pncp~x', objeto: 'Adutora adiada', adiado_ate: '2026-12-09'});
    const listar = abrir('?linha=redes', resposta([adiado]));
    await tabela();
    expect(abas().map(a => a.textContent).at(-1)).toContain('Adiados');
    await irParaAba('Adiados');
    await ultimaChamada(listar, {linha: 'redes', adiados: true});
    expect(endereco()).toBe('/editais?linha=redes&adiados=true');
    await tabela();
    expect(abaMarcada()).toEqual([expect.stringContaining('Adiados')]);
    expect(within(linhaDe('Adutora adiada')).getByText('adiado até 09/12')).toBeTruthy();
  });

  it('edital triado não mostra o selo de adiado (triar apaga o adiamento)', async () => {
    const triado = edital({
      adiado_ate: '2026-12-09',
      triagem: {estado: 'avaliando', motivo: null, alterado_por: 'ana', alterado_em: recente},
    });
    abrir('', resposta([triado]));
    await tabela();
    expect(screen.queryByText(/adiado até/)).toBeNull();
  });
});

describe('Lista: adiado que foi triado', () => {
  it('triado em lote e devolvido a "sem triagem", o selo de adiado não volta (triar apaga)', async () => {
    const lote = (rotulo: string) =>
      act(async () =>
        fireEvent.click(
          within(screen.getByRole('toolbar', {name: 'Triagem em lote'})).getByRole('button', {
            name: rotulo,
          }),
        ),
      );
    abrir('', resposta([edital({adiado_ate: '2026-12-09'})]));
    await tabela();
    expect(within(linhaDe(OBJETO)).getByText('adiado até 09/12')).toBeTruthy();
    marcar(OBJETO);
    await lote('Avaliando');
    marcar(OBJETO);
    await lote('Sem triagem');
    expect(within(linhaDe(OBJETO)).getByText('sem triagem')).toBeTruthy();
    expect(screen.queryByText(/adiado até/)).toBeNull();
  });
});

describe('Lista: visões salvas', () => {
  const REDES_SP: Visao = {nome: 'Redes SP', consulta: 'linha=redes&uf=SP'};
  const NOVOS_PE: Visao = {nome: 'Novos PE', consulta: 'uf=PE&novos=true'};
  const comVisoes = (consulta: string, visoes: Visao[], parcial: Partial<Fonte> = {}) =>
    abrir(consulta, resposta(tres), {visoes: async () => visoes, ...parcial});
  const noDialogo = () => within(screen.getByRole('dialog', {hidden: true}));
  const nomear = (nome: string) =>
    fireEvent.change(noDialogo().getByLabelText(/^Nome da visão/), {target: {value: nome}});
  const tocarNoDialogo = (papel: 'dialog' | 'alertdialog', rotulo: string) =>
    act(async () =>
      fireEvent.click(
        within(screen.getByRole(papel, {hidden: true})).getByText(rotulo).closest('button') as HTMLElement,
      ),
    );
  const salvarComo = async (nome: string) => {
    fireEvent.click(botao('Salvar visão'));
    nomear(nome);
    await tocarNoDialogo('dialog', 'Salvar');
  };

  it('as visões salvas viram abas depois das fixas; abrir uma põe os filtros dela na URL', async () => {
    const listar = comVisoes('?linha=perdas&ordenar=valor&sentido=desc&pagina=2', [REDES_SP, NOVOS_PE]);
    await tabela();
    await navegacao(0).findByRole('button', {name: 'Redes SP'});
    expect(abas().map(a => a.textContent).slice(-3)).toEqual([
      expect.stringContaining('Adiados'),
      expect.stringContaining('Redes SP'),
      expect.stringContaining('Novos PE'),
    ]);
    semBotao('Excluir visão');

    await irParaAba('Novos PE');
    // Os filtros de antes saem (a linha, inclusive); a ordenação fica e a página volta à 1.
    expect(endereco()).toBe('/editais?uf=PE&novos=true&visao_salva=Novos+PE&ordenar=valor&sentido=desc');
    await ultimaChamada(listar, {ufs: ['PE'], novos: true});
    await tabela();
    expect(abaMarcada()).toEqual([expect.stringContaining('Novos PE')]);
    expect(botao('Excluir visão')).toBeTruthy();
  });

  it('visão com os filtros de uma aba fixa não toma a aba: a fixa vale até a visão ser clicada', async () => {
    const TUDO: Visao = {nome: 'Tudo', consulta: ''};
    const listar = comVisoes('', [TUDO]);
    await tabela();
    await navegacao(0).findByRole('button', {name: 'Tudo'});
    expect(abaMarcada()).toEqual([expect.stringContaining('Abertos')]);
    semBotao('Excluir visão');

    await irParaAba('Tudo');
    // O nome da visão aberta vai na URL só para marcar a aba: a API não o recebe.
    expect(endereco()).toBe('/editais?visao_salva=Tudo');
    expect(abaMarcada()).toEqual([expect.stringContaining('Tudo')]);
    expect(botao('Excluir visão')).toBeTruthy();
    expect(listar).toHaveBeenCalledTimes(1);

    await irParaAba('Abertos');
    expect(endereco()).toBe('/editais');
    expect(abaMarcada()).toEqual([expect.stringContaining('Abertos')]);
  });

  it('clicar numa aba fixa com uma visão salva aberta sai da visão (linha e UF inclusive)', async () => {
    const listar = comVisoes('?ordenar=valor', [REDES_SP]);
    await tabela();
    await irParaAba('Redes SP');
    await ultimaChamada(listar, {linha: 'redes', ufs: ['SP']});
    await tabela();
    expect(abaMarcada()).toEqual([expect.stringContaining('Redes SP')]);

    await irParaAba('Novos');
    expect(endereco()).toBe('/editais?ordenar=valor&novos=true');
    await ultimaChamada(listar, {novos: true});
    await tabela();
    expect(abaMarcada()).toEqual([expect.stringContaining('Novos')]);
    semBotao('Excluir visão');
  });

  it('sem visão aberta, trocar de aba fixa mantém linha e UF', async () => {
    comVisoes('?linha=redes&uf=PE', [REDES_SP]);
    await tabela();
    await irParaAba('Novos');
    expect(endereco()).toBe('/editais?linha=redes&uf=PE&novos=true');
  });

  it('mexer num filtro com a visão aberta tira o nome dela da URL', async () => {
    comVisoes('', [REDES_SP]);
    await tabela();
    await irParaAba('Redes SP');
    expect(endereco()).toBe('/editais?linha=redes&uf=SP&visao_salva=Redes+SP');
    await tabela();
    await escolherLinha('Perdas');
    expect(endereco()).toBe('/editais?uf=SP&linha=perdas');
  });

  it('duas visões com os mesmos filtros: fica marcada a que foi clicada', async () => {
    const GEMEA: Visao = {nome: 'Redes paulistas', consulta: REDES_SP.consulta};
    comVisoes('', [REDES_SP, GEMEA]);
    await tabela();
    await irParaAba('Redes paulistas');
    expect(endereco()).toBe('/editais?linha=redes&uf=SP&visao_salva=Redes+paulistas');
    await tabela();
    expect(abaMarcada()).toEqual([expect.stringContaining('Redes paulistas')]);
    await irParaAba('Redes SP');
    await vi.waitFor(() => expect(abaMarcada()).toEqual([expect.stringContaining('Redes SP')]));
  });

  it('salvar uma visão igual a uma aba fixa marca a visão nova; o nome não entra no que é gravado', async () => {
    const salvarVisao = vi.fn<Fonte['salvarVisao']>(async (nome, consulta) => ({nome, consulta}));
    comVisoes('?novos=true&visao_salva=Antiga', [], {salvarVisao});
    await tabela();
    expect(abaMarcada()).toEqual([expect.stringContaining('Novos')]);
    await salvarComo('Só novos');
    expect(salvarVisao).toHaveBeenCalledExactlyOnceWith('Só novos', 'novos=true');
    expect(abaMarcada()).toEqual([expect.stringContaining('Só novos')]);
  });

  it('"Salvar visão" grava só os filtros (sem ordenação, página nem visão) e marca a aba nova', async () => {
    const salvarVisao = vi.fn<Fonte['salvarVisao']>(async (nome, consulta) => ({nome, consulta}));
    comVisoes(
      '?uf=SP&linha=redes&novos=true&veredito=apto&triagem=sem&ordenar=valor&sentido=desc&pagina=2&visao=tabela',
      [],
      {salvarVisao},
    );
    await tabela();
    await salvarComo('  Redes   novas  ');
    expect(salvarVisao).toHaveBeenCalledExactlyOnceWith(
      'Redes novas',
      'linha=redes&uf=SP&novos=true&veredito=apto&triagem=sem',
    );
    expect(screen.queryByRole('dialog', {hidden: true})).toBeNull();
    expect(abaMarcada()).toEqual([expect.stringContaining('Redes novas')]);
  });

  it('sem filtro nenhum a visão guarda a consulta vazia; valor fora do contrato não entra', async () => {
    const salvarVisao = vi.fn<Fonte['salvarVisao']>(async (nome, consulta) => ({nome, consulta}));
    comVisoes('?linha=nao-existe&uf=XX&encerra_em_dias=abc', [], {salvarVisao});
    await tabela();
    await salvarComo('Tudo');
    expect(salvarVisao).toHaveBeenCalledExactlyOnceWith('Tudo', '');
  });

  it('nome vazio ou com mais de 40 caracteres não é enviado', async () => {
    const salvarVisao = vi.fn<Fonte['salvarVisao']>();
    comVisoes('', [], {salvarVisao});
    await tabela();
    await salvarComo('   ');
    expect(noDialogo().getByText('Dê um nome à visão.')).toBeTruthy();
    nomear('n'.repeat(41));
    await tocarNoDialogo('dialog', 'Salvar');
    expect(noDialogo().getByText('O nome pode ter até 40 caracteres (este tem 41).')).toBeTruthy();
    expect(salvarVisao).not.toHaveBeenCalled();
    nomear('n'.repeat(40));
    await tocarNoDialogo('dialog', 'Cancelar');
    expect(screen.queryByRole('dialog', {hidden: true})).toBeNull();
  });

  it('409 do teto de 10 visões mostra a frase da API; 422 e outras falhas, a frase própria', async () => {
    const detalhe = 'você já tem 10 visões salvas: exclua alguma antes de salvar outra';
    const salvarVisao = vi
      .fn<Fonte['salvarVisao']>()
      .mockRejectedValueOnce(new ErroFonte('A API respondeu 409', 409, detalhe))
      .mockRejectedValueOnce(new ErroFonte('A API respondeu 422', 422))
      .mockRejectedValueOnce(new Error('sem rede'));
    comVisoes('', [], {salvarVisao});
    await tabela();
    await salvarComo('Mais uma');
    expect(
      noDialogo().getByText('Você já tem 10 visões salvas: exclua alguma antes de salvar outra.'),
    ).toBeTruthy();
    await tocarNoDialogo('dialog', 'Salvar');
    expect(noDialogo().getByText(/^A API não aceitou este nome ou estes filtros\./)).toBeTruthy();
    await tocarNoDialogo('dialog', 'Salvar');
    expect(noDialogo().getByText('Não foi possível salvar a visão. Tente de novo.')).toBeTruthy();
    semBotao('Mais uma');
  });

  it('salvar com um nome que já existe troca a consulta da aba, sem criar outra', async () => {
    comVisoes('?uf=PE', [REDES_SP]);
    await tabela();
    await navegacao(0).findByRole('button', {name: 'Redes SP'});
    await salvarComo('redes sp');
    expect(abas().filter(a => /redes sp/i.test(a.textContent ?? ''))).toHaveLength(1);
    expect(abaMarcada()).toEqual([expect.stringContaining('redes sp')]);
  });

  it('"Excluir visão" pede confirmação, apaga e tira a aba', async () => {
    const apagarVisao = vi.fn<Fonte['apagarVisao']>(async () => undefined);
    comVisoes('?linha=redes&uf=SP', [REDES_SP, NOVOS_PE], {apagarVisao});
    await tabela();
    fireEvent.click(await screen.findByRole('button', {name: 'Excluir visão'}));
    expect(apagarVisao).not.toHaveBeenCalled();
    expect(
      within(screen.getByRole('alertdialog', {hidden: true})).getByText('Excluir a visão “Redes SP”?'),
    ).toBeTruthy();
    await tocarNoDialogo('alertdialog', 'Excluir');
    expect(apagarVisao).toHaveBeenCalledExactlyOnceWith('Redes SP');
    semBotao('Redes SP');
    expect(aba('Novos PE')).toBeTruthy();
    semBotao('Excluir visão');
    // Os filtros continuam na URL: só a aba some.
    expect(endereco()).toBe('/editais?linha=redes&uf=SP');
  });

  it('falha ao excluir devolve a aba e avisa', async () => {
    comVisoes('?linha=redes&uf=SP', [REDES_SP], {
      apagarVisao: async () => {
        throw new Error('A API respondeu 500');
      },
    });
    await tabela();
    fireEvent.click(await screen.findByRole('button', {name: 'Excluir visão'}));
    await tocarNoDialogo('alertdialog', 'Excluir');
    expect(
      await within(screen.getByRole('region', {hidden: true})).findByText(
        'Não foi possível excluir a visão. Ela voltou para as abas.',
      ),
    ).toBeTruthy();
    expect(aba('Redes SP')).toBeTruthy();
  });

  it('falha ao excluir repõe só a visão excluída, sem desfazer o que foi salvo no meio', async () => {
    const apagando = pendente<undefined>();
    comVisoes('?linha=redes&uf=SP', [REDES_SP, NOVOS_PE], {apagarVisao: () => apagando.promessa});
    await tabela();
    fireEvent.click(await screen.findByRole('button', {name: 'Excluir visão'}));
    await tocarNoDialogo('alertdialog', 'Excluir');
    semBotao('Redes SP');
    // Com a exclusão ainda no ar, outra visão é salva.
    await salvarComo('Do meio');
    await act(async () => apagando.rejeitar(new Error('A API respondeu 500')));
    // A excluída volta para o lugar dela; a salva no meio continua.
    expect(abas().map(a => a.textContent).slice(-3)).toEqual([
      expect.stringContaining('Redes SP'),
      expect.stringContaining('Novos PE'),
      expect.stringContaining('Do meio'),
    ]);
  });

  it('Enter duas vezes no nome grava uma vez só', async () => {
    const gravando = pendente<Visao>();
    const salvarVisao = vi.fn<Fonte['salvarVisao']>(() => gravando.promessa);
    comVisoes('', [], {salvarVisao});
    await tabela();
    fireEvent.click(botao('Salvar visão'));
    nomear('Rápida');
    const campo = noDialogo().getByLabelText(/^Nome da visão/);
    await act(async () => {
      fireEvent.keyDown(campo, {key: 'Enter'});
      fireEvent.keyDown(campo, {key: 'Enter'});
    });
    await act(async () => fireEvent.keyDown(campo, {key: 'Enter'}));
    expect(salvarVisao).toHaveBeenCalledTimes(1);
    await act(async () => gravando.resolver({nome: 'Rápida', consulta: ''}));
    expect(screen.queryByRole('dialog', {hidden: true})).toBeNull();
  });

  it.each(['.', '..', ' .. '])('o nome "%s" é recusado na tela, com a frase da API', async nome => {
    const salvarVisao = vi.fn<Fonte['salvarVisao']>();
    comVisoes('', [], {salvarVisao});
    await tabela();
    await salvarComo(nome);
    expect(noDialogo().getByText('O nome da visão não pode ser só ponto (“.” ou “..”).')).toBeTruthy();
    expect(salvarVisao).not.toHaveBeenCalled();
  });

  it('422 ao abrir uma visão mostra o aviso em português, sem quebrar; "Mostrar todos" limpa', async () => {
    const listar = vi.fn<Fonte['listar']>(async f => {
      if (f.linha === 'redes') throw new ErroFonte('A API respondeu 422', 422);
      return resposta(tres);
    });
    renderizar(<Lista />, {
      fonte: fonteFalsa({listar, visoes: async () => [REDES_SP]}),
      endereco: '/editais',
      padrao: '/editais',
    });
    await tabela();
    await irParaAba('Redes SP');
    expect(await screen.findByText('Esta visão usa um filtro que não existe mais')).toBeTruthy();
    expect(screen.queryByText('Não foi possível carregar os editais')).toBeNull();
    expect(abaMarcada()).toEqual([expect.stringContaining('Redes SP')]);
    expect(botao('Excluir visão')).toBeTruthy();

    fireEvent.click(botao(MOSTRAR_TODOS));
    expect(endereco()).toBe('/editais');
    await tabela();
    expect(screen.queryByText(/filtro que não existe mais/)).toBeNull();
  });

  it('422 num endereço sem visão salva também avisa em português', async () => {
    abrir('?uf=SP', resposta([]), {
      listar: async () => {
        throw new ErroFonte('A API respondeu 422', 422);
      },
    });
    expect(await screen.findByText('Este endereço usa um filtro que não existe mais')).toBeTruthy();
    semBotao('Tentar de novo');
  });

  it('visão com linha que saiu do contrato: a tela ignora o filtro, marca a aba e avisa', async () => {
    const antiga: Visao = {nome: 'Drenagem', consulta: 'linha=drenagem&uf=SP'};
    const listar = comVisoes('', [antiga]);
    await tabela();
    await irParaAba('Drenagem');
    await ultimaChamada(listar, {ufs: ['SP']});
    expect(await screen.findByText('Esta visão usa um filtro que não existe mais')).toBeTruthy();
    expect(abaMarcada()).toEqual([expect.stringContaining('Drenagem')]);
    await tabela();
  });

  it('falha ao ler as visões não derruba a lista', async () => {
    abrir('', resposta(tres), {
      visoes: async () => {
        throw new Error('A API respondeu 500');
      },
    });
    await tabela();
    expect(abas().map(a => a.textContent).at(-1)).toContain('Adiados');
    expect(botao('Salvar visão')).toBeTruthy();
  });
});
