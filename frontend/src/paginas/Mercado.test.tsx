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
  total: 4,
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
    municipioMercado({
      codigo_ibge: 4199904,
      uf: 'PR',
      municipio: 'Bloco Fictício',
      sigla_prestador: 'PR',
      prestador: 'Companhia Fictícia',
      termino_generico: true,
      perdas_estimadas: true,
      potencial: 40,
    }),
    municipioMercado({
      codigo_ibge: 3599905,
      municipio: 'Vencida Fictícia',
      sigla_prestador: 'A; B',
      termino_delegacao: '2023-05-01',
      delegacao_vencida: true,
    }),
  ],
});

describe('Mercado', () => {
  it('mostra a tabela com os indicadores formatados', async () => {
    const mercado = vi.fn<Fonte['mercado']>(async () => resposta());
    abrir(mercado);

    const linha = (await screen.findAllByText('Holambra/SP'))[0].closest('tr');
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
    expect(screen.getByText('4 municípios')).toBeTruthy();
    expect(screen.getByText('dados insuficientes')).toBeTruthy();
    expect(screen.getByText('Companhia Fictícia')).toBeTruthy();
    expect(screen.getByText('data do contrato do prestador (genérica)')).toBeTruthy();
    expect(screen.getByText('40 (perdas estimadas)')).toBeTruthy();
    expect(screen.getByText('vários prestadores')).toBeTruthy();
    expect(screen.getByText('vencida em 2023? confirmar renovação')).toBeTruthy();
    expect(screen.getByText(/Fonte: SINISA 2023 — Ministério das Cidades/)).toBeTruthy();
    expect(screen.getByRole('link', {name: 'resultados do SINISA'})).toBeTruthy();
    expect(screen.getByText(/nota de potencial calculada pelo Radar/)).toBeTruthy();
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
    fireEvent.click(screen.getByRole('button', {name: /^Perdas/}));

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

  it('a aba "Mercado" vem marcada entre as de prospecção', async () => {
    abrir(async () => resposta());
    const abas = within(screen.getByRole('navigation', {name: 'Tabs'}));
    expect(abas.getByRole('link', {current: true}).getAttribute('href')).toBe('/mercado');
    expect(abas.getAllByRole('link')).toHaveLength(4);
    expect(await screen.findByRole('table')).toBeTruthy();
  });
});
