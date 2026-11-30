// @vitest-environment jsdom
import {cleanup, fireEvent, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {LinhaPlanilha, Planilha} from '../dados/tipos';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {PlanilhaEdital, csvDaPlanilha} from './PlanilhaEdital';

afterEach(cleanup);

const ID = 'pncp~44239770000167-1-000172/2026';

const linha = (ordem: number, total: string, classe: LinhaPlanilha['classe'], acum: string) =>
  ({
    ordem,
    item: `1.${ordem}`,
    codigo_referencia: '90701',
    fonte_referencia: 'SINAPI',
    data_base: null,
    secao: null,
    descricao: ordem === 2 ? 'Tubo PVC; "DN 150"' : `Serviço ${ordem}`,
    unidade: 'm',
    quantidade: '10.00',
    preco_sem_bdi: null,
    preco_unitario: String(Number(total) / 10),
    preco_total: total,
    bdi: null,
    conferida: true,
    servico: null,
    pagina_documento: 1,
    percentual: '0',
    percentual_acumulado: acum,
    classe,
  }) satisfies LinhaPlanilha;

const PLANILHA: Planilha = {
  status: 'extraida',
  documento: 'Planilha Orçamentária.pdf',
  metodo: 'deterministico',
  total_linhas: 3,
  linhas_conferidas: 3,
  linhas_com_servico: 1,
  total_planilha: '1000',
  valor_estimado: '1000',
  razao_estimado: '1.0000',
  confere_estimado: true,
  abc: [
    {classe: 'A', linhas: 1, valor: '850', percentual: '0.8500'},
    {classe: 'B', linhas: 1, valor: '100', percentual: '0.1000'},
    {classe: 'C', linhas: 1, valor: '50', percentual: '0.0500'},
  ],
  bdis: [{bdi: '0.2484', linhas: 3}],
  pagina: 1,
  paginas: 1,
  por_pagina: 500,
  linhas: [linha(1, '850', 'A', '0.8500'), linha(2, '100', 'B', '0.9500'), linha(3, '50', 'C', '1.0000')],
};

const montar = (planilha: Planilha | null) =>
  renderizar(<PlanilhaEdital id={ID} />, {fonte: fonteFalsa({planilha: async () => planilha})});

describe('PlanilhaEdital', () => {
  it('mostra totais, ABC e as linhas; o filtro de classe corta a tabela', async () => {
    montar(PLANILHA);

    expect(await screen.findByText('Serviço 1')).toBeTruthy();
    expect(screen.getByText(/100% do estimado de R\$ 1 mil \(confere\)/)).toBeTruthy();
    expect(screen.getByText(/Curva ABC: A: 1 linha \(85%\)/)).toBeTruthy();
    expect(screen.getByText(/BDI declarado 24,8% em 3 de 3 linhas/)).toBeTruthy();
    expect(screen.getByText('85,0%')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', {name: 'C'}));
    expect(screen.queryByText('Serviço 1')).toBeNull();
    expect(screen.getByText('Serviço 3')).toBeTruthy();
  });

  it('sem planilha lida diz que não há', async () => {
    montar({...PLANILHA, total_linhas: 0, linhas: []});
    expect(await screen.findByText('Sem planilha orçamentária lida para este edital.')).toBeTruthy();
  });

  it('exporta o CSV das linhas filtradas', async () => {
    const criar = vi.fn(() => 'blob:x');
    vi.stubGlobal('URL', {...URL, createObjectURL: criar, revokeObjectURL: vi.fn()});
    const clique = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    montar(PLANILHA);

    fireEvent.click(await screen.findByRole('button', {name: 'Exportar CSV'}));

    expect(criar).toHaveBeenCalledOnce();
    expect(clique).toHaveBeenCalledOnce();
    vi.unstubAllGlobals();
    clique.mockRestore();
  });
});

describe('csvDaPlanilha', () => {
  it('usa ; e vírgula decimal, com BOM e aspas quando precisa', () => {
    const csv = csvDaPlanilha(PLANILHA.linhas.slice(0, 2));
    const [cabecalho, primeira, segunda] = csv.slice(1).split('\r\n');

    expect(csv.charCodeAt(0)).toBe(0xfeff);
    expect(cabecalho).toBe(
      'Item;Código;Fonte;Descrição;Unidade;Quantidade;Preço unitário;Total;% acumulado;Classe ABC',
    );
    expect(primeira).toBe('1.1;90701;SINAPI;Serviço 1;m;10,00;85;850;0,8500;A');
    expect(segunda).toBe('1.2;90701;SINAPI;"Tubo PVC; ""DN 150""";m;10,00;10;100;0,9500;B');
  });
});
