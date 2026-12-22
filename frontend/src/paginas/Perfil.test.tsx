// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, waitFor, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {Fonte} from '../dados/fonte';
import {ErroFonte} from '../dados/fonteApi';
import type {DadosPerfil, Perfil as PerfilDaApi} from '../dados/tipos';
import {fonteFalsa, pendente, renderizar} from '../testes/apoio';
import {Perfil} from './Perfil';

afterEach(cleanup);

const PENDENCIAS_TITULO = 'O que os editais abertos pedem e a FR ainda não informou';

/** Perfil FICTÍCIO, com os blocos de aderência que a tela não edita. */
const dadosDeTeste = (): DadosPerfil => ({
  porte: 'demais',
  uf_sede: 'MG',
  capital_social: '1000000',
  patrimonio_liquido: '1500000.50',
  garantia_maxima_percentual: '5',
  faz_visita_tecnica: true,
  depende_de_consorcio: false,
  subcontratacao_percentual: null,
  valor_maximo_obra: '5000000',
  documentos: ['certidao_federal', 'certidao_fgts'],
  qualificacoes: ['registro_crea'],
  indices_contabeis: {lg: '1.80', lc: '2.10', sg: null, eg: '0.42'},
  atestados: [
    {descricao: 'Rede de água (exemplo)', termos: ['rede de agua'], quantidade: '30000', unidade: 'm'},
  ],
  aderencia: {
    pesos: {geografia: 15},
    linhas: {redes: 0.6},
    ajustes: {geografia: {longe_grande: 0.5}},
    bases: [{nome: 'Ponto (exemplo)', lat: -25.43, lon: -49.27, raio_km: 200}],
    raio_km: 300,
    valor_min: '200000',
    valor_max: '2000000.00',
    valor_consorcio_max: '50000000',
    tipos_cliente: ['prefeitura'],
  },
});

const perfilDaApi = (parcial: Partial<PerfilDaApi> = {}): PerfilDaApi => ({
  dados: dadosDeTeste(),
  alterado_por: 'ana',
  alterado_em: '2026-11-26T12:00:00-03:00',
  recalculo_pendente: false,
  pode_editar: true,
  ...parcial,
});

const semPerfil = (): PerfilDaApi =>
  perfilDaApi({dados: null, alterado_por: null, alterado_em: null});

const mostrar = (parcial: Partial<Fonte> = {}) =>
  renderizar(<Perfil />, {
    fonte: fonteFalsa({perfil: async () => perfilDaApi(), ...parcial}),
    endereco: '/perfil',
    padrao: '/perfil',
  });

const campo = (nome: string | RegExp) => screen.findByRole<HTMLInputElement>('textbox', {name: nome});
const escrever = (onde: HTMLElement, texto: string) =>
  act(async () => fireEvent.change(onde, {target: {value: texto}}));
const clicar = (onde: HTMLElement) => act(async () => fireEvent.click(onde));
const botaoSalvar = () => screen.getByRole<HTMLButtonElement>('button', {name: 'Salvar'});
const desligado = (b: HTMLElement) =>
  b.hasAttribute('disabled') || b.getAttribute('aria-disabled') === 'true';
const CAPITAL = 'Capital social (R$)';

/**
 * O campo `coluna` da linha `n` (de 1) de uma lista editável. A primeira linha leva o nome da
 * coluna; as outras, o nome e a posição ("Termos, atestado 2 de 3").
 */
function naLinha(lista: string, n: number, coluna: string): HTMLInputElement {
  const linhas = within(screen.getByRole('group', {name: lista})).getAllByRole('listitem');
  return within(linhas[n - 1]).getByRole<HTMLInputElement>('textbox', {
    name: nome => nome === coluna || nome.startsWith(`${coluna}, `),
  });
}
const ATESTADOS = 'Atestados técnicos';
const BASES = 'Bases de operação';

