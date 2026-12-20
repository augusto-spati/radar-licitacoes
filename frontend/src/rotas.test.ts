import {describe, expect, it} from 'vitest';
import {rotas} from './rotas';

describe('rotas', () => {
  it('formam a lista fechada', () => {
    expect(rotas.map(rota => rota.caminho)).toEqual([
      '/',
      '/editais',
      '/edital/:id',
      '/vai-sair',
      '/contratos',
      '/mercado',
      '/diarios',
      '/entrar',
      '*',
    ]);
  });

  it('o menu tem Hoje e Editais e, em Prospecção, Vai sair, Contratos, Mercado e Diários', () => {
    const noMenu = rotas.filter(rota => rota.noMenu);
    expect(noMenu.filter(r => r.grupo === undefined).map(r => [r.caminho, r.nome])).toEqual([
      ['/', 'Hoje'],
      ['/editais', 'Editais'],
    ]);
    expect(noMenu.filter(r => r.grupo === 'prospeccao').map(r => [r.caminho, r.nome])).toEqual([
      ['/vai-sair', 'Vai sair'],
      ['/contratos', 'Contratos a vencer'],
      ['/mercado', 'Mercado'],
      ['/diarios', 'Diários oficiais'],
    ]);
  });

  it('fora do menu ficam só o edital, o login e a página não encontrada', () => {
    expect(rotas.filter(rota => !rota.noMenu).map(rota => rota.caminho)).toEqual([
      '/edital/:id',
      '/entrar',
      '*',
    ]);
  });
});
