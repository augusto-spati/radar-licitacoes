// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import type {Fonte} from '../dados/fonte';
import {edital, fixarRelogio, fonteFalsa, renderizar} from '../testes/apoio';
import {Lista} from './Lista';

// 26/11/2026 12:00 em Brasília.
const AGORA = new Date('2026-11-26T12:00:00-03:00');

fixarRelogio(AGORA);

const recente = '2026-11-26T09:00:00-03:00';
const ORDEM = ['prazo', 'aderencia', 'valor', 'local'];
const cartoes = () => screen.getAllByRole('link', {name: /^Abrir edital/});
const endereco = () => screen.getByRole('status', {name: 'endereço'}).textContent;

describe('Lista', () => {
  it('lista_mostra_cartoes_ordenados', async () => {
    const primeiro = edital({
      objeto: 'Rede de esgoto',
      data_encerramento_proposta: '2026-11-27T08:00:00',
      linhas: ['redes', 'perdas'],
    });
    const segundo = edital({
      fonte: 'compesa',
      id_publico: 'compesa~2026LC213CEL-1',
      modalidade_nome: 'Pregão - Eletrônico',
      objeto: 'Controle de perdas',
      municipio: null,
      uf: null,
      valor_estimado: null,
      modalidade_id: 6,
      data_encerramento_proposta: '2026-12-10T08:00:00',
      linhas: [],
    });
    renderizar(<Lista />, {
      fonte: fonteFalsa({listar: async () => ({atualizado_em: recente, perfil_exemplo: false, editais: [primeiro, segundo]})}),
    });

    expect(await screen.findByText('Rede de esgoto')).toBeTruthy();
    const [a, b] = cartoes();
    expect(cartoes()).toHaveLength(2);
    // A ordem é a da fonte (encerramento crescente), na tela de cima para baixo.
    expect(a.getAttribute('aria-label')).toContain('Rede de esgoto');
    expect(b.getAttribute('aria-label')).toContain('Controle de perdas');
    // O id tem barra: vai num segmento só, codificado.
    expect(a.getAttribute('href')).toBe('/edital/pncp~13127340000120-1-000036%2F2025');
    expect(b.getAttribute('href')).toBe('/edital/compesa~2026LC213CEL-1');

    expect(screen.getByText('encerra amanhã · 27/11')).toBeTruthy();
    expect(screen.getByText('encerra em 14 dias · 10/12')).toBeTruthy();
    expect(screen.getByText('Holambra/SP')).toBeTruthy();
    expect(screen.getByText('Concorrência - Eletrônica')).toBeTruthy();
    expect(screen.getByText('Pregão - Eletrônico')).toBeTruthy();
    // O selo diz de que fonte é cada edital.
    expect(within(a.parentElement as HTMLElement).getByText('PNCP')).toBeTruthy();
    expect(within(b.parentElement as HTMLElement).getByText('Compesa')).toBeTruthy();
    expect(screen.getByText('R$ 845 mil')).toBeTruthy();
    // Tokens das linhas dentro do cartão (os filtros também dizem Redes/Perdas).
    const cartaoA = within(a.parentElement as HTMLElement);
    expect(cartaoA.getByText('Redes')).toBeTruthy();
    expect(cartaoA.getByText('Perdas')).toBeTruthy();
    // Sem município, UF e valor: travessão, sem quebrar.
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText(/desatualizad/)).toBeNull();
  });

  it('lê os filtros da URL, repassa à fonte e leva a consulta ao detalhe', async () => {
    const listar = vi.fn<Fonte['listar']>(async () => ({atualizado_em: recente, perfil_exemplo: false, editais: [edital()]}));
    renderizar(<Lista />, {fonte: fonteFalsa({listar}), endereco: '/editais?linha=redes&uf=SP&uf=PR', padrao: '/editais'});

    await screen.findByText('Execução de rede de esgoto no bairro Centro');
    expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, linha: 'redes', ufs: ['SP', 'PR']});
    expect(cartoes()[0].getAttribute('href')).toBe(
      '/edital/pncp~13127340000120-1-000036%2F2025?linha=redes&uf=SP&uf=PR',
    );
  });

  it('ignora linha e UF da URL que não estão no contrato da API', async () => {
    // A API responderia 422; a lista mostra o que é válido em vez de dar erro.
    const listar = vi.fn<Fonte['listar']>(async () => ({atualizado_em: recente, perfil_exemplo: false, editais: [edital()]}));
    renderizar(<Lista />, {fonte: fonteFalsa({listar}), endereco: '/editais?linha=inexistente&uf=BA&uf=SP', padrao: '/editais'});

    await screen.findByText('Execução de rede de esgoto no bairro Centro');
    expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, ufs: ['SP']});
  });

  it('trocar a linha atualiza a URL e recarrega', async () => {
    const listar = vi.fn<Fonte['listar']>(async () => ({atualizado_em: recente, perfil_exemplo: false, editais: [edital()]}));
    renderizar(<Lista />, {fonte: fonteFalsa({listar}), endereco: '/editais?uf=SP', padrao: '/editais'});
    await screen.findByText('Execução de rede de esgoto no bairro Centro');

    const grupo = screen.getByRole('group', {name: 'Linha de serviço'});
    fireEvent.click(within(grupo).getByRole('button', {name: 'Perdas'}));

    await vi.waitFor(() => expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, linha: 'perdas', ufs: ['SP']}));
    expect(endereco()).toBe('/editais?uf=SP&linha=perdas');

    fireEvent.click(within(grupo).getByRole('button', {name: 'Todas'}));
    await vi.waitFor(() => expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, ufs: ['SP']}));
    expect(endereco()).toBe('/editais?uf=SP');
  });

  it('trocar a prioridade recarrega sem esqueleto; trocar filtro mostra o esqueleto', async () => {
    const pendentes: (() => void)[] = [];
    const listar = vi.fn<Fonte['listar']>(async () => {
      if (listar.mock.calls.length > 1) await new Promise<void>(ok => pendentes.push(ok));
      return {atualizado_em: recente, perfil_exemplo: false, editais: [edital()]};
    });
    renderizar(<Lista />, {fonte: fonteFalsa({listar}), endereco: '/editais', padrao: '/editais'});
    const [cartao] = await screen.findAllByRole('link', {name: /^Abrir edital/});
    fireEvent.click(screen.getByRole('button', {name: 'Pôr Local em primeiro'}));
    await vi.waitFor(() => expect(listar).toHaveBeenCalledTimes(2));
    expect(cartao!.isConnected).toBe(true);
    expect(cartao!.closest('[aria-busy]')?.getAttribute('aria-busy')).toBe('true');
    expect(screen.queryByLabelText('Carregando editais')).toBeNull();
    await act(async () => pendentes.shift()!());
    fireEvent.click(screen.getByRole('button', {name: /Redes/}));
    expect(await screen.findByLabelText('Carregando editais')).toBeTruthy();
    await act(async () => pendentes.shift()!());
  });

  it('lista_mostra_data_a_confirmar_no_adiado_sem_data', async () => {
    const adiado = edital({
      fonte: 'dae_jundiai',
      id_publico: 'dae_jundiai~MDF-2026/00017',
      data_encerramento_proposta: null,
      prazo_a_confirmar: true,
    });
    renderizar(<Lista />, {
      fonte: fonteFalsa({listar: async () => ({atualizado_em: recente, perfil_exemplo: false, editais: [adiado]})}),
    });
    expect(await screen.findByText('data a confirmar')).toBeTruthy();
  });

  it('lista_vazia_mostra_estado_vazio', async () => {
    renderizar(<Lista />, {
      fonte: fonteFalsa({listar: async () => ({atualizado_em: recente, perfil_exemplo: false, editais: []})}),
    });
    expect(await screen.findByText('Nenhum edital aberto com esses filtros')).toBeTruthy();
  });

  it('mostra o esqueleto enquanto carrega', () => {
    renderizar(<Lista />, {fonte: fonteFalsa({listar: () => new Promise(() => {})})});
    expect(screen.getByLabelText('Carregando editais')).toBeTruthy();
  });

  it('lista_erro_mostra_tentar_de_novo_e_recarrega', async () => {
    const listar = vi
      .fn()
      .mockRejectedValueOnce(new Error('A API respondeu 500'))
      .mockResolvedValueOnce({atualizado_em: recente, perfil_exemplo: false, editais: [edital()]});
    renderizar(<Lista />, {fonte: fonteFalsa({listar})});

    expect(await screen.findByText('Não foi possível carregar os editais')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Tentar de novo'}));

    expect(await screen.findByText('Execução de rede de esgoto no bairro Centro')).toBeTruthy();
    expect(listar).toHaveBeenCalledTimes(2);
    expect(screen.queryByText('Não foi possível carregar os editais')).toBeNull();
  });

  it('lista_desatualizada_mostra_aviso', async () => {
    renderizar(<Lista />, {
      fonte: fonteFalsa({listar: async () => ({atualizado_em: null, perfil_exemplo: false, editais: [edital()]})}),
    });
    expect(await screen.findByText('Os dados podem estar desatualizados')).toBeTruthy();
    expect(screen.getByText('Nenhuma coleta foi concluída ainda.')).toBeTruthy();
  });

  it('aviso de desatualizado diz quando foi a última coleta', async () => {
    renderizar(<Lista />, {
      fonte: fonteFalsa({
        listar: async () => ({atualizado_em: '2026-11-24T08:30:00-03:00', perfil_exemplo: false, editais: [edital()]}),
      }),
    });
    expect(await screen.findByText('Última atualização em 24/11/2026 08:30.')).toBeTruthy();
  });

  it('lista_mostra_selo_de_aderencia_so_com_perfil_real', async () => {
    const editais = [
      edital({id_publico: 'pncp~a', objeto: 'Apto', veredito: 'apto'}),
      edital({id_publico: 'pncp~i', objeto: 'Inapto', veredito: 'inapto'}),
      edital({id_publico: 'pncp~v', objeto: 'Verificar', veredito: 'verificar'}),
      edital({id_publico: 'pncp~s', objeto: 'Sem análise'}),
    ];
    const comPerfil = (perfil_exemplo: boolean) =>
      fonteFalsa({listar: async () => ({atualizado_em: recente, perfil_exemplo, editais})});

    renderizar(<Lista />, {fonte: comPerfil(false)});
    expect(await screen.findByText('apto')).toBeTruthy();
    expect(screen.getByText('inapto')).toBeTruthy();
    expect(screen.getByText('verificar')).toBeTruthy();
    expect(screen.getByText('sem análise · conferir edital')).toBeTruthy();
    cleanup();

    renderizar(<Lista />, {fonte: comPerfil(true)});
    await screen.findByText('Inapto');
    expect(screen.queryByText(/^(apto|inapto|verificar|sem análise)/)).toBeNull();
  });

  const umEdital = () =>
    vi.fn<Fonte['listar']>(async () => ({
      atualizado_em: recente,
      perfil_exemplo: false,
      editais: [edital()],
    }));

  it('lista_le_recorte_da_url_e_mostra_o_que_esta_filtrando', async () => {
    const listar = umEdital();
    renderizar(<Lista />, {
      fonte: fonteFalsa({listar}),
      endereco: '/editais?encerra_em_dias=20&novos=true',
      padrao: '/editais',
    });

    await screen.findByText('Execução de rede de esgoto no bairro Centro');
    expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, ufs: [], encerraEmDias: 20, novos: true});
    expect(screen.getByText('Só os que encerram em até 20 dias · só os novos')).toBeTruthy();
    expect(cartoes()[0].getAttribute('href')).toContain('?encerra_em_dias=20&novos=true');
  });

  it('lista_mostra_a_aderencia_filtrada', async () => {
    const listar = umEdital();
    renderizar(<Lista />, {
      fonte: fonteFalsa({listar}),
      endereco: '/editais?veredito=apto&veredito=verificar&veredito=sem_analise',
      padrao: '/editais',
    });

    await screen.findByText('Execução de rede de esgoto no bairro Centro');
    expect(listar).toHaveBeenLastCalledWith({
      ordem: ORDEM,
      ufs: [],
      vereditos: ['apto', 'verificar', 'sem_analise'],
    });
    expect(screen.getByText('aderência: apto, verificar, sem análise')).toBeTruthy();
  });

  it('lista_mostrar_todos_limpa_o_recorte_e_mantem_linha', async () => {
    const listar = umEdital();
    renderizar(<Lista />, {
      fonte: fonteFalsa({listar}),
      endereco: '/editais?linha=redes&encerra_em_dias=20&novos=true&veredito=apto',
      padrao: '/editais',
    });
    await screen.findByText('Execução de rede de esgoto no bairro Centro');

    fireEvent.click(screen.getByRole('button', {name: 'Mostrar todos'}));

    await vi.waitFor(() => expect(endereco()).toBe('/editais?linha=redes'));
    expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, linha: 'redes', ufs: []});
    expect(screen.queryByRole('button', {name: 'Mostrar todos'})).toBeNull();
  });

  it('lista_ignora_recorte_invalido_na_url', async () => {
    const listar = umEdital();
    renderizar(<Lista />, {
      fonte: fonteFalsa({listar}),
      endereco: '/editais?encerra_em_dias=abc&veredito=talvez&novos=sim',
      padrao: '/editais',
    });

    await screen.findByText('Execução de rede de esgoto no bairro Centro');
    expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, ufs: []});
    expect(screen.queryByRole('button', {name: 'Mostrar todos'})).toBeNull();
  });

  it('lista_ignora_dias_fora_de_0_a_365', async () => {
    const listar = umEdital();
    renderizar(<Lista />, {
      fonte: fonteFalsa({listar}),
      endereco: '/editais?encerra_em_dias=366',
      padrao: '/editais',
    });

    await screen.findByText('Execução de rede de esgoto no bairro Centro');
    expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, ufs: []});
  });

  const OBJETO = 'Execução de rede de esgoto no bairro Centro';
  const abrirNa = (consulta: string, listar = umEdital(), parcial: Partial<Fonte> = {}) => {
    renderizar(<Lista />, {
      fonte: fonteFalsa({listar, ...parcial}),
      endereco: `/editais${consulta}`,
      padrao: '/editais',
    });
    return listar;
  };
  const mostrarNaoVamos = () => screen.getByRole('button', {name: 'Mostrar os que não vamos'});

  it('lista_le_triagem_e_nao_vamos_da_url', async () => {
    const listar = abrirNa('?triagem=sem&nao_vamos=true');
    await screen.findByText(OBJETO);
    expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, ufs: [], triagens: ['sem'], naoVamos: true});
    expect(screen.getByText('triagem: sem triagem')).toBeTruthy();
    expect(mostrarNaoVamos().getAttribute('aria-pressed')).toBe('true');
    cleanup();

    abrirNa('?triagem=participar&triagem=avaliando');
    expect(await screen.findByText('triagem: vamos participar, avaliando')).toBeTruthy();
    expect(mostrarNaoVamos().getAttribute('aria-pressed')).toBe('false');
  });

  it('lista_mostrar_os_que_nao_vamos_liga_o_parametro', async () => {
    const listar = abrirNa('?uf=SP');
    await screen.findByText(OBJETO);

    fireEvent.click(mostrarNaoVamos());
    await vi.waitFor(() => expect(endereco()).toBe('/editais?uf=SP&nao_vamos=true'));
    expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, ufs: ['SP'], naoVamos: true});

    fireEvent.click(mostrarNaoVamos());
    await vi.waitFor(() => expect(endereco()).toBe('/editais?uf=SP'));
  });

  it('lista_ignora_triagem_invalida_na_url', async () => {
    const listar = abrirNa('?triagem=talvez&nao_vamos=sim');
    await screen.findByText(OBJETO);
    expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, ufs: []});
    expect(screen.queryByRole('button', {name: 'Mostrar todos'})).toBeNull();
  });

  it('lista_mostrar_todos_tira_triagem_e_mantem_nao_vamos', async () => {
    const listar = abrirNa('?triagem=avaliando&nao_vamos=true');
    await screen.findByText(OBJETO);

    fireEvent.click(screen.getByRole('button', {name: 'Mostrar todos'}));

    await vi.waitFor(() => expect(endereco()).toBe('/editais?nao_vamos=true'));
    expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, ufs: [], naoVamos: true});
  });

  it('lista_nao_vamos_some_na_hora_e_fica_com_o_parametro', async () => {
    abrirNa('');
    await screen.findByText(OBJETO);
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Não vamos'})));
    expect(screen.queryByText(OBJETO)).toBeNull();
    cleanup();

    abrirNa('?nao_vamos=true');
    await screen.findByText(OBJETO);
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Não vamos'})));
    expect(screen.getByText(OBJETO)).toBeTruthy();
  });

  it('lista_manda_a_ordem_junto_com_os_filtros', async () => {
    const listar = abrirNa('?uf=SP');
    await screen.findByText(OBJETO);
    expect(listar).toHaveBeenLastCalledWith({ordem: ORDEM, ufs: ['SP']});
    expect(screen.getByRole('button', {name: 'Pôr Valor em primeiro'})).toBeTruthy();
  });

  it('lista_ordem_nao_entra_na_url', async () => {
    const listar = abrirNa('?uf=SP');
    await screen.findByText(OBJETO);
    fireEvent.click(screen.getByRole('button', {name: 'Pôr Valor em primeiro'}));
    await vi.waitFor(() =>
      expect(listar).toHaveBeenLastCalledWith({
        ordem: ['valor', 'prazo', 'aderencia', 'local'],
        ufs: ['SP'],
      }),
    );
    expect(endereco()).toBe('/editais?uf=SP');
    expect(endereco()).not.toContain('ordem');
  });
});