describe('Perfil da empresa: pendências', () => {
  it('mostra o que os editais pedem, com a contagem, e o atalho leva à seção do formulário', async () => {
    mostrar({
      pendenciasDoPerfil: async () => [
        {campo: 'capital_social_minimo', rotulo: 'Capital social mínimo', editais: 3},
        {campo: 'atestados', rotulo: 'Atestado técnico', editais: 1},
        {campo: 'prazo_execucao_dias', rotulo: 'Prazo de execução', editais: 1},
      ],
    });
    expect(await screen.findByRole('heading', {level: 1, name: 'Perfil da empresa'})).toBeTruthy();
    const bloco = within(await screen.findByRole('region', {name: PENDENCIAS_TITULO}));
    expect(await bloco.findByText('Capital social mínimo')).toBeTruthy();
    expect(bloco.getByText('3 editais')).toBeTruthy();
    expect(bloco.getByText('Atestado técnico')).toBeTruthy();
    expect(bloco.getAllByText('1 edital')).toHaveLength(2);
    // O campo que a tela não preenche aparece, mas sem atalho.
    expect(bloco.getAllByRole('button', {name: /^Preencher em /})).toHaveLength(2);

    await clicar(bloco.getByRole('button', {name: 'Preencher em Atestados'}));
    expect(document.activeElement).toBe(
      screen.getByRole('heading', {level: 2, name: 'Atestados técnicos'}),
    );
    await clicar(bloco.getByRole('button', {name: 'Preencher em Dados gerais'}));
    expect(document.activeElement).toBe(screen.getByRole('heading', {level: 2, name: 'Dados gerais'}));
  });

  it('sem pendência, uma frase diz que não falta nada', async () => {
    mostrar();
    const bloco = within(await screen.findByRole('region', {name: PENDENCIAS_TITULO}));
    expect(await bloco.findByText(/Não falta nada/)).toBeTruthy();
    expect(bloco.queryByRole('button', {name: /^Preencher em /})).toBeNull();
  });

  it('se as pendências não carregam, o formulário continua utilizável', async () => {
    const salvarPerfil = vi.fn(async (dados: DadosPerfil) => perfilDaApi({dados}));
    mostrar({
      salvarPerfil: salvarPerfil as unknown as Fonte['salvarPerfil'],
      pendenciasDoPerfil: async () => {
        throw new ErroFonte('A API respondeu 500', 500);
      },
    });
    const bloco = within(await screen.findByRole('region', {name: PENDENCIAS_TITULO}));
    expect(await bloco.findByText(/Não foi possível carregar/)).toBeTruthy();
    await escrever(await campo(CAPITAL), '2.000.000');
    await clicar(botaoSalvar());
    expect(salvarPerfil).toHaveBeenCalledTimes(1);
  });

  it('mostra quantos dados do perfil já estão preenchidos', async () => {
    mostrar();
    // No perfil de teste faltam a subcontratação e a solvência geral.
    expect(await screen.findByText('13 de 15 dados informados')).toBeTruthy();
  });
});

