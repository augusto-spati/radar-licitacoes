// Exportação CSV para planilha (Excel em pt-BR): separador ";", BOM UTF-8 e CRLF.
const BOM = '﻿';

/** Número já formatado para a planilha: sai como está, sem a proteção de fórmula. */
export type NumeroCsv = {numero: string};
export const numeroCsv = (numero: string): NumeroCsv => ({numero});

export type CelulaCsv = string | number | NumeroCsv | null;

// Começo que a planilha lê como fórmula (= + - @, TAB, CR e as formas de largura total):
// texto livre do PNCP (objeto, nomes) não pode virar fórmula ao abrir no Excel.
const INICIO_DE_FORMULA = /^[=+\-@\t\r＝＋－＠]/;

/** Texto com cara de fórmula ganha um apóstrofo na frente (a planilha mostra como texto). */
export const semFormula = (texto: string): string =>
  INICIO_DE_FORMULA.test(texto) ? `'${texto}` : texto;

function texto(valor: CelulaCsv): string {
  if (valor === null) return '';
  if (typeof valor === 'string') return semFormula(valor);
  if (typeof valor === 'number') return String(valor);
  return valor.numero;
}

/** Campo entre aspas quando tem ";", aspas ou quebra de linha (aspas internas dobradas). */
function campo(valor: CelulaCsv): string {
  const t = texto(valor);
  return /[;"\r\n]/.test(t) ? `"${t.replaceAll('"', '""')}"` : t;
}

/** Texto do CSV: BOM, cabeçalho e uma linha por registro. */
export function paraCsv(cabecalho: string[], linhas: CelulaCsv[][]): string {
  return BOM + [cabecalho, ...linhas].map(l => l.map(campo).join(';')).join('\r\n') + '\r\n';
}

/** Baixa o texto como arquivo (link temporário criado e clicado fora do JSX). */
export function baixarCsv(nome: string, conteudo: string): void {
  const url = URL.createObjectURL(new Blob([conteudo], {type: 'text/csv;charset=utf-8'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = nome;
  link.click();
  URL.revokeObjectURL(url);
}
