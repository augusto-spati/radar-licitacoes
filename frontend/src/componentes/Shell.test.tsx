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
    const selo = await screen.findByRole('link', {name: 'atualizado às 13:09'});
    expect(selo.getAttribute('href')).toBe('/saude');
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
  it('tem Hoje, Editais e Acompanhamento no topo, a seção Prospecção e, no fim, Sistema e o selo', async () => {
    renderizar(<Shell>conteúdo</Shell>, {fonte: fonteFalsa()});
    const nav = screen.getByRole('navigation');
    await within(nav).findByText('sem atualização');
    const nomes = within(nav)
      .getAllByRole('link')
      .map(link => link.textContent);
    expect(nomes).toEqual([
      'Radar FR',
      'Hoje',
      'Editais',
      'Acompanhamento',
      'Vai sair',
      'Contratos a vencer',
      'Mercado',
      'Diários oficiais',
      'Perfil da empresa',
      'Saúde das coletas',
      'sem atualização',
    ]);
    expect(within(nav).getByText('Prospecção')).toBeTruthy();
    expect(within(nav).getByText('Sistema')).toBeTruthy();
  });

  it('marca Hoje em / e Editais com um edital aberto', () => {
    renderizar(<Shell>conteúdo</Shell>, {fonte: fonteFalsa()});
    expect(screen.getByRole('link', {name: 'Hoje'}).getAttribute('aria-current')).toBe('page');
    cleanup();
    renderizar(<Shell>conteúdo</Shell>, {fonte: fonteFalsa(), endereco: '/edital/pncp~1', padrao: '/edital/:id'});
    expect(screen.getByRole('link', {name: 'Editais'}).getAttribute('aria-current')).toBe('page');
    expect(screen.getByRole('link', {name: 'Hoje'}).getAttribute('aria-current')).toBeNull();
  });

  it('marca Acompanhamento em /acompanhamento', () => {
    renderizar(<Shell>conteúdo</Shell>, {
      fonte: fonteFalsa(),
      endereco: '/acompanhamento?visao=lista',
      padrao: '/acompanhamento',
    });
    const item = screen.getByRole('link', {name: 'Acompanhamento'});
    expect(item.getAttribute('aria-current')).toBe('page');
    expect(screen.getByRole('link', {name: 'Editais'}).getAttribute('aria-current')).toBeNull();
  });

  it('marca Saúde das coletas em /saude', () => {
    renderizar(<Shell>conteúdo</Shell>, {fonte: fonteFalsa(), endereco: '/saude', padrao: '/saude'});
    const item = screen.getByRole('link', {name: 'Saúde das coletas'});
    expect(item.getAttribute('aria-current')).toBe('page');
  });

  it('marca Perfil da empresa em /perfil, antes da Saúde das coletas', () => {
    renderizar(<Shell>conteúdo</Shell>, {fonte: fonteFalsa(), endereco: '/perfil', padrao: '/perfil'});
    const item = screen.getByRole('link', {name: 'Perfil da empresa'});
    expect(item.getAttribute('aria-current')).toBe('page');
    expect(item.getAttribute('href')).toBe('/perfil');
    expect(screen.getByRole('link', {name: 'Saúde das coletas'}).getAttribute('aria-current')).toBeNull();
  });
});
