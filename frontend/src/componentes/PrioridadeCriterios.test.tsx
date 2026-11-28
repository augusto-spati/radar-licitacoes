// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {Criterio} from '../dados/tipos';
import type {ResultadoPrioridade} from '../dados/usePrioridade';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {PrioridadeCriterios} from './PrioridadeCriterios';

function montar(ordem: Criterio[], resultado: ResultadoPrioridade = 'ok') {
  const aoPorEmPrimeiro = vi.fn(async () => resultado);
  renderizar(<PrioridadeCriterios ordem={ordem} aoPorEmPrimeiro={aoPorEmPrimeiro} />, {
    fonte: fonteFalsa(),
  });
  return aoPorEmPrimeiro;
}

const botoes = () => screen.getAllByRole('button');
// O viewport dos avisos é um popover que o jsdom trata como oculto (veja TriagemEdital.test).
const aviso = () => within(screen.getByRole('region', {hidden: true}));

describe('PrioridadeCriterios', () => {
  afterEach(cleanup);

  it('mostra os critérios numerados, com o nome para leitor de tela', () => {
    montar(['prazo', 'valor', 'local']);
    expect(botoes().map(b => b.getAttribute('aria-label') ?? b.textContent)).toEqual([
      'Pôr Prazo em primeiro',
      'Pôr Valor em primeiro',
      'Pôr Local em primeiro',
    ]);
    expect(screen.getByText('1 Prazo')).toBeTruthy();
    expect(screen.getByText('3 Local')).toBeTruthy();
    expect(screen.getByText('Prioridade: toque num critério para pôr em primeiro')).toBeTruthy();
  });

  it('nenhum botão tem aria-pressed', () => {
    montar(['prazo', 'valor', 'local']);
    for (const b of botoes()) expect(b.hasAttribute('aria-pressed')).toBe(false);
  });

  it('tocar em Local chama aoPorEmPrimeiro("local")', () => {
    const chamada = montar(['prazo', 'valor', 'local']);
    fireEvent.click(screen.getByRole('button', {name: 'Pôr Local em primeiro'}));
    expect(chamada).toHaveBeenCalledExactlyOnceWith('local');
  });

  it('tocar no primeiro não chama nada', () => {
    const chamada = montar(['prazo', 'valor', 'local']);
    fireEvent.click(screen.getByRole('button', {name: 'Pôr Prazo em primeiro'}));
    expect(chamada).not.toHaveBeenCalled();
  });

  it('com um critério só não mostra a linha', () => {
    montar(['prazo']);
    expect(screen.queryByText(/^Prioridade/)).toBeNull();
    expect(screen.queryAllByRole('button')).toHaveLength(0);
  });

  it('erro avisa que a prioridade voltou ao que era', async () => {
    montar(['prazo', 'valor'], 'erro');
    await act(async () => {
      fireEvent.click(screen.getByRole('button', {name: 'Pôr Valor em primeiro'}));
    });
    expect(
      aviso().getByText('Não foi possível salvar a prioridade. Ela voltou ao que era.'),
    ).toBeTruthy();
  });

  it('429 avisa para esperar', async () => {
    montar(['prazo', 'valor'], 'limite');
    await act(async () => {
      fireEvent.click(screen.getByRole('button', {name: 'Pôr Valor em primeiro'}));
    });
    expect(
      aviso().getByText('Muitas alterações seguidas. Espere alguns segundos e tente de novo.'),
    ).toBeTruthy();
  });
});
