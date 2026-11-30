// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {Text} from '@astryxdesign/core/Text';
import type {Fonte} from '../dados/fonte';
import {ErroFonte} from '../dados/fonteApi';
import type {Painel as DadosPainel, TalvezInteresse, Triagem} from '../dados/tipos';
import {edital, fixarRelogio, fonteFalsa, renderizar} from '../testes/apoio';
import {Painel} from './Painel';

// 26/11/2026 12:00 em Brasília.
const AGORA = new Date('2026-11-26T12:00:00-03:00');

fixarRelogio(AGORA);

const DECIDIR_REAL =
  '/editais?encerra_em_dias=20&triagem=sem&veredito=apto&veredito=verificar&veredito=sem_analise';

const proximo = edital({
  id_publico: 'pncp~1',
  objeto: 'Rede de esgoto no Centro',
  data_encerramento_proposta: '2026-12-05T08:00:00',
  primeiro_visto_em: '2026-11-25T10:00:00-03:00',
  veredito: 'verificar',
  motivo_verificar: 'atestados',
});
const distante = edital({
  id_publico: 'sanepar~2',
  fonte: 'sanepar',
  objeto: 'Controle de perdas em Curitiba',
  data_encerramento_proposta: '2027-01-20T08:00:00',
});

function trintaEditais() {
  return Array.from({length: 30}, (_, i) =>
    edital({id_publico: `pncp~${i}`, objeto: `Edital ${i}`}),
  );
}

function painel(parcial: Partial<DadosPainel> = {}): DadosPainel {
  return {
    atualizado_em: '2026-11-26T09:00:00-03:00',
    perfil_exemplo: false,
    coleta: [],
    contadores: {abertos: 5, decidir: 3, novos: 1, reta_final: 0},
    secoes: [
      {chave: 'decidir', total: 1, editais: [proximo]},
      {chave: 'mais_adiante', total: 1, editais: [distante]},
    ],
    ...parcial,
  };
}

const mostrar = (dados: DadosPainel, endereco = '/') =>
  renderizar(<Painel />, {
    fonte: fonteFalsa({painel: async () => dados}),
    endereco,
  });

const hrefDe = (nome: string) => screen.getByRole('link', {name: nome}).getAttribute('href');