describe('Perfil da empresa: formulário', () => {
  it('as seções vêm na ordem, com os valores no formato brasileiro', async () => {
    mostrar();
    await campo(CAPITAL);
    const secoes = screen.getAllByRole('heading', {level: 2}).map(h => h.textContent);
    expect(secoes).toEqual([
      PENDENCIAS_TITULO,
      'Dados gerais',
      'Índices contábeis',
      'Atestados técnicos',
      'Qualificações e documentos',
      'Garantia, visita técnica, consórcio e subcontratação',
      'Encaixe',
    ]);
    expect((await campo(CAPITAL)).value).toBe('1.000.000');
    expect((await campo('Patrimônio líquido (R$)')).value).toBe('1.500.000,50');
    expect((await campo('Liquidez geral (LG)')).value).toBe('1,80');
    expect((await campo('Solvência geral (SG)')).value).toBe('');
    expect((await campo('Valor máximo de obra (R$)')).value).toBe('5.000.000');
    expect(naLinha(ATESTADOS, 1, 'Serviço atestado').value).toBe('Rede de água (exemplo)');
    expect(naLinha(ATESTADOS, 1, 'Quantidade').value).toBe('30.000');
    expect(naLinha(BASES, 1, 'Nome').value).toBe('Ponto (exemplo)');
    expect(naLinha(BASES, 1, 'Raio (km)').value).toBe('200');
    expect(screen.getByRole<HTMLInputElement>('checkbox', {name: 'Registro no CREA'}).checked).toBe(true);
    expect(screen.getByRole<HTMLInputElement>('checkbox', {name: 'Registro no CAU'}).checked).toBe(false);
    expect(screen.getByRole<HTMLInputElement>('checkbox', {name: 'Regularidade do FGTS'}).checked).toBe(true);
    const visita = within(screen.getByRole('radiogroup', {name: /Faz visita técnica/}));
    expect(visita.getByRole<HTMLInputElement>('radio', {name: 'Sim'}).checked).toBe(true);
  });

  it('Salvar fica desabilitado sem alteração e liga quando algo muda', async () => {
    mostrar();
    const capital = await campo(CAPITAL);
    expect(desligado(botaoSalvar())).toBe(true);
    await escrever(capital, '1.000.001');
    expect(desligado(botaoSalvar())).toBe(false);
    expect(screen.getByText('Alterações não salvas')).toBeTruthy();
    // De volta ao valor gravado, não há o que salvar.
    await escrever(capital, '1.000.000');
    expect(desligado(botaoSalvar())).toBe(true);
  });

  it('adicionar um atestado e salvar grava o perfil inteiro, com o resto exatamente como veio', async () => {
    const salvarPerfil = vi.fn(async (dados: DadosPerfil) =>
      perfilDaApi({dados, alterado_por: 'bia', recalculo_pendente: true}),
    );
    mostrar({salvarPerfil: salvarPerfil as unknown as Fonte['salvarPerfil']});
    await campo(CAPITAL);
    await clicar(screen.getByRole('button', {name: /^(Add|Adicionar) atestado$/}));
    await escrever(naLinha(ATESTADOS, 2, 'Serviço atestado'), 'Leitura de hidrômetros (exemplo)');
    await escrever(naLinha(ATESTADOS, 2, 'Termos'), 'leitura, leituras');
    await escrever(naLinha(ATESTADOS, 2, 'Quantidade'), '500.000,5');
    await escrever(naLinha(ATESTADOS, 2, 'Unidade'), 'un');
    await escrever(await campo(CAPITAL), '123.456.789.012.345,67');
    await clicar(botaoSalvar());

    const original = dadosDeTeste();
    expect(salvarPerfil).toHaveBeenCalledTimes(1);
    expect(salvarPerfil.mock.calls[0][0]).toEqual({
      ...original,
      capital_social: '123456789012345.67',
      atestados: [
        ...original.atestados,
        {
          descricao: 'Leitura de hidrômetros (exemplo)',
          termos: ['leitura', 'leituras'],
          quantidade: '500000.5',
          unidade: 'un',
        },
      ],
    });
    // Depois de salvar: o aviso do recálculo, quem alterou e nada mais por salvar.
    expect(await screen.findByText('Perfil salvo')).toBeTruthy();
    expect(screen.getByText(/recalculados na próxima análise, às 09:00/)).toBeTruthy();
    expect(screen.getByText(/Última alteração: bia, /)).toBeTruthy();
    expect(desligado(botaoSalvar())).toBe(true);
  });

  it('remover um atestado e trocar uma escolha também vão no perfil inteiro', async () => {
    const salvarPerfil = vi.fn(async (dados: DadosPerfil) => perfilDaApi({dados}));
    mostrar({salvarPerfil: salvarPerfil as unknown as Fonte['salvarPerfil']});
    await campo(CAPITAL);
    await clicar(screen.getByRole('button', {name: /^(Remove|Remover) atestado 1$/}));
    await clicar(screen.getByRole('checkbox', {name: 'Registro no CAU'}));
    const consorcio = within(screen.getByRole('radiogroup', {name: /Depende de consórcio/}));
    await clicar(consorcio.getByRole('radio', {name: 'Sim'}));
    await clicar(botaoSalvar());
    expect(salvarPerfil.mock.calls[0][0]).toEqual({
      ...dadosDeTeste(),
      atestados: [],
      qualificacoes: ['registro_crea', 'registro_cau'],
      depende_de_consorcio: true,
    });
  });

  it('dois toques no mesmo instante mandam uma gravação só', async () => {
    const gravacao = pendente<PerfilDaApi>();
    const salvarPerfil = vi.fn(() => gravacao.promessa);
    mostrar({salvarPerfil});
    await escrever(await campo(CAPITAL), '2.000.000');
    // Os dois cliques chegam antes de a tela redesenhar: quem segura o segundo não é o estado.
    await act(async () => {
      fireEvent.click(botaoSalvar());
      fireEvent.click(botaoSalvar());
    });
    await clicar(botaoSalvar());
    expect(salvarPerfil).toHaveBeenCalledTimes(1);
    await act(async () => gravacao.resolver(perfilDaApi({recalculo_pendente: true})));
    expect(await screen.findByText('Perfil salvo')).toBeTruthy();
  });

  it('enquanto grava, o formulário fica travado; depois volta a aceitar edição', async () => {
    const gravacao = pendente<PerfilDaApi>();
    mostrar({salvarPerfil: () => gravacao.promessa});
    const capital = await campo(CAPITAL);
    await escrever(capital, '2.000.000');
    await clicar(botaoSalvar());
    // Travado de verdade: o campo não aceita digitação (não é só a aparência).
    const fechado = (c: HTMLInputElement) => c.disabled || c.readOnly;
    expect(fechado(await campo(CAPITAL))).toBe(true);
    expect(fechado(naLinha(ATESTADOS, 1, 'Quantidade'))).toBe(true);
    expect(desligado(screen.getByRole('button', {name: /^(Add|Adicionar) atestado$/}))).toBe(true);
    expect(desligado(screen.getByRole('checkbox', {name: 'Registro no CAU'}))).toBe(true);
    expect(
      within(screen.getByRole('radiogroup', {name: /Faz visita técnica/}))
        .getAllByRole<HTMLInputElement>('radio')
        .every(desligado),
    ).toBe(true);
    await act(async () =>
      gravacao.resolver(perfilDaApi({dados: {...dadosDeTeste(), capital_social: '2000000'}})),
    );
    expect(await screen.findByText('Perfil salvo')).toBeTruthy();
    expect(desligado(await campo(CAPITAL))).toBe(false);
    expect((await campo(CAPITAL)).value).toBe('2.000.000');
  });

  it('manda o `alterado_em` do perfil carregado e, na gravação seguinte, o da última resposta', async () => {
    const salvarPerfil = vi.fn(async (dados: DadosPerfil, visto: string | null) =>
      perfilDaApi({dados, alterado_em: visto === null ? null : '2026-11-27T08:00:00-03:00'}),
    );
    mostrar({salvarPerfil: salvarPerfil as unknown as Fonte['salvarPerfil']});
    await escrever(await campo(CAPITAL), '2');
    await clicar(botaoSalvar());
    await screen.findByText('Perfil salvo');
    await escrever(await campo(CAPITAL), '3');
    await clicar(botaoSalvar());
    expect(salvarPerfil.mock.calls.map(chamada => chamada[1])).toEqual([
      '2026-11-26T12:00:00-03:00',
      '2026-11-27T08:00:00-03:00',
    ]);
  });

  it('número mal escrito não chega à API: o erro aparece no campo', async () => {
    const salvarPerfil = vi.fn(async (dados: DadosPerfil) => perfilDaApi({dados}));
    mostrar({salvarPerfil: salvarPerfil as unknown as Fonte['salvarPerfil']});
    const capital = await campo(CAPITAL);
    await escrever(capital, '1234.56');
    await clicar(botaoSalvar());
    expect(salvarPerfil).not.toHaveBeenCalled();
    expect(await screen.findByText(/Use vírgula nos decimais/)).toBeTruthy();
    expect(screen.getByText('O perfil não foi salvo')).toBeTruthy();
    // Corrigido o campo, o erro some e a gravação passa.
    await escrever(capital, '1.234,56');
    expect(screen.queryByText(/Use vírgula nos decimais/)).toBeNull();
    await clicar(botaoSalvar());
    expect(salvarPerfil.mock.calls[0][0]).toMatchObject({capital_social: '1234.56'});
  });
});

