import {describe, expect, it} from 'vitest';
import {csvVaiSair, lugarPca, situacaoPca} from './csvVaiSair';
import exemplo from './exemplo-vai-sair.json';
import type {ItemVaiSair} from './tipos';

const ITENS = exemplo.itens as ItemVaiSair[];

describe('csv do "Vai sair"', () => {
  it('cabeçalho, uma linha por item, vírgula decimal e BOM', () => {
    const texto = csvVaiSair(ITENS);
    const linhas = texto.replace('﻿', '').trimEnd().split('\r\n');

    expect(texto.startsWith('﻿')).toBe(true);
    expect(linhas).toHaveLength(ITENS.length + 1);
    expect(linhas[0].split(';')[0]).toBe('Mês desejado');
    expect(linhas[1]).toContain('03/2027');
    expect(linhas[1]).toContain('5684829,00');
    expect(linhas[1]).toContain('Perdas');
    expect(linhas[1].endsWith('previsto;')).toBe(true);
  });

  it('descrição e órgão de terceiros não viram fórmula', () => {
    const perigoso = {...ITENS[0], descricao: '=HYPERLINK("x")', orgao_nome: '-SAAE', municipio: '@x'};
    const linha = csvVaiSair([perigoso]).split('\r\n')[1];
    expect(linha).toContain(`"'=HYPERLINK(""x"")"`);
    expect(linha).toContain("'-SAAE");
    expect(linha).toContain("'@x");
  });

  it('situação e lugar', () => {
    expect(situacaoPca({casamento: 'publicado'})).toBe('edital publicado');
    expect(situacaoPca({casamento: 'possivel'})).toBe('possível edital');
    expect(situacaoPca({casamento: null})).toBe('previsto');
    expect(lugarPca({municipio: null, uf: null})).toBe('UF desconhecida');
    expect(lugarPca({municipio: null, uf: 'SP'})).toBe('SP');
    expect(lugarPca({municipio: 'Ibiporã', uf: 'PR'})).toBe('Ibiporã/PR');
  });
});
