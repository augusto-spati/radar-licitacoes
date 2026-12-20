// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {Criterio} from '../dados/tipos';
import type {ResultadoPrioridade} from '../dados/usePrioridade';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {OrdemCriterios} from './OrdemCriterios';

function montar(ordem: Criterio[], resultado: ResultadoPrioridade = 'ok') {
  const aoPorEmPrimeiro = vi.fn(async () => resultado);
  renderizar(<OrdemCriterios ordem={ordem} aoPorEmPrimeiro={aoPorEmPrimeiro} />, {
    fonte: fonteFalsa(),
  });
  return aoPorEmPrimeiro;
}

const seletor = () => screen.getByRole('combobox', {name: 'Ordem'});
const escolher = async (rotulo: string) => {
  fireEvent.click(seletor());
  await act(async () => fireEvent.click(screen.getByRole('option', {name: rotulo})));
};
// O viewport dos avisos é um popover que o jsdom trata como oculto (veja TriagemEdital.test).
const aviso = () => within(screen.getByRole('region', {hidden: true}));
const semAviso = () => screen.queryByRole('region', {hidden: true}) === null;

describe('OrdemCriterios', () => {
  afterEach(cleanup);

  it('mostra o primeiro critério e oferece os outros, na ordem do usuário', () => {
    montar(['local', 'prazo', 'valor']);
    expect(seletor().textContent).toContain('Ordem: Local');
    fireEvent.click(seletor());
    expect(screen.getAllByRole('option').map(o => o.textContent)).toEqual([
      'Ordem: Local',
      'Ordem: Prazo',
      'Ordem: Valor',
    ]);
    expect(screen.getByRole('option', {name: 'Ordem: Local'}).getAttribute('aria-selected')).toBe(
      'true',
    );
  });

  it('escolher Valor chama aoPorEmPrimeiro("valor") e, dando certo, não avisa', async () => {
    const chamada = montar(['prazo', 'valor', 'local']);
    await escolher('Ordem: Valor');
    expect(chamada).toHaveBeenCalledExactlyOnceWith('valor');
    expect(semAviso()).toBe(true);
  });

  it('escolher o que já é o primeiro não chama nada', async () => {
    const chamada = montar(['prazo', 'valor', 'local']);
    await escolher('Ordem: Prazo');
    expect(chamada).not.toHaveBeenCalled();
  });

  it('com um critério só (ou nenhum) não mostra o seletor', () => {
    montar(['prazo']);
    expect(screen.queryByRole('combobox')).toBeNull();
    cleanup();
    montar([]);
    expect(screen.queryByRole('combobox')).toBeNull();
  });

  it('erro avisa que a ordem voltou ao que era', async () => {
    montar(['prazo', 'valor'], 'erro');
    await escolher('Ordem: Valor');
    expect(
      aviso().getByText('Não foi possível salvar a ordem. Ela voltou ao que era.'),
    ).toBeTruthy();
  });

  it('429 avisa para esperar', async () => {
    montar(['prazo', 'valor'], 'limite');
    await escolher('Ordem: Valor');
    expect(
      aviso().getByText('Muitas alterações seguidas. Espere alguns segundos e tente de novo.'),
    ).toBeTruthy();
  });

  it.each(['obsoleto', 'nada'] as const)('resultado %s não avisa', async resultado => {
    const chamada = montar(['prazo', 'valor'], resultado);
    await escolher('Ordem: Valor');
    expect(chamada).toHaveBeenCalledWith('valor');
    expect(semAviso()).toBe(true);
  });
});
