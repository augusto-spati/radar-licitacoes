import {describe, expect, it} from 'vitest';
import {rotas} from './rotas';

describe('rotas', () => {
  it('formam a lista fechada', () => {
    expect(rotas.map(rota => rota.caminho)).toEqual([
      '/',
      '/editais',
      '/acompanhamento',
      '/edital/:id',
      '/vai-sair',
      '/contratos',
      '/mercado',
      '/diarios',
      '/perfil',
      '/saude',
      '/entrar',
      '*',
    ]);
  });

  it('o menu tem Hoje, Editais e Acompanhamento; em Prospecção, Vai sair, Contratos, Mercado e Diários; em Sistema, o Perfil e a Saúde', () => {
    const noMenu = rotas.filter(rota => rota.noMenu);
    expect(noMenu.filter(r => r.grupo === undefined).map(r => [r.caminho, r.nome])).toEqual([
      ['/', 'Hoje'],
      ['/editais', 'Editais'],
      ['/acompanhamento', 'Acompanhamento'],
    ]);
    expect(noMenu.filter(r => r.grupo === 'prospeccao').map(r => [r.caminho, r.nome])).toEqual([
      ['/vai-sair', 'Vai sair'],
      ['/contratos', 'Contratos a vencer'],
      ['/mercado', 'Mercado'],
      ['/diarios', 'Diários oficiais'],
    ]);
    expect(noMenu.filter(r => r.grupo === 'sistema').map(r => [r.caminho, r.nome])).toEqual([
      ['/perfil', 'Perfil da empresa'],
      ['/saude', 'Saúde das coletas'],
    ]);
    // Todo item do menu está numa das três seções que o Shell mostra.
    expect(noMenu.every(r => [undefined, 'prospeccao', 'sistema'].includes(r.grupo))).toBe(true);
  });

  it('fora do menu ficam só o edital, o login e a página não encontrada', () => {
    expect(rotas.filter(rota => !rota.noMenu).map(rota => rota.caminho)).toEqual([
      '/edital/:id',
      '/entrar',
      '*',
    ]);
  });
});
