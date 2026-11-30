// @vitest-environment jsdom
import {cleanup, screen} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import type {Historico} from '../dados/tipos';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {ConcorrentesProvaveis} from './ConcorrentesProvaveis';

type Concorrencia = NonNullable<Historico['concorrencia']>;

// Nomes fictícios.
const contrato = (id: string, desconto: string | null) => ({
  id_publico: id,
  orgao_nome: 'SAAE Ficticio',
  data: '2026-05-10T08:00:00-03:00',
  valor_homologado: '800000',
  desconto,
  origem: 'PNCP' as const,
});

const concorrencia = (parcial: Partial<Concorrencia> = {}): Concorrencia => ({
  linhas: ['perdas'],
  uf: 'SP',
  valor_minimo: '500000.00',
  valor_maximo: '1500000.00',
  amostras: 4,
  poucas_amostras: false,
  concorrentes: [
    {
      nome: 'Alfa Saneamento',
      porte: 'EPP',
      vitorias: 3,
      desconto_mediano: '0.2',
      ultimo: contrato('pncp~a3', '0.2'),
    },
    {
      nome: 'Beta Obras',
      porte: null,
      vitorias: 1,
      desconto_mediano: null,
      ultimo: {...contrato('tce_pe~9', null), origem: 'TCE-PE', data: null},
    },
  ],
  incumbente: {nome: 'Gama Hidro', porte: 'ME', contrato: contrato('pncp~o3', '0.15')},
  concentracao: {
    amostras: 4,
    maior_nome: 'Beta Obras',
    maior_participacao: '0.5',
    hhi: '0.375',
    poucas_amostras: false,
  },
  ...parcial,
});

const montar = (c: Historico['concorrencia']) =>
  renderizar(<ConcorrentesProvaveis concorrencia={c} />, {fonte: fonteFalsa()});

describe('ConcorrentesProvaveis', () => {
  afterEach(cleanup);

  it('mostra recorte, incumbente, concentração e a tabela', () => {
    montar(concorrencia());
    expect(screen.getByRole('heading', {level: 3, name: 'Concorrentes prováveis'})).toBeTruthy();
    expect(
      screen.getByText(
        'Perdas, SP, estimado de R$ 500 mil a R$ 1,50 mi · 4 contratações com vencedor, ' +
          'todos os órgãos',
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        'Última contratação parecida do órgão: Gama Hidro ' +
          '(SAAE Ficticio, 10/05/2026, R$ 800 mil, desconto 15%)',
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        'Concentração no órgão: Beta Obras levou 50% de 4 contratações · ' +
          'HHI 0,38 (1 = um fornecedor só)',
      ),
    ).toBeTruthy();
    expect(screen.getByRole('columnheader', {name: 'Desconto mediano'})).toBeTruthy();
    expect(screen.getByRole('cell', {name: 'Alfa Saneamento'})).toBeTruthy();
    expect(screen.getByRole('cell', {name: '20%'})).toBeTruthy();
    expect(screen.getByRole('cell', {name: 'SAAE Ficticio, R$ 800 mil, fonte TCE-PE'})).toBeTruthy();
    expect(screen.queryByText('poucas amostras')).toBeNull();
  });

  it('poucas amostras, sem valor, sem incumbente e sem vencedores', () => {
    montar(
      concorrencia({
        valor_minimo: null,
        valor_maximo: null,
        linhas: [],
        amostras: 1,
        poucas_amostras: true,
        concorrentes: [],
        incumbente: null,
        concentracao: {
          amostras: 0,
          maior_nome: null,
          maior_participacao: null,
          hhi: null,
          poucas_amostras: true,
        },
      }),
    );
    expect(
      screen.getByText(
        'todas as linhas, SP, qualquer valor · 1 contratação com vencedor, todos os órgãos',
      ),
    ).toBeTruthy();
    expect(screen.getAllByText('poucas amostras')).toHaveLength(1);
    expect(screen.getByText('Nenhum vencedor no recorte.')).toBeTruthy();
    expect(screen.queryByText(/Última contratação parecida/)).toBeNull();
    expect(screen.queryByText(/Concentração no órgão/)).toBeNull();
  });

  it('sem dossiê não mostra nada', () => {
    montar(null);
    expect(screen.queryByText('Concorrentes prováveis')).toBeNull();
  });
});