describe('Lista: visão em tabela', () => {
  const tres = [
    edital({
      id_publico: 'pncp~a',
      objeto: 'Rede de esgoto no Centro',
      orgao_nome: 'SAAE Beta',
      valor_estimado: '845000',
      data_encerramento_proposta: '2026-11-27T08:00:00',
      veredito: 'verificar',
      motivo_verificar: 'visita_tecnica',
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
  const abrir = (busca: string) => {
    const listar = vi.fn<Fonte['listar']>(async () => ({
      atualizado_em: recente,
      perfil_exemplo: false,
      editais: tres,
    }));
    renderizar(<Lista />, {fonte: fonteFalsa({listar}), endereco: `/editais${busca}`, padrao: '/editais'});
    return listar;
  };
  const objetos = () =>
    screen
      .getAllByRole('row')
      .slice(1)
      .map(l => within(l).getByRole('link').textContent);
  const cabecalho = (nome: string) =>
    screen.getAllByRole('columnheader').find(c => c.textContent?.startsWith(nome))!;

  it('o padrão continua cartões; ?visao=tabela mostra a tabela com as colunas', async () => {
    abrir('');
    await screen.findByText('Rede de esgoto no Centro');
    expect(screen.queryByRole('table')).toBeNull();
    expect(cartoes()).toHaveLength(3);
    cleanup();

    abrir('?visao=tabela');
    await screen.findByRole('table');
    expect(screen.queryAllByRole('link', {name: /^Abrir edital/})).toHaveLength(0);
    expect(screen.getAllByRole('columnheader').map(c => c.textContent)).toEqual([
      expect.stringContaining('Prior.'),
      expect.stringContaining('Prazo'),
      expect.stringContaining('Órgão/UF'),
      'Objeto',
      expect.stringContaining('Fonte'),
      expect.stringContaining('Modalidade'),
      expect.stringContaining('Valor estimado'),
      expect.stringContaining('Aderência'),
      expect.stringContaining('Triagem'),
    ]);
    const [, primeira] = screen.getAllByRole('row');
    const celulas = within(primeira!);
    expect(celulas.getByText('encerra amanhã · 27/11')).toBeTruthy();
    expect(celulas.getByText('SAAE Beta')).toBeTruthy();
    expect(celulas.getByText('Holambra/SP')).toBeTruthy();
    expect(celulas.getByText('R$ 845 mil')).toBeTruthy();
    expect(celulas.getByText('verificar: Visita técnica')).toBeTruthy();
    expect(celulas.getByText('sem triagem')).toBeTruthy();
    // O objeto é o link para o detalhe, e a consulta (com a visão) vai junto para o "Voltar".
    expect(celulas.getByRole('link').getAttribute('href')).toBe('/edital/pncp~a?visao=tabela');
    expect(objetos()).toEqual(['Rede de esgoto no Centro', 'Controle de perdas; "lote 2"', 'Hidrometria']);
    expect(screen.getByText(/reordena só os 3 editais carregados/)).toBeTruthy();
  });

  it('alternar a visão muda a URL sem recarregar a lista', async () => {
    const listar = abrir('?uf=SP');
    await screen.findByText('Rede de esgoto no Centro');
    const botao = screen.getByRole('button', {name: 'Ver em tabela'});
    expect(botao.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(botao);
    await screen.findByRole('table');
    expect(endereco()).toBe('/editais?uf=SP&visao=tabela');
    expect(botao.getAttribute('aria-pressed')).toBe('true');

    fireEvent.click(botao);
    await vi.waitFor(() => expect(screen.queryByRole('table')).toBeNull());
    expect(endereco()).toBe('/editais?uf=SP');
    expect(listar).toHaveBeenCalledTimes(1);
  });

  it('ordenar pelo cabeçalho reordena só o carregado, com aria-sort e nulo no fim', async () => {
    const listar = abrir('?visao=tabela');
    await screen.findByRole('table');
    expect(screen.getByRole('table', {name: 'Editais abertos'})).toBeTruthy();
    const valor = () => cabecalho('Valor estimado');
    fireEvent.click(within(valor()).getByRole('button'));
    expect(valor().getAttribute('aria-sort')).toBe('ascending');
    // A ordenação vai para a URL (sobrevive ao "Voltar"), sem recarregar.
    expect(endereco()).toBe('/editais?visao=tabela&ordenar=valor&sentido=asc');
    expect(objetos()).toEqual(['Rede de esgoto no Centro', 'Hidrometria', 'Controle de perdas; "lote 2"']);
    fireEvent.click(within(valor()).getByRole('button'));
    expect(valor().getAttribute('aria-sort')).toBe('descending');
    expect(objetos()).toEqual(['Hidrometria', 'Rede de esgoto no Centro', 'Controle de perdas; "lote 2"']);

    fireEvent.click(within(cabecalho('Órgão/UF')).getByRole('button'));
    expect(objetos()).toEqual(['Controle de perdas; "lote 2"', 'Hidrometria', 'Rede de esgoto no Centro']);
    fireEvent.click(within(cabecalho('Aderência')).getByRole('button'));
    expect(objetos()).toEqual(['Controle de perdas; "lote 2"', 'Rede de esgoto no Centro', 'Hidrometria']);
    // A prioridade continua a do servidor: ordenar não pede nada à API.
    expect(listar).toHaveBeenCalledTimes(1);
  });

  it('a ordenação vem da URL e o link do detalhe a leva junto; coluna desconhecida é ignorada', async () => {
    abrir('?visao=tabela&ordenar=valor&sentido=desc');
    await screen.findByRole('table');
    expect(cabecalho('Valor estimado').getAttribute('aria-sort')).toBe('descending');
    expect(objetos()).toEqual(['Hidrometria', 'Rede de esgoto no Centro', 'Controle de perdas; "lote 2"']);
    expect(screen.getAllByRole('link')[0]!.getAttribute('href')).toBe(
      '/edital/pncp~c?visao=tabela&ordenar=valor&sentido=desc',
    );
    cleanup();

    abrir('?visao=tabela&ordenar=inexistente&sentido=desc');
    await screen.findByRole('table');
    expect(objetos()).toEqual(['Rede de esgoto no Centro', 'Controle de perdas; "lote 2"', 'Hidrometria']);
  });

  it('exportar CSV baixa o que está na tela: ";", BOM e na ordem da tabela', async () => {
    const criar = vi.fn<(blob: Blob) => string>(() => 'blob:editais');
    const soltar = vi.fn();
    const clique = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    Object.assign(URL, {createObjectURL: criar, revokeObjectURL: soltar});
    abrir('?visao=tabela');
    await screen.findByRole('table');
    fireEvent.click(within(cabecalho('Prazo')).getByRole('button'));
    fireEvent.click(within(cabecalho('Prazo')).getByRole('button'));
    fireEvent.click(screen.getByRole('button', {name: 'Exportar CSV'}));

    expect(clique).toHaveBeenCalledTimes(1);
    await vi.waitFor(() => expect(soltar).toHaveBeenCalledWith('blob:editais'));
    const bytes = new Uint8Array(await criar.mock.calls[0]![0].arrayBuffer());
    // BOM UTF-8 (EF BB BF) na frente, para o Excel ler os acentos.
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    const linhas = new TextDecoder().decode(bytes).split('\r\n');
    expect(linhas[0]).toBe(
      'Prioridade;Encerramento;Dias restantes;Órgão;Município/UF;Origem do município;Objeto;' +
        'Fonte;Modalidade;' +
        'Valor estimado (R$);Origem do valor;Aderência;Triagem;Id',
    );
    // Prazo decrescente: 10/12, 01/12, 27/11. Aspas e ";" do objeto vão entre aspas.
    expect(linhas[1]).toBe(
      '2;10/12/2026 08:00;14;Compesa Alfa;—/PE;;"Controle de perdas; ""lote 2""";Compesa;' +
        'Pregão - Eletrônico;;;apto;sem triagem;compesa~b',
    );
    expect(linhas[2]!.startsWith('3;01/12/2026 08:00;5;DAE Gama;')).toBe(true);
    expect(linhas[2]).toContain(';1500000,00;fonte;sem análise · conferir edital;');
    expect(linhas[3]).toContain(';845000,00;fonte;verificar: Visita técnica;');
    expect(linhas).toHaveLength(5);
    expect(linhas[4]).toBe('');
    clique.mockRestore();
  });

  it('o CSV neutraliza fórmula no texto e diz prazo a confirmar, sigiloso e valor e município a conferir', async () => {
    const criar = vi.fn<(blob: Blob) => string>(() => 'blob:editais');
    const clique = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    Object.assign(URL, {createObjectURL: criar, revokeObjectURL: vi.fn()});
    const listar = vi.fn<Fonte['listar']>(async () => ({
      atualizado_em: recente,
      perfil_exemplo: false,
      editais: [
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
      ],
    }));
    renderizar(<Lista />, {fonte: fonteFalsa({listar}), endereco: '/editais?visao=tabela', padrao: '/editais'});
    await screen.findByRole('table');
    fireEvent.click(screen.getByRole('button', {name: 'Exportar CSV'}));

    const texto = await criar.mock.calls[0]![0].text();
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
});

describe('Lista: valor e município lidos pela IA', () => {
  const lidoPelaIa = () =>
    fonteFalsa({
      listar: vi.fn<Fonte['listar']>(async () => ({
        atualizado_em: recente,
        perfil_exemplo: false,
        editais: [
          edital({
            id_publico: 'sanepar~ia',
            municipio: 'Curitiba',
            municipio_do_edital: true,
            valor_do_edital: true,
          }),
          edital({id_publico: 'pncp~fonte'}),
        ],
      })),
    });

  it('a célula da tabela marca valor e local a conferir só no edital lido pela IA', async () => {
    renderizar(<Lista />, {fonte: lidoPelaIa(), endereco: '/editais?visao=tabela', padrao: '/editais'});
    await screen.findByRole('table');
    expect(screen.getAllByText('valor a conferir')).toHaveLength(1);
    expect(screen.getAllByText('local a conferir')).toHaveLength(1);
    cleanup();
  });

  it('o cartão marca valor e local a conferir só no edital lido pela IA', async () => {
    renderizar(<Lista />, {fonte: lidoPelaIa(), endereco: '/editais', padrao: '/editais'});
    expect(await screen.findAllByRole('link', {name: /^Abrir edital/})).toHaveLength(2);
    expect(screen.getAllByText('valor a conferir')).toHaveLength(1);
    expect(screen.getAllByText('local a conferir')).toHaveLength(1);
    cleanup();
  });
});
