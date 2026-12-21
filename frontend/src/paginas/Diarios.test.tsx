// @vitest-environment jsdom
import {cleanup, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import {ATRIBUICAO_DIARIOS} from '../dados/formatos';
import type {AvisoDiario, AvisosDiario} from '../dados/tipos';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {DIAS_DIARIOS, Diarios} from './Diarios';

afterEach(cleanup);


function aviso(parcial: Partial<AvisoDiario> = {}): AvisoDiario {
  return {
    id: 1,
    municipio: 'Valinhos',
    territorio_ibge: '3556206',
    uf: 'SP',
    data_diario: '2026-11-19',
    linha: 'redes',
    termo: 'adutora',
    tipo: 'aviso_licitacao',
    orgao: 'DAEV',
    orgao_cnpj: null,
    url_diario: 'https://data.queridodiario.ok.org.br/3556206/2026-11-19/x.pdf',
    processo: '485/2026',
    modalidade: 'Concorrência eletrônica',
    numero_modalidade: '08/2026',
    numero_contrato: null,
    data_sessao: '2026-12-15',
    edital_objeto: null,
    edital_id_publico: null,
    casamento: null,
    primeiro_visto_em: '2026-11-29T12:00:00-03:00',
    ...parcial,
  };
}

const mostrar = (avisos: AvisoDiario[], pedidos: number[] = [], cortada = false) =>
  renderizar(<Diarios />, {
    fonte: fonteFalsa({
      avisosDiario: async (dias): Promise<AvisosDiario> => {
        pedidos.push(dias);
        return {...ATRIBUICAO_DIARIOS, dias, cortada, avisos};
      },
    }),
  });

describe('Diarios', () => {
  it('mostra os avisos em tabela com o diário, o ato e a atribuição', async () => {
    const pedidos: number[] = [];
    mostrar([aviso()], pedidos);
    expect(await screen.findByRole('heading', {level: 1, name: 'Diários oficiais'})).toBeTruthy();
    const tabela = await screen.findByRole('table');
    expect(within(tabela).getByText('19/11/2026')).toBeTruthy();
    expect(within(tabela).getByText('Valinhos/SP · DAEV')).toBeTruthy();
    expect(within(tabela).getByText('Aviso de licitação')).toBeTruthy();
    expect(
      within(tabela).getByText('Concorrência eletrônica 08/2026 · processo 485/2026'),
    ).toBeTruthy();
    expect(within(tabela).getByText('15/12/2026')).toBeTruthy();
    expect(within(tabela).getByText('Redes: “adutora”')).toBeTruthy();
    const diario = within(tabela).getByRole('link', {name: /Diário/});
    expect(diario.getAttribute('href')).toBe(aviso().url_diario);
    expect(within(tabela).queryByRole('link', {name: 'Edital'})).toBeNull();
    expect(document.body.textContent).toContain(ATRIBUICAO_DIARIOS.atribuicao);
    expect(document.body.textContent).toContain(ATRIBUICAO_DIARIOS.nota);
    expect(
      screen.getByRole('link', {name: /termos da licença/}).getAttribute('href'),
    ).toBe(ATRIBUICAO_DIARIOS.licenca_url);
    expect(screen.queryByText(/mais recentes/)).toBeNull();
    expect(pedidos).toEqual([DIAS_DIARIOS]);
  });

  it('aviso casado leva ao edital do mesmo ato', async () => {
    mostrar([aviso({edital_id_publico: 'pncp~4624/2026', casamento: 'processo'})]);
    const link = await screen.findByRole('link', {name: 'Edital'});
    expect(link.getAttribute('href')).toBe('/edital/pncp~4624%2F2026');
  });

  it('sem avisos mostra o vazio e mantém a atribuição', async () => {
    mostrar([]);
    expect(await screen.findByText('Nenhum aviso nos diários')).toBeTruthy();
    expect(screen.getByRole('link', {name: /queridodiario\.ok\.org\.br/})).toBeTruthy();
  });

  it('a aba "Diários oficiais" vem marcada entre as de prospecção', async () => {
    mostrar([]);
    expect(await screen.findByRole('link', {name: 'Diários oficiais', current: true})).toBeTruthy();
    expect(screen.getByRole('link', {name: 'Vai sair'}).getAttribute('href')).toBe('/vai-sair');
  });

  it('erro ao carregar oferece tentar de novo', async () => {
    renderizar(<Diarios />, {
      fonte: fonteFalsa({
        avisosDiario: async () => {
          throw new Error('A API respondeu 500');
        },
      }),
    });
    expect(await screen.findByText('Não foi possível carregar os avisos')).toBeTruthy();
    expect(screen.getByRole('button', {name: 'Tentar de novo'})).toBeTruthy();
  });

  it('lista cortada avisa que há mais avisos', async () => {
    mostrar([aviso()], [], true);
    expect(
      await screen.findByText('Mostrando os 1 mais recentes: há mais avisos no período.'),
    ).toBeTruthy();
  });

  it('sem edital casado, mostra ver no diário (nenhum texto do diário)', async () => {
    mostrar([aviso()]);
    expect(await screen.findByText('Objeto: ver no diário')).toBeTruthy();
  });

  it('casado, mostra o objeto do edital', async () => {
    mostrar([
      aviso({
        edital_id_publico: 'pncp~1/2026',
        casamento: 'processo',
        edital_objeto: 'Execução de adutora (objeto do PNCP)',
      }),
    ]);
    expect(await screen.findByText('Execução de adutora (objeto do PNCP)')).toBeTruthy();
  });
});
