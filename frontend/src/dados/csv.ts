// CSV para o Excel em português: separador ";" (a vírgula é a casa decimal), BOM UTF-8
// (sem ele o Excel lê os acentos como Latin-1) e fim de linha CRLF.
const BOM = '﻿';
const SEPARADOR = ';';

/** Campo entre aspas quando tem separador, aspas ou quebra de linha; aspas viram "". */
function campo(valor: string): string {
  return /[;"\r\n]/.test(valor) ? `"${valor.replace(/"/g, '""')}"` : valor;
}

/** O texto do arquivo: cabeçalho e linhas, já com o BOM na frente. */
export function paraCsv(cabecalho: readonly string[], linhas: readonly (readonly string[])[]): string {
  return BOM + [cabecalho, ...linhas].map(l => l.map(campo).join(SEPARADOR)).join('\r\n') + '\r\n';
}

// Célula que começa com um destes vira fórmula no Excel e no LibreOffice, mesmo entre aspas,
// inclusive nas variantes de largura total (＝ ＋ － ＠).
const INICIO_DE_FORMULA = /^[=+\-@\t\r\uFF1D\uFF0B\uFF0D\uFF20]/;

/**
 * Texto livre (objeto, órgão: vêm de fontes externas) neutralizado contra injeção de fórmula
 * (OWASP, CSV injection): um apóstrofo na frente quando começa com =, +, -, @, TAB ou CR
 * (ou ＝ ＋ － ＠).
 * Número não passa por aqui (use `numeroCsv`).
 */
export const textoCsv = (valor: string): string =>
  INICIO_DE_FORMULA.test(valor) ? `'${valor}` : valor;

/** Número da API ("845000.5") com vírgula decimal e sem milhar ("845000,50"); nulo vira vazio. */
export function numeroCsv(valor: string | null, casas = 2): string {
  const n = valor === null || valor.trim() === '' ? NaN : Number(valor);
  return Number.isFinite(n) ? n.toFixed(casas).replace('.', ',') : '';
}

/** Baixa o `arquivo` com esse nome, por um link temporário criado no navegador. */
export function baixarArquivo(nome: string, arquivo: Blob): void {
  const url = URL.createObjectURL(arquivo);
  const ancora = document.createElement('a');
  ancora.href = url;
  ancora.download = nome;
  ancora.click();
  // Revogar na hora pode cancelar o download em navegadores antigos.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

/** Baixa `conteudo` como arquivo, gerado no próprio navegador (nada vai ao servidor). */
export const baixarCsv = (nome: string, conteudo: string): void =>
  baixarArquivo(nome, new Blob([conteudo], {type: 'text/csv;charset=utf-8'}));
