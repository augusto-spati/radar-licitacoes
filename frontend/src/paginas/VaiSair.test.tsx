// @vitest-environment jsdom
import {fireEvent, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import exemplo from '../dados/exemplo-vai-sair.json';
import type {FiltrosVaiSair} from '../dados/fonte';
import type {ItemVaiSair} from '../dados/tipos';
import {fixarRelogio, fonteFalsa, renderizar} from '../testes/apoio';
import {VaiSair} from './VaiSair';

fixarRelogio(new Date('2026-11-29T12:00:00-03:00'));

const ITENS = exemplo.itens as ItemVaiSair[];
const publicado: ItemVaiSair = {
  ...ITENS[0],
  id: 'publicado',
  descricao: 'Pesquisa de vazamento publicada',
  publicado: true,
  edital_id: 'pncp~04691691000178-1-000010/2027',
};
const endereco = () => screen.getByRole('status', {name: 'endereço'}).textContent;

function montar(itens: ItemVaiSair[], endereco = '/vai-sair') {
  const pedidos: FiltrosVaiSair[] = [];
  const fonte = fonteFalsa({
    vaiSair: async f => {
      pedidos.push(f);
      return {lido_em: '2026-11-28T04:12:00-03:00', meses: f.meses, itens};
    },
  });
  renderizar(<VaiSair />, {fonte, endereco, padrao: '/vai-sair'});
  return pedidos;
}

describe('VaiSair', () => {
  it('mostra os itens em tabela, com órgão, mês, valor e situação', async () => {
    const pedidos = montar([...ITENS, publicado]);

    expect(await screen.findByText(/Obras de Setorização/)).toBeTruthy();
    expect(screen.getAllByRole('row')).toHaveLength(ITENS.length + 2); // + cabeçalho
    expect(screen.getAllByText('São José do Rio Preto/SP').length).toBeGreaterThan(0);
    expect(screen.getAllByText('03/2027')).toHaveLength(2);
    expect(screen.getAllByText('R$ 5,68 mi')).toHaveLength(2);
    // Sem descrição no PCA: a classificação do catálogo no lugar.
    expect(screen.getAllByText('SERVIÇOS DE SANEAMENTO E SERVIÇOS SIMILARES').length).toBe(1);
    const link = screen.getByRole('link', {name: 'edital publicado'});
    expect(link.getAttribute('href')).toBe(
      '/edital/pncp~04691691000178-1-000010%2F2027',
    );
    expect(pedidos[0]).toEqual({meses: 12, ufs: []});
  });

  it('período e UF vão para a URL e para a API; linha e "só previstos" filtram na tela', async () => {
    const pedidos = montar([...ITENS, publicado], '/vai-sair?meses=6&uf=PR&linha=redes');

    expect(await screen.findByText(/implantação de redes/)).toBeTruthy();
    expect(pedidos.at(-1)).toEqual({meses: 6, ufs: ['PR']});
    expect(screen.queryByText(/Obras de Setorização/)).toBeNull();

    fireEvent.click(screen.getByRole('button', {name: '24 meses'}));
    expect(endereco()).toContain('meses=24');
    await vi.waitFor(() => expect(pedidos.at(-1)?.meses).toBe(24));
  });

  it('"só os que ainda não viraram edital" esconde os publicados', async () => {
    montar([ITENS[0], publicado]);
    expect(await screen.findByText('Pesquisa de vazamento publicada')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', {name: 'Só os que ainda não viraram edital'}));

    expect(screen.queryByText('Pesquisa de vazamento publicada')).toBeNull();
    expect(screen.getByText(/Obras de Setorização/)).toBeTruthy();
  });

  it('baixa o CSV do que está na tela', async () => {
    const criar = vi.fn(() => 'blob:x');
    vi.stubGlobal('URL', {...URL, createObjectURL: criar, revokeObjectURL: vi.fn()});
    const clique = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    montar(ITENS);
    await screen.findByText(/Obras de Setorização/);

    fireEvent.click(screen.getByRole('button', {name: 'Baixar CSV'}));

    expect(criar).toHaveBeenCalledOnce();
    expect(clique).toHaveBeenCalledOnce();
    clique.mockRestore();
    vi.unstubAllGlobals();
  });

  it('sem itens, diz que não há nada previsto e desliga o CSV', async () => {
    montar([]);
    expect(await screen.findByText('Nada previsto com esses filtros')).toBeTruthy();
    const botao = screen.getByRole('button', {name: 'Baixar CSV'});
    expect(botao.getAttribute('aria-disabled') === 'true' || botao.hasAttribute('disabled')).toBe(
      true,
    );
  });
});