describe('Painel', () => {
  it('painel_mostra_contadores_com_links_para_a_lista', async () => {
    mostrar(painel());
    expect(await screen.findByRole('heading', {level: 1, name: 'Painel'})).toBeTruthy();
    expect(await screen.findByRole('link', {name: '3 para decidir'})).toBeTruthy();
    expect(hrefDe('3 para decidir')).toBe(DECIDIR_REAL);
    expect(hrefDe('1 novos')).toBe('/editais?novos=true&triagem=sem');
    expect(hrefDe('5 abertos ao todo')).toBe('/editais');
    expect(hrefDe('Avisos dos diários oficiais')).toBe('/diarios');
    expect(screen.queryByText('Aderência indisponível: perfil não carregado.')).toBeNull();
    // Cartão sem a consulta do painel: o detalhe não herda filtros.
    expect(
      screen
        .getByRole('link', {name: 'Abrir edital: Rede de esgoto no Centro'})
        .getAttribute('href'),
    ).toBe('/edital/pncp~1');
  });

  it('painel_secao_vazia_vira_uma_linha', async () => {
    mostrar(
      painel({
        secoes: [
          {chave: 'decidir', total: 0, editais: []},
          {chave: 'mais_adiante', total: 0, editais: []},
        ],
      }),
    );
    expect(await screen.findByText('Nada para decidir agora.')).toBeTruthy();
    expect(screen.queryAllByRole('link', {name: /^Abrir edital/})).toHaveLength(0);
  });

  it('painel_selos_novo_e_verificar_com_motivo', async () => {
    mostrar(painel());
    const cartao = await screen.findByRole('link', {
      name: 'Abrir edital: Rede de esgoto no Centro',
    });
    const dentro = within(cartao.parentElement as HTMLElement);
    expect(dentro.getByText('novo')).toBeTruthy();
    expect(dentro.getByText('verificar: Atestado técnico')).toBeTruthy();
  });

  it('painel_perfil_de_exemplo_esconde_aderencia', async () => {
    mostrar(painel({perfil_exemplo: true}));
    expect(await screen.findByText('Aderência indisponível: perfil não carregado.')).toBeTruthy();
    expect(screen.queryByText(/^verificar/)).toBeNull();
    expect(screen.queryByText(/sem análise/)).toBeNull();
    const href = hrefDe('3 para decidir');
    expect(href).toBe('/editais?encerra_em_dias=20&triagem=sem');
    expect(href).not.toContain('veredito=');
    // O selo "novo" não depende do perfil.
    expect(screen.getByText('novo')).toBeTruthy();
  });

  it('painel_aviso_de_coleta_so_quando_falha', async () => {
    mostrar(painel());
    await screen.findByRole('link', {name: '3 para decidir'});
    expect(screen.queryByText(/desatualizad|falhou|leitura concluída/)).toBeNull();
    cleanup();

    mostrar(
      painel({
        coleta: [
          {
            fonte: 'sanepar',
            motivo: 'falha',
            dados_de: '2026-11-24T06:10:00-03:00',
          },
        ],
      }),
    );
    expect(
      await screen.findByText(
        'A última leitura de Sanepar falhou; os editais dela são de 24/11/2026 06:10',
      ),
    ).toBeTruthy();
  });

  it('painel_aviso_de_coleta_com_varias_fontes_resume_e_detalha', async () => {
    mostrar(
      painel({
        coleta: [
          {
            fonte: 'dae_jundiai',
            motivo: 'atrasado',
            dados_de: '2026-11-24T06:10:00-03:00',
          },
          {fonte: 'compesa', motivo: 'atrasado', dados_de: null},
        ],
      }),
    );
    expect(await screen.findByText('2 fontes podem estar desatualizadas')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'detalhes'}));
    expect(
      await screen.findByText('DAE Jundiaí pode estar desatualizado desde 24/11/2026 06:10'),
    ).toBeTruthy();
    expect(screen.getByText('Compesa ainda não teve nenhuma leitura concluída')).toBeTruthy();
  });

  it('painel_mais_adiante_comeca_recolhido_e_abre', async () => {
    mostrar(painel());
    await screen.findByRole('heading', {level: 2, name: 'Mais adiante'});
    const botao = screen.getByRole('button', {name: 'Mostrar mais adiante'});
    // O conteúdo fica no DOM e o CSS o esconde (o jsdom não aplica): vale o estado do gatilho.
    const conteudo = document.getElementById(botao.getAttribute('aria-controls') ?? '');
    expect(botao.getAttribute('aria-expanded')).toBe('false');
    expect(conteudo?.hasAttribute('data-open')).toBe(false);
    expect(
      within(conteudo as HTMLElement).getByRole('link', {
        name: 'Abrir edital: Controle de perdas em Curitiba',
      }),
    ).toBeTruthy();
    fireEvent.click(botao);
    expect(botao.getAttribute('aria-expanded')).toBe('true');
    expect(conteudo?.hasAttribute('data-open')).toBe(true);
  });

  it('painel_mostra_ver_todos_quando_a_secao_foi_cortada', async () => {
    const editais = trintaEditais();
    mostrar(
      painel({
        secoes: [
          {chave: 'decidir', total: 40, editais},
          {chave: 'mais_adiante', total: 0, editais: []},
        ],
      }),
    );
    expect(await screen.findByRole('link', {name: 'Ver os 40 na lista'})).toBeTruthy();
    expect(screen.getAllByRole('link', {name: /^Abrir edital/})).toHaveLength(30);
    expect(hrefDe('Ver os 40 na lista')).toBe(DECIDIR_REAL);
  });

  it('painel_mais_adiante_cortado_nao_promete_numero_que_a_lista_nao_tem', async () => {
    const editais = trintaEditais();
    mostrar(
      painel({
        secoes: [
          {chave: 'decidir', total: 1, editais: [proximo]},
          {chave: 'mais_adiante', total: 45, editais},
        ],
      }),
    );
    await screen.findByRole('link', {name: 'Ver todos os abertos na lista'});
    expect(screen.queryByRole('link', {name: /Ver os 45/})).toBeNull();
    expect(hrefDe('Ver todos os abertos na lista')).toBe('/editais');
  });

  it('painel_sem_corte_nao_mostra_ver_todos', async () => {
    mostrar(painel());
    await screen.findByRole('link', {name: '3 para decidir'});
    expect(screen.queryByRole('link', {name: /^Ver os/})).toBeNull();
  });

  it('painel_erro_tem_tentar_de_novo', async () => {
    const chamada = vi.fn<() => Promise<DadosPainel>>();
    chamada.mockRejectedValueOnce(new Error('rede')).mockResolvedValueOnce(painel());
    renderizar(<Painel />, {fonte: fonteFalsa({painel: chamada})});
    expect(await screen.findByText('Não foi possível carregar o painel')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Tentar de novo'}));
    expect(await screen.findByRole('link', {name: '3 para decidir'})).toBeTruthy();
    expect(chamada).toHaveBeenCalledTimes(2);
  });

  it('link_antigo_com_linha_e_uf_vai_para_editais_com_os_mesmos_parametros', async () => {
    const chamada = vi.fn(async () => painel());
    renderizar(<Painel />, {
      fonte: fonteFalsa({painel: chamada}),
      endereco: '/?linha=redes&uf=SP',
      outras: {'/editais': <Text type="body">Lista de editais</Text>},
    });
    expect(await screen.findByText('Lista de editais')).toBeTruthy();
    expect(screen.getByRole('status', {name: 'endereço'}).textContent).toBe(
      '/editais?linha=redes&uf=SP',
    );
    expect(chamada).not.toHaveBeenCalled();
  });

  const triado = (estado: Triagem['estado']): Triagem => ({
    estado,
    motivo: null,
    alterado_por: 'ana',
    alterado_em: '2026-11-25T10:15:00-03:00',
  });
  const naReta = edital({
    id_publico: 'pncp~reta',
    objeto: 'Adutora em Jundiaí',
    data_encerramento_proposta: '2026-11-30T08:00:00',
    triagem: triado('participar'),
  });
  const acompanhado = edital({
    id_publico: 'pncp~acomp',
    objeto: 'Reservatório em Recife',
    triagem: triado('avaliando'),
  });
  const descartado = edital({
    id_publico: 'pncp~nao',
    objeto: 'Pavimentação em Campinas',
    triagem: triado('nao_vamos'),
  });

  const completo = (parcial: Partial<DadosPainel> = {}) =>
    painel({
      contadores: {abertos: 5, decidir: 3, novos: 1, reta_final: 1},
      secoes: [
        {chave: 'reta_final', total: 1, editais: [naReta]},
        {chave: 'decidir', total: 1, editais: [proximo]},
        {chave: 'acompanhando', total: 1, editais: [acompanhado]},
        {chave: 'mais_adiante', total: 1, editais: [distante]},
        {chave: 'nao_vamos', total: 12, editais: [descartado]},
      ],
      ...parcial,
    });

  const abrirEdital = (objeto: string) => `Abrir edital: ${objeto}`;
  const ESGOTO = 'Rede de esgoto no Centro';
  // A linha de triagem fica ao lado do cartão: sobe do link até o bloco que tem os botões dele.
  function blocoDe(objeto: string) {
    let el: HTMLElement | null = screen.getByRole('link', {name: abrirEdital(objeto)});
    while (el !== null && within(el).queryAllByRole('button', {name: 'Não vamos'}).length === 0)
      el = el.parentElement;
    return within(el as HTMLElement);
  }
  const tocar = (objeto: string, botao: string) =>
    act(async () => fireEvent.click(blocoDe(objeto).getByRole('button', {name: botao})));
  const pressionado = (objeto: string, botao: string) =>
    blocoDe(objeto).getByRole('button', {name: botao}).getAttribute('aria-pressed');
  // O viewport dos avisos é um popover que o jsdom trata como oculto (ver TriagemEdital.test).
  const noAviso = () => within(screen.getByRole('region', {hidden: true}));
  const triarCom = (triar: Fonte['triar'], limparTriagem?: Fonte['limparTriagem']) =>
    renderizar(<Painel />, {
      fonte: fonteFalsa({
        painel: async () => completo(),
        triar,
        ...(limparTriagem && {limparTriagem}),
      }),
    });

  it('painel_mostra_reta_final_e_os_contadores_com_triagem_no_link', async () => {
    mostrar(completo());
    expect(await screen.findByRole('link', {name: '1 na reta final'})).toBeTruthy();
    expect(hrefDe('1 na reta final')).toBe(
      '/editais?encerra_em_dias=7&triagem=participar&triagem=avaliando',
    );
    expect(hrefDe('3 para decidir')).toBe(DECIDIR_REAL);
    expect(hrefDe('1 novos')).toBe('/editais?novos=true&triagem=sem');
    expect(hrefDe('5 abertos ao todo')).toBe('/editais');
    expect(screen.getByText('Vamos participar ou avaliando, encerra em até 7 dias')).toBeTruthy();
    expect(screen.getByRole('link', {name: abrirEdital('Adutora em Jundiaí')})).toBeTruthy();
  });

  it('painel_secoes_na_ordem_reta_final_decidir_acompanhando_mais_adiante_nao_vamos', async () => {
    mostrar(completo());
    await screen.findByRole('heading', {level: 2, name: 'Reta final'});
    expect(screen.getAllByRole('heading', {level: 2}).map(h => h.textContent)).toEqual([
      'Reta final',
      'Decidir',
      'Acompanhando',
      'Mais adiante',
      'Não vamos',
      'Talvez interesse',
    ]);
    cleanup();

    mostrar(painel({secoes: []}));
    expect(await screen.findByText('Nada na reta final.')).toBeTruthy();
    expect(screen.getByText('Nada em acompanhamento.')).toBeTruthy();
    expect(screen.getByText('Nenhum descartado.')).toBeTruthy();
  });

  it('painel_triado_fica_na_secao_ate_a_proxima_carga', async () => {
    mostrar(completo());
    await screen.findByRole('link', {name: abrirEdital(ESGOTO)});
    await tocar(ESGOTO, 'Avaliando');
    // Continua em Decidir, agora marcado.
    expect(pressionado(ESGOTO, 'Avaliando')).toBe('true');
  });

  it('painel_nao_vamos_some_na_hora_e_desfazer_traz_de_volta', async () => {
    const limparTriagem = vi.fn(async () => undefined);
    const triar = vi.fn<Fonte['triar']>(async (_id, estado, motivo) => ({
      ...triado(estado),
      motivo: motivo ?? null,
    }));
    triarCom(triar, limparTriagem);
    await screen.findByRole('link', {name: abrirEdital(ESGOTO)});

    await tocar(ESGOTO, 'Não vamos');
    expect(triar).toHaveBeenCalledWith('pncp~1', 'nao_vamos', undefined);
    expect(screen.queryByRole('link', {name: abrirEdital(ESGOTO)})).toBeNull();

    // O cartão sumiu, mas o Desfazer usa a triagem da página, que continua montada.
    const desfazer = noAviso().getByText('Desfazer').closest('button') as HTMLElement;
    await act(async () => fireEvent.click(desfazer));
    expect(limparTriagem).toHaveBeenCalledWith('pncp~1');
    expect(await screen.findByRole('link', {name: abrirEdital(ESGOTO)})).toBeTruthy();
    expect(pressionado(ESGOTO, 'Não vamos')).toBe('false');
  });

  it('painel_erro_ao_triar_traz_o_cartao_de_volta', async () => {
    triarCom(async () => {
      throw new ErroFonte('A API respondeu 500', 500);
    });
    await screen.findByRole('link', {name: abrirEdital(ESGOTO)});

    await tocar(ESGOTO, 'Não vamos');
    expect(await screen.findByRole('link', {name: abrirEdital(ESGOTO)})).toBeTruthy();
    expect(
      noAviso().getByText('Não foi possível salvar a triagem. Ela voltou ao que era.'),
    ).toBeTruthy();
  });

  it('painel_nao_vamos_recentes_comeca_recolhido_e_mostra_quem', async () => {
    mostrar(completo());
    await screen.findByRole('heading', {level: 2, name: 'Não vamos'});
    expect(screen.getByText('Os últimos 5 descartados, com quem e quando')).toBeTruthy();
    const botao = screen.getByRole('button', {name: 'Mostrar não vamos'});
    expect(botao.getAttribute('aria-expanded')).toBe('false');
    // Na seção Não vamos o descartado aparece (as outras o escondem), com quem e quando.
    expect(pressionado('Pavimentação em Campinas', 'Não vamos')).toBe('true');
    expect(
      blocoDe('Pavimentação em Campinas').getByText('Não vamos (ana) · 25/11/2026 10:15'),
    ).toBeTruthy();
    expect(hrefDe('Ver os 12 na lista')).toBe('/editais?triagem=nao_vamos');
    fireEvent.click(botao);
    expect(botao.getAttribute('aria-expanded')).toBe('true');
  });

  it('painel_acompanhando_leva_aos_triados_na_lista', async () => {
    mostrar(completo({secoes: [{chave: 'acompanhando', total: 40, editais: trintaEditais()}]}));
    expect(await screen.findByRole('link', {name: 'Ver os triados na lista'})).toBeTruthy();
    expect(hrefDe('Ver os triados na lista')).toBe('/editais?triagem=participar&triagem=avaliando');
  });

  describe('prioridade', () => {
    const prefs = {
      prioridade: ['local', 'prazo', 'aderencia', 'valor'],
      disponiveis: ['prazo', 'valor', 'local'],
    } satisfies Awaited<ReturnType<Fonte['preferencias']>>;

    it('painel_pede_a_ordem_da_preferencia_so_com_os_disponiveis', async () => {
      const chamada = vi.fn<Fonte['painel']>(async () => painel());
      renderizar(<Painel />, {
        fonte: fonteFalsa({painel: chamada, preferencias: async () => prefs}),
      });
      expect(await screen.findByRole('link', {name: '3 para decidir'})).toBeTruthy();
      expect(chamada).toHaveBeenCalledTimes(1);
      expect(chamada).toHaveBeenCalledWith(['local', 'prazo', 'valor']);
    });

    it('painel_por_em_primeiro_recarrega_com_a_ordem_nova', async () => {
      const chamada = vi.fn<Fonte['painel']>(async () => painel());
      const salvar = vi.fn<Fonte['salvarPrioridade']>(async prioridade => ({
        prioridade,
        disponiveis: prefs.disponiveis,
      }));
      renderizar(<Painel />, {
        fonte: fonteFalsa({
          painel: chamada,
          preferencias: async () => prefs,
          salvarPrioridade: salvar,
        }),
      });
      await screen.findByRole('link', {name: '3 para decidir'});
      fireEvent.click(screen.getByRole('button', {name: 'Pôr Valor em primeiro'}));
      await vi.waitFor(() => expect(chamada).toHaveBeenLastCalledWith(['valor', 'local', 'prazo']));
      expect(salvar).toHaveBeenCalledWith(['valor', 'local', 'prazo', 'aderencia']);
    });

    it('painel_trocar_prioridade_mantem_o_conteudo_na_tela_ate_a_ordem_nova_chegar', async () => {
      const pendentes: (() => void)[] = [];
      const chamada = vi.fn<Fonte['painel']>(async ordem => {
        if (ordem?.[0] === 'valor') await new Promise<void>(ok => pendentes.push(ok));
        return painel();
      });
      const fonte = fonteFalsa({
        painel: chamada,
        preferencias: async () => prefs,
        salvarPrioridade: async prioridade => ({...prefs, prioridade}),
      });
      renderizar(<Painel />, {fonte});
      const contador = await screen.findByRole('link', {name: '3 para decidir'});
      const [cartao] = screen.getAllByRole('link', {name: /^Abrir edital/});
      const ocupado = () => cartao!.closest('[aria-busy]')?.getAttribute('aria-busy');
      expect(ocupado()).toBe('false');
      const botao = screen.getByRole('button', {name: 'Pôr Valor em primeiro'});
      fireEvent.click(botao);
      await vi.waitFor(() => expect(chamada).toHaveBeenLastCalledWith(['valor', 'local', 'prazo']));
      // O mesmo nó segue na tela (não desmontou) e nada de esqueleto: só marcado como ocupado.
      expect(contador.isConnected && cartao!.isConnected).toBe(true);
      expect(screen.queryByRole('status', {name: 'Carregando o painel'})).toBeNull();
      expect(ocupado()).toBe('true');
      // O controle que o usuário acabou de tocar fica fora da área ocupada.
      expect(botao.closest('[aria-busy="true"]')).toBeNull();
      await act(async () => pendentes.forEach(liberar => liberar()));
      await vi.waitFor(() => expect(ocupado()).toBe('false'));
      expect(contador.isConnected).toBe(true);
    });

    it('painel_erro_ao_salvar_volta_a_ordem_e_avisa', async () => {
      const chamada = vi.fn<Fonte['painel']>(async () => painel());
      renderizar(<Painel />, {
        fonte: fonteFalsa({
          painel: chamada,
          preferencias: async () => prefs,
          salvarPrioridade: async () => {
            throw new ErroFonte('falhou', 500);
          },
        }),
      });
      await screen.findByRole('link', {name: '3 para decidir'});
      fireEvent.click(screen.getByRole('button', {name: 'Pôr Valor em primeiro'}));
      expect(await screen.findByText(/Não foi possível salvar a prioridade/)).toBeTruthy();
      await vi.waitFor(() => expect(chamada).toHaveBeenLastCalledWith(['local', 'prazo', 'valor']));
    });

    it('painel_sem_preferencias_carrega_na_ordem_do_servidor', async () => {
      const chamada = vi.fn<Fonte['painel']>(async () => painel());
      renderizar(<Painel />, {
        fonte: fonteFalsa({
          painel: chamada,
          preferencias: async () => {
            throw new ErroFonte('falhou', 500);
          },
        }),
      });
      expect(await screen.findByRole('link', {name: '3 para decidir'})).toBeTruthy();
      expect(chamada).toHaveBeenCalledTimes(1);
      expect(chamada).toHaveBeenCalledWith(undefined);
      expect(screen.queryByRole('button', {name: /^Pôr /})).toBeNull();
    });
  });

  describe('talvez interesse', () => {
    const talvez = (parcial: Partial<TalvezInteresse> = {}): TalvezInteresse => ({
      dias: 30,
      calculado_em: '2026-11-26T06:00:00-03:00',
      metodo: 'vizinho',
      rotulos: 4,
      itens: [
        {
          edital: edital({
            id_publico: 'pncp~9/2026',
            objeto: 'Sistema de esgotamento sanitário em Olinda',
            linhas: [],
          }),
          score: 0.81,
          similaridade: 0.812,
          nivel: 'alta',
          parecido: {
            id_publico: 'pncp~1/2026',
            objeto: 'Rede coletora de esgoto',
            triagem: 'participar',
          },
        },
      ],
      ...parcial,
    });
    const mostrarTalvez = (dados: TalvezInteresse) =>
      renderizar(<Painel />, {
        fonte: fonteFalsa({painel: async () => painel(), talvezInteresse: async () => dados}),
      });
    const abrir = async () =>
      fireEvent.click(await screen.findByRole('button', {name: 'Mostrar talvez interesse'}));

    it('painel_talvez_mostra_o_edital_e_o_parecido_com_links', async () => {
      mostrarTalvez(talvez());
      const botao = await screen.findByRole('button', {name: 'Mostrar talvez interesse'});
      expect(botao.getAttribute('aria-expanded')).toBe('false');
      await abrir();
      const objeto = await screen.findByRole('link', {
        name: 'Sistema de esgotamento sanitário em Olinda',
      });
      expect(objeto.getAttribute('href')).toBe(`/edital/${encodeURIComponent('pncp~9/2026')}`);
      const parecido = screen.getByRole('link', {name: 'Rede coletora de esgoto'});
      expect(parecido.getAttribute('href')).toBe(`/edital/${encodeURIComponent('pncp~1/2026')}`);
      expect(screen.getByText('Vamos participar')).toBeTruthy();
      expect(screen.getByText('alta (0,81)')).toBeTruthy();
      expect(screen.queryByText(/%/)).toBeNull();
      expect(screen.getByText(/^Comparados com 4 editais triados \(publicados nos últimos 30 dias/)).toBeTruthy();
    });

    it('painel_talvez_fecha_de_novo_e_reabre_sem_buscar_outra_vez', async () => {
      const chamada = vi.fn<Fonte['talvezInteresse']>(async () => talvez());
      renderizar(<Painel />, {
        fonte: fonteFalsa({painel: async () => painel(), talvezInteresse: chamada}),
      });
      await abrir();
      const botao = screen.getByRole('button', {name: 'Mostrar talvez interesse'});
      expect(botao.getAttribute('aria-expanded')).toBe('true');
      await screen.findByRole('link', {name: 'Sistema de esgotamento sanitário em Olinda'});

      fireEvent.click(botao);
      expect(botao.getAttribute('aria-expanded')).toBe('false');
      fireEvent.click(botao);
      expect(botao.getAttribute('aria-expanded')).toBe('true');
      expect(
        screen.getByRole('link', {name: 'Sistema de esgotamento sanitário em Olinda'}),
      ).toBeTruthy();
      expect(chamada).toHaveBeenCalledTimes(1);
    });

    it('painel_talvez_com_sementes_e_sem_calculo', async () => {
      mostrarTalvez(talvez({metodo: 'sementes', rotulos: 0, itens: []}));
      await abrir();
      expect(await screen.findByText(/^Ainda sem triagem: comparados com os editais/)).toBeTruthy();
      expect(screen.getByText('Nada parecido fora do filtro agora.')).toBeTruthy();
      cleanup();

      mostrarTalvez(talvez({metodo: 'sementes', rotulos: 2, itens: []}));
      await abrir();
      expect(
        await screen.findByText(/^Comparados com 2 editais triados e, com peso menor, com os que o filtro pega/),
      ).toBeTruthy();
      cleanup();

      mostrarTalvez(talvez({calculado_em: null, metodo: null, itens: []}));
      await abrir();
      expect(await screen.findByText('A lista ainda não foi calculada.')).toBeTruthy();
    });

    it('painel_talvez_erro_nao_derruba_o_painel', async () => {
      const chamada = vi
        .fn<Fonte['talvezInteresse']>()
        .mockRejectedValueOnce(new Error('rede'))
        .mockResolvedValueOnce(talvez());
      renderizar(<Painel />, {
        fonte: fonteFalsa({painel: async () => painel(), talvezInteresse: chamada}),
      });
      // Recolhida, não busca nada.
      await screen.findByRole('link', {name: '3 para decidir'});
      expect(chamada).not.toHaveBeenCalled();
      await abrir();
      expect(
        await screen.findByText('Não foi possível carregar o talvez interesse'),
      ).toBeTruthy();
      expect(screen.getByRole('link', {name: '3 para decidir'})).toBeTruthy();
      fireEvent.click(screen.getByRole('button', {name: 'Tentar de novo'}));
      expect(
        await screen.findByRole('link', {name: 'Sistema de esgotamento sanitário em Olinda'}),
      ).toBeTruthy();
      expect(chamada).toHaveBeenCalledTimes(2);
    });
  });
});
