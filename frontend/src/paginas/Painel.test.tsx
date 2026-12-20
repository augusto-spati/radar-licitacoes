// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {Text} from '@astryxdesign/core/Text';
import type {Fonte} from '../dados/fonte';
import {ErroFonte} from '../dados/fonteApi';
import type {Painel as DadosPainel, TalvezInteresse, Triagem} from '../dados/tipos';
import {edital, fixarRelogio, fonteFalsa, pendente, renderizar} from '../testes/apoio';
import {Painel} from './Painel';

// 26/11/2026 12:00 em Brasília.
const AGORA = new Date('2026-11-26T12:00:00-03:00');

fixarRelogio(AGORA);

const DECIDIR_REAL =
  '/editais?encerra_em_dias=20&triagem=sem&veredito=apto&veredito=verificar&veredito=sem_analise';
const ESGOTO = 'Rede de esgoto no Centro';
const PERDAS = 'Controle de perdas em Curitiba';
const NAO_ANALISADO = 'Este edital ainda não foi analisado.';

const proximo = edital({
  id_publico: 'pncp~1',
  objeto: ESGOTO,
  data_encerramento_proposta: '2026-12-05T08:00:00',
  primeiro_visto_em: '2026-11-25T10:00:00-03:00',
  veredito: 'verificar',
  motivo_verificar: 'atestados',
});
const distante = edital({
  id_publico: 'sanepar~2',
  fonte: 'sanepar',
  objeto: PERDAS,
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

const mostrar = (dados: DadosPainel, parcial: Partial<Fonte> = {}) =>
  renderizar(<Painel />, {fonte: fonteFalsa({painel: async () => dados, ...parcial})});

const hrefDe = (nome: string) => screen.getByRole('link', {name: nome}).getAttribute('href');
const pronto = () => screen.findByRole('link', {name: '3 para decidir'});

// A fila: cada linha é um botão que começa pelo objeto; a marcada leva aria-current.
const linhas = () => screen.queryAllByRole('listitem');
const linhaDe = (objeto: string) => screen.queryByRole('button', {name: new RegExp(`^${objeto}`)});
const marcada = () => screen.getByRole('button', {current: true});
// A prévia: o objeto do edital marcado é o título de nível 3.
const naPrevia = () => screen.getByRole('heading', {level: 3}).textContent;
// A linha do esgoto saiu da fila de duas e a marcação (com a prévia) passou para a de perdas.
const esgotoSaiuDaFila = () => {
  expect(linhaDe(ESGOTO)).toBeNull();
  expect(linhas()).toHaveLength(1);
  expect(marcada()).toBe(linhaDe(PERDAS));
  expect(naPrevia()).toBe(PERDAS);
};
const aba = (nome: string | RegExp) => screen.getByRole('radio', {name: nome});
const abrirAba = (nome: string | RegExp) => fireEvent.click(aba(nome));
const tocar = (botao: string) =>
  act(async () => fireEvent.click(screen.getByRole('button', {name: botao})));
const pressionado = (botao: string) =>
  screen.getByRole('button', {name: botao}).getAttribute('aria-pressed');
const tecla = (key: string, alvo: Element | Document = document) =>
  act(async () => fireEvent.keyDown(alvo, {key}));
// O viewport dos avisos é um popover que o jsdom trata como oculto (ver TriagemEdital.test).
const noAviso = () => within(screen.getByRole('region', {hidden: true}));
// O Desfazer sai pelo texto: o botão em volta é o que recebe o clique.
const desfazer = () =>
  act(async () =>
    fireEvent.click(noAviso().getByText('Desfazer').closest('button') as HTMLElement),
  );

const triado = (estado: Triagem['estado']): Triagem => ({
  estado,
  motivo: null,
  alterado_por: 'ana',
  alterado_em: '2026-11-25T10:15:00-03:00',
});
const ecoar = () =>
  vi.fn<Fonte['triar']>(async (_id, estado, motivo) => ({
    ...triado(estado),
    motivo: motivo ?? null,
  }));

describe('Painel', () => {
  it('painel_mostra_o_titulo_hoje_e_os_contadores_com_links_para_a_lista', async () => {
    mostrar(painel());
    expect(await screen.findByRole('heading', {level: 1, name: 'Hoje'})).toBeTruthy();
    expect(screen.getByText('quinta-feira, 26 de novembro')).toBeTruthy();
    await pronto();
    expect(hrefDe('3 para decidir')).toBe(DECIDIR_REAL);
    expect(hrefDe('0 na reta final')).toBe(
      '/editais?encerra_em_dias=7&triagem=participar&triagem=avaliando',
    );
    expect(hrefDe('1 novos')).toBe('/editais?novos=true&triagem=sem');
    expect(hrefDe('5 abertos ao todo')).toBe('/editais');
    expect(screen.queryByText('Aderência indisponível: perfil não carregado.')).toBeNull();
    // O link da prévia vai ao detalhe sem a consulta do painel: o detalhe não herda filtros.
    expect(hrefDe('Abrir edital completo')).toBe('/edital/pncp~1');
  });

  it('painel_carregando_mostra_o_esqueleto_ate_os_dados_chegarem', async () => {
    const espera = pendente<DadosPainel>();
    renderizar(<Painel />, {fonte: fonteFalsa({painel: () => espera.promessa})});
    expect(await screen.findByRole('status', {name: 'Carregando o painel'})).toBeTruthy();
    expect(screen.getByRole('heading', {level: 1, name: 'Hoje'})).toBeTruthy();
    expect(screen.queryByRole('radiogroup', {name: 'Fila'})).toBeNull();
    await act(async () => espera.resolver(painel()));
    expect(screen.queryByRole('status', {name: 'Carregando o painel'})).toBeNull();
    expect(screen.getByRole('link', {name: '3 para decidir'})).toBeTruthy();
  });

  it('painel_erro_tem_tentar_de_novo', async () => {
    const chamada = vi.fn<() => Promise<DadosPainel>>();
    chamada.mockRejectedValueOnce(new Error('rede')).mockResolvedValueOnce(painel());
    renderizar(<Painel />, {fonte: fonteFalsa({painel: chamada})});
    expect(await screen.findByText('Não foi possível carregar o painel')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Tentar de novo'}));
    expect(await pronto()).toBeTruthy();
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
    await pronto();
    expect(screen.queryByText(/desatualizad|falhou|leitura concluída/)).toBeNull();
    cleanup();

    mostrar(
      painel({
        coleta: [{fonte: 'sanepar', motivo: 'falha', dados_de: '2026-11-24T06:10:00-03:00'}],
      }),
    );
    expect(
      await screen.findByText(
        'A última leitura de Sanepar falhou; os editais dela são de 24/11/2026 06:10',
      ),
    ).toBeTruthy();
    // A faixa termina com o caminho para a tela que explica o que houve.
    expect(hrefDe('Ver a saúde das coletas')).toBe('/saude');
  });

  it('painel_aviso_de_coleta_com_varias_fontes_resume_e_detalha', async () => {
    mostrar(
      painel({
        coleta: [
          {fonte: 'dae_jundiai', motivo: 'atrasado', dados_de: '2026-11-24T06:10:00-03:00'},
          {fonte: 'compesa', motivo: 'atrasado', dados_de: null},
        ],
      }),
    );
    expect(await screen.findByText('2 fontes podem estar desatualizadas')).toBeTruthy();
    expect(hrefDe('Ver a saúde das coletas')).toBe('/saude');
    fireEvent.click(screen.getByRole('button', {name: 'detalhes'}));
    expect(
      await screen.findByText('DAE Jundiaí pode estar desatualizado desde 24/11/2026 06:10'),
    ).toBeTruthy();
    expect(screen.getByText('Compesa ainda não teve nenhuma leitura concluída')).toBeTruthy();
  });

  describe('fila e prévia', () => {
    it('painel_fila_junta_decidir_e_mais_adiante_e_marca_a_primeira_linha', async () => {
      mostrar(painel());
      await pronto();
      expect(aba('Decidir · 2').getAttribute('aria-checked')).toBe('true');
      expect(linhas().map(l => within(l).getByRole('button'))).toEqual([
        linhaDe(ESGOTO),
        linhaDe(PERDAS),
      ]);
      expect(marcada()).toBe(linhaDe(ESGOTO));
      expect(linhaDe(PERDAS)?.hasAttribute('aria-current')).toBe(false);
      expect(naPrevia()).toBe(ESGOTO);
      // Com a prévia ao lado a linha seleciona: o link do edital fica só na prévia.
      expect(screen.getAllByRole('link', {name: /edital/})).toHaveLength(1);
    });

    it('painel_tocar_numa_linha_marca_ela_e_troca_a_previa', async () => {
      mostrar(painel());
      await pronto();
      fireEvent.click(linhaDe(PERDAS) as HTMLElement);
      expect(marcada()).toBe(linhaDe(PERDAS));
      expect(linhaDe(ESGOTO)?.hasAttribute('aria-current')).toBe(false);
      expect(naPrevia()).toBe(PERDAS);
      expect(hrefDe('Abrir edital completo')).toBe('/edital/sanepar~2');
    });

    it('painel_selos_novo_e_verificar_com_motivo', async () => {
      mostrar(painel());
      await pronto();
      const dentro = within(linhaDe(ESGOTO) as HTMLElement);
      expect(dentro.getByText('novo')).toBeTruthy();
      expect(dentro.getByText('verificar: Atestado técnico')).toBeTruthy();
    });

    it('painel_edital_em_duas_secoes_aparece_uma_vez_so', async () => {
      mostrar(
        painel({
          secoes: [
            {chave: 'decidir', total: 1, editais: [proximo]},
            {chave: 'mais_adiante', total: 2, editais: [proximo, distante]},
          ],
        }),
      );
      await pronto();
      expect(linhas()).toHaveLength(2);
    });

    it('painel_fila_vazia_diz_que_nao_ha_nada_e_a_previa_fica_sem_edital', async () => {
      mostrar(
        painel({
          secoes: [
            {chave: 'decidir', total: 0, editais: []},
            {chave: 'mais_adiante', total: 0, editais: []},
          ],
        }),
      );
      expect(await screen.findByText('Nada para decidir agora.')).toBeTruthy();
      expect(screen.getByText('Nada selecionado')).toBeTruthy();
      expect(aba('Decidir · 0')).toBeTruthy();
      expect(linhas()).toHaveLength(0);
      expect(screen.queryByRole('button', {name: 'Não vamos'})).toBeNull();
    });

    it('painel_edital_sem_analise_avisa_na_previa', async () => {
      mostrar(painel());
      expect(await screen.findByText(NAO_ANALISADO)).toBeTruthy();
    });

    it('painel_previa_mostra_o_resumo_da_analise_do_edital_marcado', async () => {
      const analise = vi.fn(async (id: string) =>
        id === 'pncp~1' ? {id_publico: id, veredito: 'apto', itens: []} : null,
      ) as unknown as Fonte['analise'];
      mostrar(painel(), {analise});
      expect(await screen.findByRole('heading', {level: 4, name: 'Análise: Apto'})).toBeTruthy();
      fireEvent.click(linhaDe(PERDAS) as HTMLElement);
      expect(await screen.findByText(NAO_ANALISADO)).toBeTruthy();
      expect(analise).toHaveBeenLastCalledWith('sanepar~2');
    });

    it('painel_mostra_ver_os_n_na_lista_quando_a_fila_foi_cortada', async () => {
      mostrar(
        painel({
          secoes: [
            {chave: 'decidir', total: 40, editais: trintaEditais()},
            {chave: 'mais_adiante', total: 0, editais: []},
          ],
        }),
      );
      expect(await screen.findByRole('link', {name: 'Ver todos os sem triagem na lista'})).toBeTruthy();
      expect(linhas()).toHaveLength(30);
      expect(aba('Decidir · 40')).toBeTruthy();
      expect(hrefDe('Ver todos os sem triagem na lista')).toBe('/editais?triagem=sem');
    });

    it('painel_sem_corte_nao_mostra_ver_os_n', async () => {
      mostrar(painel());
      await pronto();
      expect(screen.queryByRole('link', {name: /^Ver os/})).toBeNull();
    });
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

  describe('acompanhando', () => {
    it('painel_mostra_reta_final_no_contador_com_triagem_no_link', async () => {
      mostrar(completo());
      expect(await screen.findByRole('link', {name: '1 na reta final'})).toBeTruthy();
      expect(hrefDe('1 na reta final')).toBe(
        '/editais?encerra_em_dias=7&triagem=participar&triagem=avaliando',
      );
      expect(hrefDe('3 para decidir')).toBe(DECIDIR_REAL);
    });

    it('painel_aba_acompanhando_junta_reta_final_e_acompanhando_com_a_triagem_de_cada_um', async () => {
      mostrar(completo());
      await pronto();
      // Em "Decidir" só entram as seções de decidir; o descartado não aparece em aba nenhuma.
      expect(linhas()).toHaveLength(2);
      expect(linhaDe('Adutora em Jundiaí')).toBeNull();
      abrirAba('Acompanhando · 2');
      expect(aba('Acompanhando · 2').getAttribute('aria-checked')).toBe('true');
      expect(linhas().map(l => within(l).getByRole('button'))).toEqual([
        linhaDe('Adutora em Jundiaí'),
        linhaDe('Reservatório em Recife'),
      ]);
      expect(linhaDe('Pavimentação em Campinas')).toBeNull();
      // A marcação recomeça na primeira linha da aba, e a prévia mostra a triagem dela.
      expect(marcada()).toBe(linhaDe('Adutora em Jundiaí'));
      expect(naPrevia()).toBe('Adutora em Jundiaí');
      expect(pressionado('Vamos participar')).toBe('true');
      expect(screen.getByText('Vamos participar (ana) · 25/11/2026 10:15')).toBeTruthy();
    });

    it('painel_trocar_de_aba_zera_a_marcacao', async () => {
      mostrar(completo());
      await pronto();
      fireEvent.click(linhaDe(PERDAS) as HTMLElement);
      abrirAba('Acompanhando · 2');
      abrirAba('Decidir · 2');
      expect(marcada()).toBe(linhaDe(ESGOTO));
    });

    it('painel_acompanhando_vazio_e_cortado', async () => {
      mostrar(painel());
      await pronto();
      abrirAba('Acompanhando · 0');
      expect(screen.getByText('Nada em acompanhamento.')).toBeTruthy();
      expect(screen.getByText('Nada selecionado')).toBeTruthy();
      cleanup();

      mostrar(completo({secoes: [{chave: 'acompanhando', total: 40, editais: trintaEditais()}]}));
      await pronto();
      abrirAba('Acompanhando · 40');
      expect(hrefDe('Ver os triados na lista')).toBe('/editais?triagem=participar&triagem=avaliando');
    });
  });

  describe('triagem', () => {
    const triarCom = (triar: Fonte['triar'], limparTriagem?: Fonte['limparTriagem']) =>
      mostrar(completo(), {triar, ...(limparTriagem && {limparTriagem})});

    it('painel_triado_fica_na_fila_ate_a_proxima_carga', async () => {
      const triar = ecoar();
      triarCom(triar);
      await pronto();
      await tocar('Avaliando');
      expect(triar).toHaveBeenCalledWith('pncp~1', 'avaliando', undefined);
      // Continua em Decidir, marcado, agora com a triagem.
      expect(marcada()).toBe(linhaDe(ESGOTO));
      expect(pressionado('Avaliando')).toBe('true');
    });

    it('painel_nao_vamos_tira_a_linha_e_a_marcacao_passa_para_a_seguinte', async () => {
      const triar = ecoar();
      triarCom(triar);
      await pronto();

      await tocar('Não vamos');
      expect(triar).toHaveBeenCalledWith('pncp~1', 'nao_vamos', undefined);
      esgotoSaiuDaFila();
      expect(pressionado('Não vamos')).toBe('false');
    });

    it('painel_nao_vamos_na_ultima_linha_passa_a_marcacao_para_a_que_sobrou', async () => {
      triarCom(ecoar());
      await pronto();
      fireEvent.click(linhaDe(PERDAS) as HTMLElement);
      await tocar('Não vamos');
      expect(linhaDe(PERDAS)).toBeNull();
      expect(marcada()).toBe(linhaDe(ESGOTO));
      expect(naPrevia()).toBe(ESGOTO);

      // Descartada também a que sobrou, a fila fica vazia e a prévia sem edital.
      await tocar('Não vamos');
      expect(screen.getByText('Nada para decidir agora.')).toBeTruthy();
      expect(screen.getByText('Nada selecionado')).toBeTruthy();
    });

    it('painel_desfazer_traz_a_linha_de_volta', async () => {
      const limparTriagem = vi.fn(async () => undefined);
      triarCom(ecoar(), limparTriagem);
      await pronto();

      await tocar('Não vamos');
      expect(noAviso().getByText('Marcado como Não vamos.')).toBeTruthy();
      // A linha sumiu, mas o Desfazer usa a triagem da página, que continua montada.
      await desfazer();
      expect(limparTriagem).toHaveBeenCalledWith('pncp~1');
      expect(linhaDe(ESGOTO)).toBeTruthy();
      expect(linhas()).toHaveLength(2);
      expect(marcada()).toBe(linhaDe(ESGOTO));
      expect(pressionado('Não vamos')).toBe('false');
    });

    it('painel_erro_ao_triar_traz_a_linha_de_volta', async () => {
      triarCom(async () => {
        throw new ErroFonte('A API respondeu 500', 500);
      });
      await pronto();

      await tocar('Não vamos');
      expect(
        await noAviso().findByText('Não foi possível salvar a triagem. Ela voltou ao que era.'),
      ).toBeTruthy();
      expect(linhaDe(ESGOTO)).toBeTruthy();
      expect(marcada()).toBe(linhaDe(ESGOTO));
    });

    it('painel_409_de_edital_com_etapa_avisa_para_desfazer_a_etapa', async () => {
      triarCom(async () => {
        throw new ErroFonte('A API respondeu 409', 409);
      });
      await pronto();
      abrirAba('Acompanhando · 2');
      await tocar('Não vamos');
      expect(
        await noAviso().findByText(
          'Este edital tem etapa registrada: desfaça a etapa no edital antes de mudar a triagem.',
        ),
      ).toBeTruthy();
      expect(noAviso().queryByText(/Não foi possível salvar a triagem/)).toBeNull();
      expect(linhaDe('Adutora em Jundiaí')).toBeTruthy();
    });

    it('painel_edital_com_etapa_tem_a_triagem_travada_nos_botoes_e_nos_atalhos', async () => {
      const comEtapa = {...naReta, etapa: 'proposta_enviada'} as const;
      const triar = ecoar();
      mostrar(completo({secoes: [{chave: 'reta_final', total: 1, editais: [comEtapa]}]}), {triar});
      await pronto();
      abrirAba('Acompanhando · 1');
      expect(screen.getByText('Desfaça a etapa antes de mudar a triagem')).toBeTruthy();
      for (const key of ['p', 'a', 'n']) await tecla(key);
      await tocar('Não vamos');
      expect(triar).not.toHaveBeenCalled();
      expect(linhaDe('Adutora em Jundiaí')).toBeTruthy();
      expect(screen.queryByRole('region', {hidden: true})).toBeNull();
    });

    it('painel_nao_vamos_tambem_tira_a_linha_do_acompanhando', async () => {
      triarCom(ecoar());
      await pronto();
      abrirAba('Acompanhando · 2');
      await tocar('Não vamos');
      expect(linhaDe('Adutora em Jundiaí')).toBeNull();
      expect(marcada()).toBe(linhaDe('Reservatório em Recife'));
    });
  });

  describe('ver depois', () => {
    // Encerra em 5 dias (01/12): adiado, continua na fila pela regra dos 7 dias.
    const naSemana = edital({
      id_publico: 'pncp~3',
      objeto: 'Hidrometria em Santos',
      data_encerramento_proposta: '2026-12-01T08:00:00',
    });
    const comTres = () =>
      painel({secoes: [{chave: 'decidir', total: 3, editais: [proximo, naSemana, distante]}]});
    const adiarOk = () =>
      vi.fn<Fonte['adiar']>(async (_id, ate) => ({ate, por: 'ana', em: AGORA.toISOString()}));

    it('painel_ver_depois_pelo_botao_tira_o_edital_da_fila_e_o_desfazer_traz_de_volta', async () => {
      const adiar = adiarOk();
      const desfazerAdiar = vi.fn<Fonte['desfazerAdiar']>(async () => undefined);
      mostrar(painel(), {adiar, desfazerAdiar});
      await pronto();
      await tocar('Ver depois');
      await tocar('3 dias');
      expect(adiar).toHaveBeenCalledExactlyOnceWith('pncp~1', '2026-11-29');
      esgotoSaiuDaFila();
      expect(noAviso().getByText('Adiado até 29/11.')).toBeTruthy();

      await desfazer();
      expect(desfazerAdiar).toHaveBeenCalledExactlyOnceWith('pncp~1');
      expect(linhaDe(ESGOTO)).toBeTruthy();
      expect(linhas()).toHaveLength(2);
    });

    it('painel_tecla_d_adia_o_marcado_por_7_dias_uma_vez_so_com_a_tecla_segurada', async () => {
      const adiar = adiarOk();
      mostrar(painel(), {adiar});
      await pronto();
      await tecla('d');
      await act(async () => fireEvent.keyDown(document, {key: 'd', repeat: true}));
      expect(adiar).toHaveBeenCalledExactlyOnceWith('pncp~1', '2026-12-03');
      expect(linhaDe(ESGOTO)).toBeNull();
      expect(linhaDe(PERDAS)).toBeTruthy();
      expect(noAviso().getByText('Adiado até 03/12.')).toBeTruthy();
    });

    it('painel_tecla_d_com_o_foco_num_campo_de_texto_ou_em_edital_triado_nao_faz_nada', async () => {
      const adiar = adiarOk();
      mostrar(completo(), {adiar, triar: ecoar()});
      await pronto();
      const campo = document.body.appendChild(document.createElement('input'));
      campo.focus();
      await tecla('d', campo);
      campo.remove();
      expect(adiar).not.toHaveBeenCalled();
      // Triado agora: o "Ver depois" some da prévia e a tecla não adia.
      await tocar('Avaliando');
      expect(screen.queryByRole('button', {name: 'Ver depois'})).toBeNull();
      await tecla('d');
      // Na aba dos acompanhados (todos triados) também não.
      abrirAba('Acompanhando · 2');
      expect(screen.queryByRole('button', {name: 'Ver depois'})).toBeNull();
      await tecla('d');
      expect(adiar).not.toHaveBeenCalled();
    });

    it('painel_adiado_que_encerra_em_ate_7_dias_fica_na_fila_com_o_selo', async () => {
      mostrar(comTres(), {adiar: adiarOk()});
      await pronto();
      await tecla('j');
      await tecla('d');
      const linha = linhaDe('Hidrometria em Santos') as HTMLElement;
      expect(linha).toBeTruthy();
      expect(within(linha).getByText('adiado até 03/12')).toBeTruthy();
      expect(linhas()).toHaveLength(3);
      // A prévia mostra até quando e que ele continua na fila.
      expect(screen.getByText('Adiado até 03/12')).toBeTruthy();
      expect(screen.getByText(/continua na fila do Hoje/)).toBeTruthy();
    });

    it('painel_edital_que_voltou_adiado_da_api_mostra_o_selo_so_ele', async () => {
      const voltou = {...naSemana, adiado_ate: '2026-12-09'};
      mostrar(painel({secoes: [{chave: 'decidir', total: 2, editais: [voltou, proximo]}]}));
      await pronto();
      expect(
        within(linhaDe('Hidrometria em Santos') as HTMLElement).getByText('adiado até 09/12'),
      ).toBeTruthy();
      expect(within(linhaDe(ESGOTO) as HTMLElement).queryByText(/adiado até/)).toBeNull();
    });

    it('painel_adiado_que_foi_triado_e_voltou_a_sem_triagem_nao_mostra_mais_o_adiamento', async () => {
      const voltou = {...naSemana, adiado_ate: '2026-12-09'};
      mostrar(painel({secoes: [{chave: 'decidir', total: 1, editais: [voltou]}]}), {triar: ecoar()});
      await pronto();
      expect(screen.getByText('Adiado até 09/12')).toBeTruthy();
      await tocar('Avaliando');
      // "Desfazer" do aviso devolve o edital a "sem triagem": o servidor já apagou o adiamento.
      await desfazer();
      expect(pressionado('Avaliando')).toBe('false');
      expect(screen.queryByText(/adiado até/i)).toBeNull();
      expect(screen.getByRole('button', {name: 'Ver depois'})).toBeTruthy();
    });

    it('painel_falha_ao_adiar_traz_a_linha_de_volta_e_avisa', async () => {
      mostrar(painel(), {
        adiar: async () => {
          throw new ErroFonte('A API respondeu 500', 500);
        },
      });
      await pronto();
      await tecla('d');
      expect(
        await noAviso().findByText('Não foi possível salvar o "ver depois". Ele voltou ao que era.'),
      ).toBeTruthy();
      expect(linhaDe(ESGOTO)).toBeTruthy();
      expect(marcada()).toBe(linhaDe(ESGOTO));
    });
  });

  describe('atalhos de teclado', () => {
    it('painel_j_e_k_andam_pela_fila_sem_passar_das_pontas', async () => {
      mostrar(painel());
      await pronto();
      await tecla('k');
      expect(marcada()).toBe(linhaDe(ESGOTO));
      await tecla('j');
      expect(marcada()).toBe(linhaDe(PERDAS));
      expect(naPrevia()).toBe(PERDAS);
      await tecla('j');
      expect(marcada()).toBe(linhaDe(PERDAS));
      await tecla('k');
      expect(marcada()).toBe(linhaDe(ESGOTO));
    });

    it('painel_tecla_n_descarta_o_marcado_com_o_mesmo_aviso_dos_botoes', async () => {
      const triar = ecoar();
      const limparTriagem = vi.fn(async () => undefined);
      mostrar(painel(), {triar, limparTriagem});
      await pronto();
      await tecla('j');
      await tecla('n');
      expect(triar).toHaveBeenCalledExactlyOnceWith('sanepar~2', 'nao_vamos', undefined);
      expect(linhaDe(PERDAS)).toBeNull();
      expect(marcada()).toBe(linhaDe(ESGOTO));
      expect(noAviso().getByText('Marcado como Não vamos.')).toBeTruthy();

      await desfazer();
      expect(limparTriagem).toHaveBeenCalledWith('sanepar~2');
      expect(linhaDe(PERDAS)).toBeTruthy();
    });

    it('painel_teclas_p_e_a_triam_o_marcado_sem_tirar_a_linha', async () => {
      const triar = ecoar();
      mostrar(painel(), {triar});
      await pronto();
      await tecla('p');
      expect(triar).toHaveBeenLastCalledWith('pncp~1', 'participar', undefined);
      expect(pressionado('Vamos participar')).toBe('true');
      await tecla('a');
      expect(triar).toHaveBeenLastCalledWith('pncp~1', 'avaliando', undefined);
      expect(pressionado('Avaliando')).toBe('true');
      expect(linhas()).toHaveLength(2);
    });

    it('painel_tecla_n_com_o_foco_num_campo_de_texto_nao_faz_nada', async () => {
      const triar = ecoar();
      mostrar(painel(), {triar});
      await pronto();
      const campo = document.body.appendChild(document.createElement('input'));
      campo.focus();
      await tecla('n', campo);
      await tecla('j', campo);
      campo.remove();
      expect(triar).not.toHaveBeenCalled();
      expect(linhas()).toHaveLength(2);
      expect(marcada()).toBe(linhaDe(ESGOTO));
    });

    it('painel_fila_vazia_ou_aba_talvez_ignora_as_teclas', async () => {
      const triar = ecoar();
      mostrar(painel({secoes: []}), {triar});
      await pronto();
      for (const key of ['j', 'k', 'n', 'p', 'a']) await tecla(key);
      expect(triar).not.toHaveBeenCalled();
      cleanup();

      mostrar(painel(), {triar});
      await pronto();
      abrirAba('Talvez');
      await tecla('n');
      expect(triar).not.toHaveBeenCalled();
    });
  });

  describe('ordem', () => {
    const prefs = {
      prioridade: ['local', 'prazo', 'aderencia', 'valor'],
      disponiveis: ['prazo', 'valor', 'local'],
    } satisfies Awaited<ReturnType<Fonte['preferencias']>>;
    const seletor = () => screen.getByRole('combobox', {name: 'Ordem'});
    const porValorEmPrimeiro = () => {
      fireEvent.click(seletor());
      fireEvent.click(screen.getByRole('option', {name: 'Ordem: Valor'}));
    };
    const comPainel = (chamada: Fonte['painel'], parcial: Partial<Fonte> = {}) =>
      renderizar(<Painel />, {
        fonte: fonteFalsa({painel: chamada, preferencias: async () => prefs, ...parcial}),
      });

    it('painel_pede_a_ordem_da_preferencia_so_com_os_disponiveis', async () => {
      const chamada = vi.fn<Fonte['painel']>(async () => painel());
      comPainel(chamada);
      expect(await pronto()).toBeTruthy();
      expect(chamada).toHaveBeenCalledTimes(1);
      expect(chamada).toHaveBeenCalledWith(['local', 'prazo', 'valor']);
      expect(seletor().textContent).toContain('Ordem: Local');
    });

    it('painel_escolher_a_ordem_recarrega_com_a_ordem_nova', async () => {
      const chamada = vi.fn<Fonte['painel']>(async () => painel());
      const salvar = vi.fn<Fonte['salvarPrioridade']>(async prioridade => ({
        prioridade,
        disponiveis: prefs.disponiveis,
      }));
      comPainel(chamada, {salvarPrioridade: salvar});
      await pronto();
      porValorEmPrimeiro();
      await vi.waitFor(() => expect(chamada).toHaveBeenLastCalledWith(['valor', 'local', 'prazo']));
      expect(salvar).toHaveBeenCalledWith(['valor', 'local', 'prazo', 'aderencia']);
      expect(seletor().textContent).toContain('Ordem: Valor');
    });

    it('painel_trocar_a_ordem_mantem_a_fila_na_tela_ate_a_ordem_nova_chegar', async () => {
      const pendentes: (() => void)[] = [];
      const chamada = vi.fn<Fonte['painel']>(async ordem => {
        if (ordem?.[0] === 'valor') await new Promise<void>(ok => pendentes.push(ok));
        return painel();
      });
      comPainel(chamada, {salvarPrioridade: async prioridade => ({...prefs, prioridade})});
      const contador = await pronto();
      const linha = linhaDe(ESGOTO) as HTMLElement;
      const ocupado = () => linha.closest('[aria-busy]')?.getAttribute('aria-busy');
      expect(ocupado()).toBe('false');
      porValorEmPrimeiro();
      await vi.waitFor(() => expect(chamada).toHaveBeenLastCalledWith(['valor', 'local', 'prazo']));
      // O mesmo nó segue na tela (não desmontou) e nada de esqueleto: só marcado como ocupado.
      expect(contador.isConnected && linha.isConnected).toBe(true);
      expect(screen.queryByRole('status', {name: 'Carregando o painel'})).toBeNull();
      expect(ocupado()).toBe('true');
      // Os controles que o usuário acabou de tocar ficam fora da área ocupada.
      expect(seletor().closest('[aria-busy="true"]')).toBeNull();
      expect(aba('Decidir · 2').closest('[aria-busy="true"]')).toBeNull();
      await act(async () => pendentes.forEach(liberar => liberar()));
      await vi.waitFor(() => expect(ocupado()).toBe('false'));
      expect(contador.isConnected).toBe(true);
    });

    it('painel_erro_ao_salvar_volta_a_ordem_e_avisa', async () => {
      const chamada = vi.fn<Fonte['painel']>(async () => painel());
      comPainel(chamada, {
        salvarPrioridade: async () => {
          throw new ErroFonte('falhou', 500);
        },
      });
      await pronto();
      porValorEmPrimeiro();
      // O aviso só existe depois da falha: a região dos avisos ainda não está na tela.
      await vi.waitFor(() =>
        expect(noAviso().getByText(/Não foi possível salvar a ordem/)).toBeTruthy(),
      );
      await vi.waitFor(() => expect(chamada).toHaveBeenLastCalledWith(['local', 'prazo', 'valor']));
      expect(seletor().textContent).toContain('Ordem: Local');
    });

    it('painel_sem_preferencias_carrega_na_ordem_do_servidor', async () => {
      const chamada = vi.fn<Fonte['painel']>(async () => painel());
      comPainel(chamada, {
        preferencias: async () => {
          throw new ErroFonte('falhou', 500);
        },
      });
      expect(await pronto()).toBeTruthy();
      expect(chamada).toHaveBeenCalledTimes(1);
      expect(chamada).toHaveBeenCalledWith(undefined);
      expect(screen.queryByRole('combobox')).toBeNull();
    });
  });

  describe('talvez interesse', () => {
    const OLINDA = 'Sistema de esgotamento sanitário em Olinda';
    const talvez = (parcial: Partial<TalvezInteresse> = {}): TalvezInteresse => ({
      dias: 30,
      calculado_em: '2026-11-26T06:00:00-03:00',
      metodo: 'vizinho',
      rotulos: 4,
      itens: [
        {
          edital: edital({id_publico: 'pncp~9/2026', objeto: OLINDA, linhas: []}),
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
    const abrirCom = async (talvezInteresse: Fonte['talvezInteresse']) => {
      mostrar(painel(), {talvezInteresse});
      await pronto();
      abrirAba('Talvez');
    };

    it('painel_talvez_mostra_o_edital_e_o_parecido_com_links', async () => {
      await abrirCom(async () => talvez());
      expect(aba('Talvez').getAttribute('aria-checked')).toBe('true');
      const objeto = await screen.findByRole('link', {name: OLINDA});
      expect(objeto.getAttribute('href')).toBe(`/edital/${encodeURIComponent('pncp~9/2026')}`);
      const parecido = screen.getByRole('link', {name: 'Rede coletora de esgoto'});
      expect(parecido.getAttribute('href')).toBe(`/edital/${encodeURIComponent('pncp~1/2026')}`);
      expect(screen.getByText('Vamos participar')).toBeTruthy();
      expect(screen.getByText('alta (0,81)')).toBeTruthy();
      expect(screen.queryByText(/%/)).toBeNull();
      expect(
        screen.getByText(
          /^Fora das palavras do filtro, parecidos com o que já foi triado\. Comparados com 4 editais triados \(publicados nos últimos 30 dias, calculado em 26\/11\/2026 06:00\)\.$/,
        ),
      ).toBeTruthy();
      // A fila e a prévia saem da tela enquanto a aba está aberta.
      expect(linhas()).toHaveLength(0);
      expect(screen.queryByRole('button', {name: 'Não vamos'})).toBeNull();
    });

    it('painel_talvez_so_carrega_ao_abrir_a_aba', async () => {
      const chamada = vi.fn<Fonte['talvezInteresse']>(async () => talvez());
      mostrar(painel(), {talvezInteresse: chamada});
      await pronto();
      abrirAba('Acompanhando · 0');
      expect(chamada).not.toHaveBeenCalled();
      abrirAba('Talvez');
      expect(await screen.findByRole('link', {name: OLINDA})).toBeTruthy();
      expect(chamada).toHaveBeenCalledTimes(1);

      // Voltar para a fila tira a tabela e traz as linhas de novo.
      abrirAba('Decidir · 2');
      expect(screen.queryByRole('link', {name: OLINDA})).toBeNull();
      expect(marcada()).toBe(linhaDe(ESGOTO));
    });

    it('painel_talvez_com_sementes_e_sem_calculo', async () => {
      await abrirCom(async () => talvez({metodo: 'sementes', rotulos: 0, itens: []}));
      expect(
        await screen.findByText(/Ainda sem triagem: comparados com os editais que o filtro pega/),
      ).toBeTruthy();
      expect(screen.getByText('Nada parecido fora do filtro agora.')).toBeTruthy();
      cleanup();

      await abrirCom(async () => talvez({metodo: 'sementes', rotulos: 2, itens: []}));
      expect(
        await screen.findByText(
          /Comparados com 2 editais triados e, com peso menor, com os que o filtro pega/,
        ),
      ).toBeTruthy();
      cleanup();

      await abrirCom(async () => talvez({calculado_em: null, metodo: null, itens: []}));
      expect(await screen.findByText('A lista ainda não foi calculada.')).toBeTruthy();
    });

    it('painel_talvez_erro_nao_derruba_o_painel', async () => {
      const chamada = vi
        .fn<Fonte['talvezInteresse']>()
        .mockRejectedValueOnce(new Error('rede'))
        .mockResolvedValueOnce(talvez());
      await abrirCom(chamada);
      expect(
        await screen.findByText('Não foi possível carregar o talvez interesse'),
      ).toBeTruthy();
      expect(screen.getByRole('link', {name: '3 para decidir'})).toBeTruthy();
      fireEvent.click(screen.getByRole('button', {name: 'Tentar de novo'}));
      expect(await screen.findByRole('link', {name: OLINDA})).toBeTruthy();
      expect(chamada).toHaveBeenCalledTimes(2);
    });
  });
});
