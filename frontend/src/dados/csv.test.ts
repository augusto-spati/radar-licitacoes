import {describe, expect, it} from 'vitest';
import {celula, csvVaiSair} from './csv';
import exemplo from './exemplo-vai-sair.json';
import type {ItemVaiSair} from './tipos';

describe('csv do "Vai sair"', () => {
  it('põe aspas só quando precisa', () => {
    expect(celula('simples')).toBe('simples');
    expect(celula('a;b')).toBe('"a;b"');
    expect(celula('diz "oi"')).toBe('"diz ""oi"""');
    expect(celula(null)).toBe('');
    expect(celula(2027)).toBe('2027');
  });

  it('cabeçalho, uma linha por item, vírgula decimal e BOM', () => {
    const itens = exemplo.itens as ItemVaiSair[];
    const texto = csvVaiSair(itens);
    const linhas = texto.replace('﻿', '').trimEnd().split('\r\n');

    expect(texto.startsWith('﻿')).toBe(true);
    expect(linhas).toHaveLength(itens.length + 1);
    expect(linhas[0].split(';')[0]).toBe('Mês desejado');
    expect(linhas[1]).toContain('03/2027');
    expect(linhas[1]).toContain('5684829,0');
    expect(linhas[1]).toContain('Perdas');
    expect(linhas[1].endsWith('previsto;')).toBe(true);
  });
});
