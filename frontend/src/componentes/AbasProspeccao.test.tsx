// @vitest-environment jsdom
import {cleanup, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {AbasProspeccao} from './AbasProspeccao';

afterEach(cleanup);

describe('AbasProspeccao', () => {
  it('marca a página atual e liga as quatro páginas de prospecção', () => {
    renderizar(<AbasProspeccao atual="/mercado" />, {fonte: fonteFalsa()});
    const abas = within(screen.getByRole('navigation', {name: 'Tabs'})).getAllByRole('link');
    expect(abas.map(a => a.getAttribute('href'))).toEqual([
      '/vai-sair',
      '/contratos',
      '/mercado',
      '/diarios',
    ]);
    for (const [rotulo, caminho] of [
      ['Vai sair', '/vai-sair'],
      ['Contratos a vencer', '/contratos'],
      ['Diários oficiais', '/diarios'],
    ]) {
      const aba = screen.getByRole('link', {name: rotulo});
      expect(aba.getAttribute('href')).toBe(caminho);
      expect(aba.getAttribute('aria-current')).toBeNull();
    }
    // Só a página atual fica marcada.
    expect(screen.getByRole('link', {name: 'Mercado', current: true})).toBeTruthy();
    expect(abas.filter(a => a.hasAttribute('aria-current'))).toHaveLength(1);
  });
});