describe('Perfil da empresa: recusas da API', () => {
  const recusando = (status: number, detalhe?: string) =>
    vi.fn(async () => {
      throw new ErroFonte(`A API respondeu ${status}`, status, detalhe);
    });

  it('o 422 com campo conhecido mostra o motivo junto do campo', async () => {
    mostrar({salvarPerfil: recusando(422, 'capital_social: tem de ser maior ou igual a 0')});
    const capital = await campo(CAPITAL);
    await escrever(capital, '-1');
    await clicar(botaoSalvar());
    expect(await screen.findByText('Tem de ser maior ou igual a 0.')).toBeTruthy();
    expect(capital.getAttribute('aria-invalid')).toBe('true');
    expect(screen.getByText('O perfil não foi salvo')).toBeTruthy();
    // O que foi digitado continua na tela, por salvar.
    expect(capital.value).toBe('-1');
    expect(desligado(botaoSalvar())).toBe(false);
  });

  it('o 422 de um campo de atestado marca a linha do atestado', async () => {
    mostrar({salvarPerfil: recusando(422, 'atestados.0.quantidade: número inválido')});
    await campo(CAPITAL);
    const quantidade = naLinha(ATESTADOS, 1, 'Quantidade');
    await escrever(quantidade, '7');
    await clicar(botaoSalvar());
    await waitFor(() => expect(quantidade.getAttribute('aria-invalid')).toBe('true'));
    expect(screen.getByText(/Confira o campo marcado/)).toBeTruthy();
  });

  it('o 422 de um campo que a tela não tem vai inteiro para o aviso de erro', async () => {
    mostrar({salvarPerfil: recusando(422, 'aderencia.pesos: peso de critério desconhecido: x')});
    await escrever(await campo(CAPITAL), '2');
    await clicar(botaoSalvar());
    expect(await screen.findByText('O perfil não foi salvo')).toBeTruthy();
    expect(screen.getByText('Aderencia.pesos: peso de critério desconhecido: x.')).toBeTruthy();
  });

  it('falha sem detalhe (rede, 500) mostra a frase genérica e mantém o que foi digitado', async () => {
    mostrar({salvarPerfil: recusando(500)});
    const capital = await campo(CAPITAL);
    await escrever(capital, '2');
    await clicar(botaoSalvar());
    expect(await screen.findByText(/Não foi possível salvar o perfil/)).toBeTruthy();
    expect(capital.value).toBe('2');
  });

  it('o 409 (outra pessoa alterou) avisa, mantém o rascunho e oferece recarregar o perfil', async () => {
    const perfil = vi
      .fn<Fonte['perfil']>()
      .mockResolvedValueOnce(perfilDaApi())
      .mockResolvedValueOnce(
        perfilDaApi({
          dados: {...dadosDeTeste(), capital_social: '777'},
          alterado_por: 'bia',
          alterado_em: '2026-11-27T09:00:00-03:00',
        }),
      );
    mostrar({
      perfil,
      salvarPerfil: recusando(
        409,
        'o perfil foi alterado por outra pessoa; recarregue a página antes de salvar',
      ),
    });
    const capital = await campo(CAPITAL);
    await escrever(capital, '2');
    await clicar(botaoSalvar());
    expect(await screen.findByText('O perfil não foi salvo')).toBeTruthy();
    expect(screen.getByText(/foi alterado por outra pessoa/)).toBeTruthy();
    expect(screen.getByText(/as alterações desta tela serão perdidas/i)).toBeTruthy();
    // Nada é descartado sozinho: o que foi digitado continua na tela.
    expect((await campo(CAPITAL)).value).toBe('2');
    expect(perfil).toHaveBeenCalledTimes(1);

    await clicar(screen.getByRole('button', {name: 'Recarregar o perfil'}));
    await waitFor(async () => expect((await campo(CAPITAL)).value).toBe('777'));
    expect(screen.getByText(/Última alteração: bia, /)).toBeTruthy();
    expect(screen.queryByText('O perfil não foi salvo')).toBeNull();
    expect(desligado(botaoSalvar())).toBe(true);
  });

  it('o 422 de limite numa lista inteira aparece no aviso da lista', async () => {
    mostrar({salvarPerfil: recusando(422, 'atestados: no máximo 100 itens')});
    await escrever(await campo(CAPITAL), '2');
    await clicar(botaoSalvar());
    expect(await screen.findByText('No máximo 100 itens.')).toBeTruthy();
    expect(screen.getByText(/Confira o campo marcado/)).toBeTruthy();
  });

  it('o 403 ao salvar deixa o formulário só de leitura, com a frase que explica', async () => {
    mostrar({
      salvarPerfil: recusando(403, 'você não tem permissão para editar o perfil da empresa'),
    });
    await escrever(await campo(CAPITAL), '2');
    await clicar(botaoSalvar());
    expect(await screen.findByText(/não tem permissão para editar/)).toBeTruthy();
    expect(screen.queryByRole('button', {name: 'Salvar'})).toBeNull();
    expect((await campo(CAPITAL)).readOnly).toBe(true);
  });
});

