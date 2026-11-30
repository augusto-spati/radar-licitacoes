import {describe, expect, it} from 'vitest';
import {rotas} from './rotas';

describe('rotas', () => {
  it('formam a lista fechada da v1', () => {
    expect(rotas.map(rota => rota.caminho)).toEqual([
      '/',
      '/editais',
      '/contratos',
      '/mercado',
      '/edital/:id',
      '/vai-sair',
      '/entrar',
      '/diarios',
      '*',
    ]);
  });

  it('só o painel, a lista, os contratos a vencer, o mercado e o "Vai sair" aparecem no menu, nessa ordem', () => {
    expect(rotas.filter(rota => rota.noMenu).map(rota => rota.caminho)).toEqual([
      '/',
      '/editais',
      '/contratos',
      '/mercado',
      '/vai-sair',
    ]);
  });
});
