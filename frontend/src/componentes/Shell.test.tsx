// @vitest-environment jsdom
import {cleanup, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {Shell} from './Shell';

afterEach(cleanup);

describe('selo do Shell', () => {
  it('mostra a hora da última atualização em Brasília, lendo o status uma vez', async () => {
    const status = vi.fn(async () => ({atualizado_em: '2026-11-26T16:09:37Z'}));
    renderizar(<Shell>conteúdo</Shell>, {fonte: fonteFalsa({status})});
    expect(await screen.findByText('atualizado às 13:09')).toBeTruthy();
    expect(status).toHaveBeenCalledTimes(1);
  });

  it('sem coleta concluída diz "sem atualização"', async () => {
    renderizar(<Shell>conteúdo</Shell>, {fonte: fonteFalsa()});
    expect(await screen.findByText('sem atualização')).toBeTruthy();
  });

  it('falha ao ler o status mostra travessão, não "sem atualização"', async () => {
    const status = vi.fn(async () => {
      throw new Error('A API respondeu 500');
    });
    renderizar(<Shell>conteúdo</Shell>, {fonte: fonteFalsa({status})});
    expect(await screen.findByText('—')).toBeTruthy();
    expect(screen.queryByText('sem atualização')).toBeNull();
  });
});

describe('menu lateral do Shell', () => {
  it('tem Hoje e Editais no topo e a seção Prospecção', async () => {
    renderizar(<Shell>conteúdo</Shell>, {fonte: fonteFalsa()});
    const nav = screen.getByRole('navigation');
    const nomes = within(nav)
      .getAllByRole('link')
      .map(link => link.textContent);
    expect(nomes).toEqual([
      'Radar FR',
      'Hoje',
      'Editais',
      'Vai sair',
      'Contratos a vencer',
      'Mercado',
      'Diários oficiais',
    ]);
    expect(within(nav).getByText('Prospecção')).toBeTruthy();
  });

  it('marca Hoje em / e Editais com um edital aberto', () => {
    renderizar(<Shell>conteúdo</Shell>, {fonte: fonteFalsa()});
    expect(screen.getByRole('link', {name: 'Hoje'}).getAttribute('aria-current')).toBe('page');
    cleanup();
    renderizar(<Shell>conteúdo</Shell>, {fonte: fonteFalsa(), endereco: '/edital/pncp~1', padrao: '/edital/:id'});
    expect(screen.getByRole('link', {name: 'Editais'}).getAttribute('aria-current')).toBe('page');
    expect(screen.getByRole('link', {name: 'Hoje'}).getAttribute('aria-current')).toBeNull();
  });
});
