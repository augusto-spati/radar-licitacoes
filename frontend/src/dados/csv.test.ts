import {describe, expect, it} from 'vitest';
import {numeroCsv, paraCsv, textoCsv} from './csv';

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

  it('texto que começa com =, +, -, @, TAB ou CR ganha apóstrofo (injeção de fórmula)', () => {
    for (const perigoso of ['=1+1', '+5', '-2', '@SOMA(A1)', '\tx', '\rx', '＝1+1', '＋5', '－2', '＠SOMA']) {
      expect(textoCsv(perigoso)).toBe(`'${perigoso}`);
    }
    expect(textoCsv('Rede de água')).toBe('Rede de água');
    expect(textoCsv('a=b')).toBe('a=b');
    // O apóstrofo vem antes das aspas do CSV, que continuam valendo.
    expect(paraCsv(['x'], [[textoCsv('=A1;"B"')]])).toBe('\uFEFFx\r\n\x22\'=A1;\x22\x22B\x22\x22\x22\r\n');
  });
});
