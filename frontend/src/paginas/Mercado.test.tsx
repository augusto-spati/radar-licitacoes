// @vitest-environment jsdom
import {cleanup, fireEvent, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {Fonte} from '../dados/fonte';
import {fonteFalsa, municipioMercado, renderizar} from '../testes/apoio';
import {Mercado} from './Mercado';

afterEach(cleanup);

const abrir = (mercado: Fonte['mercado'], endereco = '/mercado') =>
  renderizar(<Mercado />, {fonte: fonteFalsa({mercado}), endereco, padrao: '/mercado'});

const resposta = () => ({
  total: 2,
  municipios: [
    municipioMercado(),
    municipioMercado({
      codigo_ibge: 4199903,
      uf: 'PR',
      municipio: 'Porto Imaginário',
      sigla_prestador: null,
      prestador: 'Concessionária Imaginária',
      perdas_distribuicao: null,
      hidrometracao: '95',
      populacao_atendida: 880000,
      termino_delegacao: null,
      potencial: null,
    }),
  ],
});

describe('Mercado', () => {
  it('mostra a tabela com os indicadores formatados', async () => {
    const mercado = vi.fn<Fonte['mercado']>(async () => resposta());
    abrir(mercado);

    const linha = (await screen.findByText('Holambra/SP')).closest('tr');
    expect(linha).not.toBeNull();
    const celulas = within(linha as HTMLElement);
    expect(celulas.getByText('SAAE-EX')).toBeTruthy();
    expect(celulas.getByText('49%')).toBeTruthy();
    expect(celulas.getByText('520 l/lig/dia')).toBeTruthy();
    expect(celulas.getByText('72%')).toBeTruthy();
    expect(celulas.getByText('240 mil')).toBeTruthy();
    expect(celulas.getByText('06/2028')).toBeTruthy();
    expect(celulas.getByText('3 (1 abertos)')).toBeTruthy();
    expect(screen.getByText('Porto Imaginário/PR')).toBeTruthy();
    expect(screen.getByText('880 mil')).toBeTruthy();
    expect(screen.getByText('2 municípios')).toBeTruthy();
    expect(mercado).toHaveBeenCalledWith({ufs: [], ordenar: 'potencial'});
  });

  it('lê UF, ordem e vencimento da URL', async () => {
    const mercado = vi.fn<Fonte['mercado']>(async () => resposta());
    abrir(mercado, '/mercado?uf=PR&uf=XX&ordenar=hidrometracao&vence=5');

    await screen.findByText('Holambra/SP');
    expect(mercado).toHaveBeenCalledWith({ufs: ['PR'], ordenar: 'hidrometracao', venceEmAnos: 5});
  });

  it('clicar no cabeçalho troca a ordem na URL', async () => {
    abrir(async () => resposta());

    await screen.findByText('Holambra/SP');
    fireEvent.click(screen.getByRole('button', {name: /Perdas/}));

    expect(screen.getByLabelText('endereço').textContent).toBe('/mercado?ordenar=perdas');
  });

  it('o botão de vencimento entra na URL', async () => {
    abrir(async () => resposta());

    await screen.findByText('Holambra/SP');
    fireEvent.click(screen.getByRole('button', {name: 'Delegação vence em até 5 anos'}));

    expect(screen.getByLabelText('endereço').textContent).toBe('/mercado?vence=5');
  });

  it('sem indicadores mostra o vazio, e a falha oferece tentar de novo', async () => {
    abrir(async () => ({total: 0, municipios: []}));
    expect(await screen.findByText('Sem indicadores para esse recorte')).toBeTruthy();
    cleanup();

    abrir(async () => {
      throw new Error('fora do ar');
    });
    expect(await screen.findByText('Não foi possível carregar o mercado')).toBeTruthy();
  });
});