describe('Perfil da empresa: quem não edita', () => {
  it('com `pode_editar` falso o formulário é só de leitura, sem botão de salvar', async () => {
    mostrar({perfil: async () => perfilDaApi({pode_editar: false})});
    const capital = await campo(CAPITAL);
    expect(capital.readOnly).toBe(true);
    expect(capital.value).toBe('1.000.000');
    expect(screen.getByText(/não tem permissão para editar/)).toBeTruthy();
    expect(screen.queryByRole('button', {name: 'Salvar'})).toBeNull();
    expect(screen.queryByRole('button', {name: /^(Add|Adicionar) atestado$/})).toBeNull();
    expect(screen.queryByRole('button', {name: /^(Remove|Remover) atestado 1$/})).toBeNull();
    // As pendências continuam visíveis para quem só lê.
    expect(screen.getByRole('region', {name: PENDENCIAS_TITULO})).toBeTruthy();
  });
});

describe('Perfil da empresa: perfil vazio', () => {
  it('abre com o formulário em branco, os obrigatórios marcados e as pendências', async () => {
    mostrar({
      perfil: async () => semPerfil(),
      pendenciasDoPerfil: async () => [
        {campo: 'indice_lg', rotulo: 'Liquidez geral (LG)', editais: 4},
      ],
    });
    expect((await campo(CAPITAL)).value).toBe('');
    expect(screen.getByText(/ainda não tem perfil gravado/)).toBeTruthy();
    const garantia = await campo(/^Garantia máxima/);
    expect(garantia.value).toBe('');
    expect(garantia.getAttribute('aria-required')).toBe('true');
    expect((await campo(CAPITAL)).getAttribute('aria-required')).not.toBe('true');
    expect(screen.getByRole('combobox', {name: /^Porte/}).getAttribute('aria-required')).toBe('true');
    for (const grupo of [/Faz visita técnica/, /Depende de consórcio/]) {
      const radios = within(screen.getByRole('radiogroup', {name: grupo})).getAllByRole<HTMLInputElement>('radio');
      expect(radios.some(r => r.checked)).toBe(false);
    }
    expect(screen.getAllByRole<HTMLInputElement>('checkbox').some(c => c.checked)).toBe(false);
    expect(screen.getByText('0 de 15 dados informados')).toBeTruthy();
    const bloco = within(screen.getByRole('region', {name: PENDENCIAS_TITULO}));
    expect(await bloco.findByText('4 editais')).toBeTruthy();
    expect(bloco.getByRole('button', {name: 'Preencher em Índices contábeis'})).toBeTruthy();
    // Ninguém alterou ainda: o rodapé não inventa autor.
    expect(screen.queryByText(/Última alteração/)).toBeNull();
  });

  it('sem `alterado_em` na leitura (ninguém gravou ainda), a gravação vai sem ele', async () => {
    const salvarPerfil = vi.fn(async (dados: DadosPerfil, visto: string | null) =>
      perfilDaApi({dados, alterado_em: visto}),
    );
    mostrar({
      perfil: async () => perfilDaApi({alterado_por: null, alterado_em: null}),
      salvarPerfil: salvarPerfil as unknown as Fonte['salvarPerfil'],
    });
    await escrever(await campo(CAPITAL), '10');
    await clicar(botaoSalvar());
    expect(salvarPerfil).toHaveBeenCalledTimes(1);
    expect(salvarPerfil.mock.calls[0][1]).toBeNull();
  });

  it('salvar sem os obrigatórios aponta cada um e não chama a API', async () => {
    const salvarPerfil = vi.fn(async (dados: DadosPerfil) => perfilDaApi({dados}));
    mostrar({
      perfil: async () => semPerfil(),
      salvarPerfil: salvarPerfil as unknown as Fonte['salvarPerfil'],
    });
    await escrever(await campo(CAPITAL), '10');
    await clicar(botaoSalvar());
    expect(salvarPerfil).not.toHaveBeenCalled();
    // Porte, garantia, visita técnica e consórcio (um campo pode repetir a frase para o leitor de tela).
    expect(await screen.findByText(/Confira os 4 campos marcados/)).toBeTruthy();
    expect(screen.getAllByText('Campo obrigatório.').length).toBeGreaterThanOrEqual(4);
    expect((await campo(/^Garantia máxima/)).getAttribute('aria-invalid')).toBe('true');
    expect((await campo(CAPITAL)).getAttribute('aria-invalid')).not.toBe('true');
  });
});

