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
  casamento: 'publicado',
  edital_id: 'pncp~04691691000178-1-000010/2027',
};
const possivel: ItemVaiSair = {
  ...ITENS[1],
  id: 'possivel',
  descricao: 'Item com possível edital',
  casamento: 'possivel',
  edital_id: 'pncp~04691691000178-1-000011/2027',
};
const semUf: ItemVaiSair = {...ITENS[2], id: 'sem-uf', descricao: 'Item federal', uf: null, municipio: null};
const endereco = () => screen.getByRole('status', {name: 'endereço'}).textContent;

function montar(itens: ItemVaiSair[], endereco = '/vai-sair', total = itens.length) {
  const pedidos: FiltrosVaiSair[] = [];
  const fonte = fonteFalsa({
    vaiSair: async f => {
      pedidos.push(f);
      return {
        lido_em: '2026-11-28T04:12:00-03:00',
        meses: f.meses,
        total,
        truncado: total > itens.length,
        itens,
      };
    },
  });
  renderizar(<VaiSair />, {fonte, endereco, padrao: '/vai-sair'});
  return pedidos;
}

describe('VaiSair', () => {
  it('mostra os itens em tabela, com órgão, mês, valor e situação', async () => {
    const pedidos = montar([...ITENS, publicado, possivel, semUf]);

    expect(await screen.findByText(/Obras de Setorização/)).toBeTruthy();
    expect(screen.getAllByRole('row')).toHaveLength(ITENS.length + 4); // + cabeçalho
    expect(screen.getAllByText('São José do Rio Preto/SP').length).toBeGreaterThan(0);
    expect(screen.getByText('UF desconhecida')).toBeTruthy();
    expect(screen.getAllByText('03/2027')).toHaveLength(2);
    expect(screen.getAllByText('R$ 5,68 mi')).toHaveLength(2);
    // Sem descrição no PCA: a classificação do catálogo no lugar.
    expect(screen.getAllByText('SERVIÇOS DE SANEAMENTO E SERVIÇOS SIMILARES').length).toBe(1);
    const link = screen.getByRole('link', {name: 'edital publicado'});
    expect(link.getAttribute('href')).toBe('/edital/pncp~04691691000178-1-000010%2F2027');
    // Na dúvida o item fica, com o link para conferir.
    expect(screen.getByRole('link', {name: 'possível edital'}).getAttribute('href')).toBe(
      '/edital/pncp~04691691000178-1-000011%2F2027',
    );
    expect(pedidos[0]).toEqual({meses: 12, ufs: []});
  });

  it('período, UF, linha e "só previstos" vão para a URL e para a API', async () => {
    const pedidos = montar(ITENS, '/vai-sair?meses=6&uf=PR&linha=redes');

    expect(await screen.findByText(/implantação de redes/)).toBeTruthy();
    expect(pedidos.at(-1)).toEqual({meses: 6, ufs: ['PR'], linha: 'redes'});

    fireEvent.click(screen.getByRole('button', {name: '24 meses'}));
    expect(endereco()).toContain('meses=24');
    await vi.waitFor(() => expect(pedidos.at(-1)?.meses).toBe(24));

    fireEvent.click(screen.getByRole('button', {name: 'Só os que ainda não viraram edital'}));
    expect(endereco()).toContain('previstos=true');
    await vi.waitFor(() => expect(pedidos.at(-1)?.previstos).toBe(true));
  });

  it('avisa quando a API cortou a lista', async () => {
    montar(ITENS, '/vai-sair', 1500);
    expect(await screen.findByText(/^1500 itens/)).toBeTruthy();
    expect(screen.getByText(/Mostrando os 4 primeiros de 1500/)).toBeTruthy();
  });

  it('baixa o CSV do que está na tela', async () => {
    const criar = vi.fn(() => 'blob:x');
    vi.stubGlobal('URL', {...URL, createObjectURL: criar, revokeObjectURL: vi.fn()});
    const clique = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    montar(ITENS);
    await screen.findByText(/Obras de Setorização/);

    fireEvent.click(screen.getByRole('button', {name: 'Exportar CSV'}));

    expect(criar).toHaveBeenCalledOnce();
    expect(clique).toHaveBeenCalledOnce();
    clique.mockRestore();
    vi.unstubAllGlobals();
  });

  it('sem itens, diz que não há nada previsto e desliga o CSV', async () => {
    montar([]);
    expect(await screen.findByText('Nada previsto com esses filtros')).toBeTruthy();
    const botao = screen.getByRole('button', {name: 'Exportar CSV'});
    expect(botao.getAttribute('aria-disabled') === 'true' || botao.hasAttribute('disabled')).toBe(
      true,
    );
  });

  it('a aba "Vai sair" vem marcada entre as de prospecção', async () => {
    montar([]);
    expect(await screen.findByRole('link', {name: 'Vai sair', current: true})).toBeTruthy();
    expect(screen.getByRole('link', {name: 'Mercado'}).getAttribute('aria-current')).toBeNull();
  });
});
