import {describe, expect, it} from 'vitest';
import {numeroCsv, paraCsv} from './csv';

describe('csv', () => {
  it('põe BOM, separa com ";", termina em CRLF e escapa aspas, ";" e quebra de linha', () => {
    expect(paraCsv(['a', 'b'], [['x;y', 'diz "oi"'], ['linha\nnova', 'ok']])).toBe(
      '﻿a;b\r\n"x;y";"diz ""oi"""\r\n"linha\nnova";ok\r\n',
    );
  });

  it('número com vírgula decimal e sem milhar; nulo ou inválido fica vazio', () => {
    expect(numeroCsv('845000')).toBe('845000,00');
    expect(numeroCsv('1234.567')).toBe('1234,57');
    expect(numeroCsv(null)).toBe('');
    expect(numeroCsv('abc')).toBe('');
  });
});