describe('Perfil da empresa: avisos e saída', () => {
  it('com recálculo pendente na leitura, avisa que os vereditos mudam na próxima análise', async () => {
    mostrar({perfil: async () => perfilDaApi({recalculo_pendente: true})});
    await campo(CAPITAL);
    expect(screen.getByText(/recalculados na próxima análise, às 09:00/)).toBeTruthy();
    expect(screen.queryByText('Perfil salvo')).toBeNull();
  });

  it('sem recálculo pendente não há aviso', async () => {
    mostrar();
    await campo(CAPITAL);
    expect(screen.queryByText(/recalculados na próxima análise/)).toBeNull();
  });

  it('fechar ou recarregar a página com alteração não salva pede confirmação', async () => {
    mostrar();
    const capital = await campo(CAPITAL);
    const sair = () => {
      const evento = new Event('beforeunload', {cancelable: true});
      window.dispatchEvent(evento);
      return evento.defaultPrevented;
    };
    expect(sair()).toBe(false);
    await escrever(capital, '3');
    expect(sair()).toBe(true);
    await escrever(capital, '1.000.000');
    expect(sair()).toBe(false);
  });

  it('o rodapé diz quem alterou por último e quando, e o histórico lista as alterações', async () => {
    const historicoDoPerfil = vi.fn(async () => [
      {por: 'ana', em: '2026-11-26T12:00:00-03:00'},
      {por: 'importado do arquivo', em: '2026-11-20T09:00:00-03:00'},
    ]);
    mostrar({historicoDoPerfil});
    expect(await screen.findByText('Última alteração: ana, 26/11/2026 12:00')).toBeTruthy();
    // O histórico só é lido quando alguém pede.
    expect(historicoDoPerfil).not.toHaveBeenCalled();
    await clicar(screen.getByRole('button', {name: 'Histórico'}));
    expect(await screen.findByText('importado do arquivo')).toBeTruthy();
    expect(screen.getByText('20/11/2026 09:00')).toBeTruthy();
    expect(historicoDoPerfil).toHaveBeenCalledTimes(1);
  });

  it('se o perfil não carrega, oferece tentar de novo', async () => {
    let falhar = true;
    mostrar({
      perfil: async () => {
        if (falhar) throw new ErroFonte('A API respondeu 500', 500);
        return perfilDaApi();
      },
    });
    expect(await screen.findByText('Não foi possível carregar o perfil da empresa')).toBeTruthy();
    falhar = false;
    await clicar(screen.getByRole('button', {name: 'Tentar de novo'}));
    expect((await campo(CAPITAL)).value).toBe('1.000.000');
  });
});
