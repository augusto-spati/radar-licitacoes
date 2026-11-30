// @vitest-environment jsdom
import {cleanup, screen, within} from '@testing-library/react';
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
  amostras: 5,
  pessoas_fisicas: 1,
  poucas_amostras: false,
  concorrentes: [
    {
      nome: 'Alfa Saneamento',
      porte: 'EPP',
      vitorias: 3,
      desconto_mediano: '0.2',
      descontos: 3,
      ultimo: contrato('pncp~a3', '0.2'),
    },
    {
      nome: 'Beta Obras',
      porte: null,
      vitorias: 1,
      desconto_mediano: null,
      descontos: 1,
      ultimo: {...contrato('tce_pe~9', null), origem: 'TCE-PE', data: null},
    },
  ],
  incumbente: {
    nome: 'Gama Hidro',
    porte: 'ME',
    contrato: contrato('pncp~o3', '0.15'),
    na_faixa: false,
  },
  concentracao: {
    amostras: 6,
    pessoas_fisicas: 0,
    maiores: ['Beta Obras'],
    maior_participacao: '0.5',
    hhi: '0.375',
    poucas_amostras: false,
  },
  ...parcial,
});

const SEM_CONCENTRACAO = {
  amostras: 2,
  pessoas_fisicas: 0,
  maiores: [],
  maior_participacao: null,
  hhi: null,
  poucas_amostras: true,
};

const montar = (c: Historico['concorrencia']) =>
  renderizar(<ConcorrentesProvaveis concorrencia={c} />, {fonte: fonteFalsa()});

describe('ConcorrentesProvaveis', () => {
  afterEach(cleanup);

  it('mostra recorte, último vencedor do órgão, concentração e a tabela com o n', () => {
    montar(concorrencia());
    expect(screen.getByRole('heading', {level: 3, name: 'Concorrentes prováveis'})).toBeTruthy();
    expect(
      screen.getByText(
        'Perdas, SP, estimado de R$ 500 mil a R$ 1,50 mi · 5 contratações com vencedor, ' +
          'todos os órgãos (1 de pessoa física, não listada)',
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        'Último vencedor do órgão nesta linha: Gama Hidro (SAAE Ficticio, resultado em ' +
          '10/05/2026, homologado R$ 800 mil, desconto 15%)',
      ),
    ).toBeTruthy();
    expect(screen.getByText('fora da faixa de valor')).toBeTruthy();
    expect(
      screen.getByText(
        'Concentração no órgão: Beta Obras levou 50% de 6 vitórias de empresa · ' +
          'HHI 0,38 (1 = um fornecedor só)',
      ),
    ).toBeTruthy();
    expect(screen.getByRole('table', {name: 'Concorrentes prováveis'})).toBeTruthy();
    expect(screen.getByRole('columnheader', {name: 'Desconto mediano'})).toBeTruthy();
    expect(screen.getByRole('cell', {name: 'Alfa Saneamento'})).toBeTruthy();
    expect(screen.getByRole('cell', {name: '20% (n=3)'})).toBeTruthy();
    expect(screen.getByRole('cell', {name: '— (n=1)'})).toBeTruthy();
    // O último contrato em colunas: órgão (com a fonte, se não for o PNCP), data, valor, desconto.
    const textos = (nome: string) =>
      within(screen.getByRole('cell', {name: nome}).closest('tr')!)
        .getAllByRole('cell')
        .map(c => c.textContent);
    expect(textos('Alfa Saneamento')).toEqual([
      'Alfa Saneamento',
      '3',
      '20% (n=3)',
      'SAAE Ficticio',
      '10/05/2026',
      'R$ 800 mil',
      '20%',
    ]);
    expect(textos('Beta Obras')).toEqual([
      'Beta Obras',
      '1',
      '— (n=1)',
      'TCE-PESAAE Ficticio',
      '—',
      'R$ 800 mil',
      '—',
    ]);
    expect(screen.getAllByRole('columnheader').map(c => c.textContent)).toEqual([
      'Empresa',
      'Vitórias',
      'Desconto mediano',
      'Último contrato',
      'Resultado',
      'Homologado',
      'Desconto',
    ]);
    expect(screen.queryByText('poucas amostras')).toBeNull();
  });

  it('empate na concentração nomeia os dois', () => {
    montar(
      concorrencia({
        concentracao: {
          ...SEM_CONCENTRACAO,
          amostras: 6,
          maiores: ['Alfa Saneamento', 'Beta Obras'],
          maior_participacao: '0.5',
          hhi: '0.5',
          poucas_amostras: false,
        },
      }),
    );
    expect(
      screen.getByText(
        'Concentração no órgão: empate entre Alfa Saneamento e Beta Obras, com 50% cada ' +
          'de 6 vitórias de empresa · HHI 0,5 (1 = um fornecedor só)',
      ),
    ).toBeTruthy();
  });

  it('poucas amostras, sem valor, sem incumbente, sem concentração e sem empresas', () => {
    montar(
      concorrencia({
        valor_minimo: null,
        valor_maximo: null,
        linhas: [],
        amostras: 3,
        pessoas_fisicas: 3,
        poucas_amostras: true,
        concorrentes: [],
        incumbente: null,
        concentracao: SEM_CONCENTRACAO,
      }),
    );
    expect(
      screen.getByText(
        'todas as linhas, SP, qualquer valor · 3 contratações com vencedor, todos os órgãos ' +
          '(3 de pessoa física, não listadas)',
      ),
    ).toBeTruthy();
    expect(screen.getAllByText('poucas amostras')).toHaveLength(1);
    expect(screen.getByText('Nenhuma empresa venceu no recorte.')).toBeTruthy();
    expect(screen.queryByText(/Último vencedor do órgão/)).toBeNull();
    expect(screen.queryByText(/Concentração no órgão/)).toBeNull();
  });

  it('sem dossiê não mostra nada', () => {
    montar(null);
    expect(screen.queryByText('Concorrentes prováveis')).toBeNull();
  });
});
