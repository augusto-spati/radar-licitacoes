// @vitest-environment jsdom
import {fireEvent, screen, within} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import type {EditalResumo} from '../dados/tipos';
import {edital, fixarRelogio, fonteFalsa, renderizar} from '../testes/apoio';
import {FilaEditais} from './FilaEditais';

// 26/11/2026 12:00 em Brasília.
const AGORA = new Date('2026-11-26T12:00:00-03:00');

fixarRelogio(AGORA);

const esgoto = edital({
  id_publico: 'pncp~1',
  objeto: 'Rede de esgoto no Centro',
  primeiro_visto_em: '2026-11-25T10:00:00-03:00',
  veredito: 'verificar',
  motivo_verificar: 'atestados',
});
const perdas = edital({
  id_publico: 'sanepar~2/2026',
  objeto: 'Controle de perdas em Curitiba',
  orgao_nome: 'SANEPAR',
  municipio: 'Curitiba',
  uf: 'PR',
  linhas: [],
});

type Opcoes = {selecionado?: string | null; comAderencia?: boolean; estreita?: boolean};

function montar(editais: EditalResumo[], opcoes: Opcoes = {}) {
  const {selecionado = null, comAderencia = true, estreita = false} = opcoes;
  const aoSelecionar = vi.fn<(id: string) => void>();
  renderizar(
    <FilaEditais
      editais={editais}
      agora={AGORA}
      comAderencia={comAderencia}
      selecionado={selecionado}
      aoSelecionar={estreita ? undefined : aoSelecionar}
      hrefDe={e => `/edital/${encodeURIComponent(e.id_publico)}`}
    />,
    {fonte: fonteFalsa()},
  );
  return aoSelecionar;
}

const linhas = () => screen.getAllByRole('listitem');
const linha = (n: number) => within(linhas()[n] as HTMLElement);
// O selo é o elemento que leva a cor; o texto fica dentro dele.
const corDoSelo = (texto: string) =>
  screen.getByText(texto).closest('[data-color]')?.getAttribute('data-color');

describe('FilaEditais', () => {
  it('uma linha por edital, na ordem recebida, com objeto, órgão e local', () => {
    montar([esgoto, perdas]);
    expect(linhas()).toHaveLength(2);
    expect(linha(0).getByText('Rede de esgoto no Centro')).toBeTruthy();
    expect(linha(0).getByText('SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO · Holambra/SP')).toBeTruthy();
    expect(linha(1).getByText('Controle de perdas em Curitiba')).toBeTruthy();
    expect(linha(1).getByText('SANEPAR · Curitiba/PR')).toBeTruthy();
  });

  it('selos: prazo, aderência com o motivo, linha, valor e novo', () => {
    montar([esgoto, perdas]);
    expect(linha(0).getByText('encerra em 14 dias · 10/12')).toBeTruthy();
    expect(linha(0).getByText('verificar: Atestado técnico')).toBeTruthy();
    expect(linha(0).getByText('Redes')).toBeTruthy();
    expect(linha(0).getByText('R$ 845 mil')).toBeTruthy();
    expect(linha(0).getByText('novo')).toBeTruthy();
    // Visto há mais de 3 dias e sem linha de serviço: sem "novo" e sem selo de linha.
    expect(linha(1).getByText('sem análise · conferir edital')).toBeTruthy();
    expect(linha(1).queryByText('novo')).toBeNull();
    expect(linha(1).queryByText('Redes')).toBeNull();
  });

  it('sem aderência (perfil de exemplo) o selo de veredito some e o resto fica', () => {
    montar([esgoto], {comAderencia: false});
    expect(screen.queryByText(/^verificar/)).toBeNull();
    expect(screen.queryByText(/sem análise/)).toBeNull();
    expect(screen.getByText('novo')).toBeTruthy();
    expect(screen.getByText('R$ 845 mil')).toBeTruthy();
  });

  it('edital já triado não leva o selo novo', () => {
    const triagem = {
      estado: 'avaliando',
      motivo: null,
      alterado_por: 'ana',
      alterado_em: '2026-11-26T10:15:00-03:00',
    } as const;
    montar([{...esgoto, triagem}]);
    expect(screen.queryByText('novo')).toBeNull();
  });

  it('prazo em vermelho até 3 dias, amarelo até 7 e cinza depois ou sem data', () => {
    const com = (id: string, encerra: string | null) =>
      edital({id_publico: id, data_encerramento_proposta: encerra, prazo_a_confirmar: encerra === null});
    montar([
      com('a', '2026-11-29T08:00:00'),
      com('b', '2026-11-30T08:00:00'),
      com('c', '2026-12-03T08:00:00'),
      com('d', '2026-12-04T08:00:00'),
      com('e', null),
    ]);
    expect(corDoSelo('encerra em 3 dias · 29/11')).toBe('red');
    expect(corDoSelo('encerra em 4 dias · 30/11')).toBe('yellow');
    expect(corDoSelo('encerra em 7 dias · 03/12')).toBe('yellow');
    expect(corDoSelo('encerra em 8 dias · 04/12')).toBe('gray');
    expect(corDoSelo('data a confirmar')).toBe('gray');
  });

  it('só a linha selecionada fica marcada', () => {
    montar([esgoto, perdas], {selecionado: 'sanepar~2/2026'});
    expect(linha(0).getByRole('button').hasAttribute('aria-current')).toBe(false);
    expect(linha(1).getByRole('button').getAttribute('aria-current')).toBe('true');
  });

  it('sem selecionado nenhuma linha fica marcada', () => {
    montar([esgoto, perdas]);
    expect(document.querySelectorAll('[aria-current]')).toHaveLength(0);
  });

  it('tocar na linha chama aoSelecionar com o id e a linha não é link', () => {
    const aoSelecionar = montar([esgoto, perdas], {selecionado: 'pncp~1'});
    expect(screen.queryAllByRole('link')).toHaveLength(0);
    fireEvent.click(linha(1).getByRole('button'));
    expect(aoSelecionar).toHaveBeenCalledExactlyOnceWith('sanepar~2/2026');
  });

  it('sem aoSelecionar (tela estreita) a linha é o link do edital, sem botão dentro', () => {
    montar([esgoto, perdas], {estreita: true});
    expect(screen.queryAllByRole('button')).toHaveLength(0);
    expect(linha(0).getByRole('link').getAttribute('href')).toBe('/edital/pncp~1');
    expect(linha(1).getByRole('link').getAttribute('href')).toBe('/edital/sanepar~2%2F2026');
    expect(linha(1).getByRole('link').textContent).toContain('Controle de perdas em Curitiba');
  });

  it('lista vazia não mostra linha nenhuma', () => {
    montar([]);
    expect(screen.queryAllByRole('listitem')).toHaveLength(0);
  });
});
