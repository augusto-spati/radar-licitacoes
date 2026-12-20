// @vitest-environment jsdom
import {cleanup, fireEvent, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {MetricasIa, SaudeFonte, SaudeIa} from '../dados/tipos';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {Saude} from './Saude';

afterEach(cleanup);

function fonteLida(parcial: Partial<SaudeFonte> = {}): SaudeFonte {
  return {
    fonte: 'pncp',
    situacao: 'em_dia',
    dados_de: '2026-11-26T06:10:00-03:00',
    ultima_execucao: '2026-11-26T06:00:00-03:00',
    ultimo_status: 'concluida',
    problema: null,
    registros: 12,
    pendentes: 0,
    ...parcial,
  };
}

const semLeitura = (fonte: SaudeFonte['fonte']): SaudeFonte =>
  fonteLida({
    fonte,
    situacao: 'sem_leitura',
    dados_de: null,
    ultima_execucao: null,
    ultimo_status: null,
    registros: null,
  });

const metricas = (fonte: string, parcial: Partial<MetricasIa> = {}) =>
  ({fonte, editais: 3, incompletas: 1, editais_leitura_parcial: 0, versao_antiga: 2, ...parcial}) as MetricasIa;

const saudeIa = (parcial: Partial<SaudeIa> = {}): SaudeIa => ({
  modelo: 'modelo-de-teste',
  gerado_em: '2026-11-26T09:00:00-03:00',
  janelas: [
    {dias: 7, gasto: null, fontes: [metricas('todas'), metricas('sanepar', {editais: 1})]},
    {dias: 30, gasto: null, fontes: [metricas('todas', {editais: 40})]},
  ],
  versao_atual: 'v2',
  versoes: [],
  editais_versao_antiga: 2,
  editais_versao_antiga_por_fonte: {},
  ...parcial,
});

const mostrar = (fontes: SaudeFonte[], ia: SaudeIa | null = null) =>
  renderizar(<Saude />, {
    fonte: fonteFalsa({saudeColetas: async () => ({fontes}), saudeIa: async () => ia}),
    endereco: '/saude',
    padrao: '/saude',
  });

/** As células da linha da fonte, pela ordem das colunas. */
async function linhaDa(nome: string) {
  const tabela = await screen.findByRole('table', {name: 'Fontes'});
  const linha = within(tabela).getByRole('row', {name: new RegExp(`^${nome}`)});
  return within(linha).getAllByRole('cell');
}

describe('Saude', () => {
  it('mostra uma linha por fonte, com a situação em texto, o último dado e os pendentes', async () => {
    mostrar([
      fonteLida({fonte: 'sanepar', pendentes: 3}),
      fonteLida({fonte: 'dae_jundiai', registros: 1}),
    ]);
    const [fonte, situacao, ultimo, aconteceu, pendentes] = await linhaDa('Sanepar');
    expect(fonte.textContent).toBe('Sanepar');
    expect(within(situacao).getByText('Em dia')).toBeTruthy();
    expect(within(ultimo).getByText('26/11/2026 06:10')).toBeTruthy();
    expect(within(aconteceu).getByText('Leitura concluída, com 12 registros')).toBeTruthy();
    expect(within(aconteceu).getByText('Última leitura em 26/11/2026 06:00')).toBeTruthy();
    expect(pendentes.textContent).toBe('3');
    const dae = await linhaDa('DAE Jundiaí');
    expect(within(dae[3]).getByText('Leitura concluída, com 1 registro')).toBeTruthy();
    expect(
      screen.getAllByRole('columnheader').map(c => c.textContent),
    ).toEqual(['Fonte', 'Situação', 'Último dado', 'O que aconteceu', 'Pendentes']);
  });

  it('leitura concluída com 0 registros diz só "Leitura concluída"', async () => {
    mostrar([fonteLida({fonte: 'sanepar', registros: 0})]);
    const [, , , aconteceu] = await linhaDa('Sanepar');
    expect(within(aconteceu).getByText('Leitura concluída')).toBeTruthy();
    expect(within(aconteceu).queryByText(/registro/)).toBeNull();
  });

  it('no PNCP não mostra a contagem de registros (ela é de uma janela, não do dia)', async () => {
    mostrar([fonteLida({registros: 12})]);
    const [, , , aconteceu] = await linhaDa('PNCP');
    expect(within(aconteceu).getByText('Leitura concluída')).toBeTruthy();
    expect(within(aconteceu).queryByText(/registro/)).toBeNull();
    expect(within(aconteceu).getByText('Última leitura em 26/11/2026 06:00')).toBeTruthy();
  });

  it('com tudo em dia não mostra a faixa de aviso', async () => {
    mostrar([fonteLida(), fonteLida({fonte: 'sanepar'}), semLeitura('caesb')]);
    await linhaDa('PNCP');
    expect(screen.queryByText(/precisa de atenção|precisam de atenção/)).toBeNull();
  });

  it('fonte que nunca rodou aparece como "Sem leitura", sem data', async () => {
    mostrar([fonteLida(), semLeitura('caesb')]);
    const [, situacao, ultimo, aconteceu] = await linhaDa('Caesb');
    expect(within(situacao).getByText('Sem leitura')).toBeTruthy();
    expect(ultimo.textContent).toBe('—');
    expect(within(aconteceu).getByText('Esta fonte ainda não foi lida')).toBeTruthy();
  });

  it.each([
    ['tempo_esgotado', 'O site não respondeu a tempo'],
    ['conexao', 'O site recusou a conexão'],
    ['resposta_invalida', 'O site respondeu de um jeito inesperado'],
    ['outro', 'A leitura falhou'],
    [null, 'A leitura falhou'],
  ] as const)('fonte que falhou por %s mostra "%s" e nenhum endereço', async (problema, frase) => {
    const {container} = mostrar([
      fonteLida(),
      fonteLida({fonte: 'sanepar', situacao: 'falhou', ultimo_status: 'falha', problema, registros: null}),
    ]);
    const [, situacao, , aconteceu] = await linhaDa('Sanepar');
    expect(within(situacao).getByText('Falhou')).toBeTruthy();
    expect(within(aconteceu).getByText(frase)).toBeTruthy();
    // A faixa diz qual fonte e o que houve.
    expect(screen.getByText('1 fonte precisa de atenção')).toBeTruthy();
    expect(screen.getByText(`Sanepar: ${frase}`)).toBeTruthy();
    expect(container.textContent).not.toContain('http');
  });

  it('a faixa junta as fontes que falharam e as atrasadas', async () => {
    mostrar([
      fonteLida({fonte: 'sanepar', situacao: 'falhou', problema: 'conexao'}),
      fonteLida({fonte: 'compesa', situacao: 'atrasada'}),
      fonteLida({fonte: 'caesb', situacao: 'atrasada', dados_de: null}),
      fonteLida({fonte: 'dae_jundiai', situacao: 'atrasada', ultimo_status: 'em_andamento'}),
    ]);
    expect(await screen.findByText('4 fontes precisam de atenção')).toBeTruthy();
    expect(screen.getByText('Sanepar: O site recusou a conexão')).toBeTruthy();
    expect(screen.getByText('Compesa: Não chega dado novo há mais tempo que o esperado')).toBeTruthy();
    expect(screen.getByText('Caesb: A leitura rodou, mas ainda não chegou nenhum dado')).toBeTruthy();
    const [, situacao, , aconteceu] = await linhaDa('DAE Jundiaí');
    expect(within(situacao).getByText('Atrasada')).toBeTruthy();
    expect(
      within(aconteceu).getByText('Nova leitura em andamento desde 26/11/2026 06:00'),
    ).toBeTruthy();
  });

  it('mostra a saúde da IA por fonte e troca de período', async () => {
    mostrar([fonteLida()], saudeIa());
    const painel = await screen.findByRole('region', {name: 'Análise por IA'});
    expect(await within(painel).findByText('Todas as fontes')).toBeTruthy();
    expect(within(painel).getByText('3 editais')).toBeTruthy();
    expect(within(painel).getByText('Sanepar')).toBeTruthy();
    expect(within(painel).getByText('1 edital')).toBeTruthy();
    expect(
      within(painel).getAllByText('1 análise incompleta · 0 com leitura parcial · 2 em versão antiga'),
    ).toHaveLength(2);
    expect(
      within(painel).getByText(
        '2 editais foram analisados com uma versão anterior das instruções da IA.',
      ),
    ).toBeTruthy();
    fireEvent.click(within(painel).getByRole('radio', {name: '30 dias'}));
    expect(await within(painel).findByText('40 editais')).toBeTruthy();
    expect(within(painel).queryByText('Sanepar')).toBeNull();
  });

  it('sem modelo de IA diz que a análise está desligada; sem análises, que não há nenhuma', async () => {
    mostrar([fonteLida()]);
    expect(await screen.findByText('A análise por IA está desligada neste ambiente.')).toBeTruthy();
    cleanup();
    mostrar([fonteLida()], saudeIa({janelas: [{dias: 7, gasto: null, fontes: []}], editais_versao_antiga: 0}));
    expect(await screen.findByText('Nenhum edital analisado no período.')).toBeTruthy();
  });

  it('falha ao carregar as coletas mostra o erro e tenta de novo; a da IA não derruba a tabela', async () => {
    const saudeColetas = vi
      .fn()
      .mockRejectedValueOnce(new Error('A API respondeu 500'))
      .mockResolvedValue({fontes: [fonteLida()]});
    const falhaDaIa = async () => {
      throw new Error('A API respondeu 500');
    };
    renderizar(<Saude />, {fonte: fonteFalsa({saudeColetas, saudeIa: falhaDaIa})});
    expect(await screen.findByText('Não foi possível carregar a saúde das coletas')).toBeTruthy();
    expect(await screen.findByText('Não foi possível carregar a saúde da IA')).toBeTruthy();
    const [tentar] = screen.getAllByRole('button', {name: 'Tentar de novo'});
    fireEvent.click(tentar);
    expect((await linhaDa('PNCP'))[0].textContent).toBe('PNCP');
    expect(screen.getByText('Não foi possível carregar a saúde da IA')).toBeTruthy();
  });
});
