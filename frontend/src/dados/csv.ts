// Exportação CSV para planilha (Excel em pt-BR): separador ";", BOM UTF-8 e CRLF.
const BOM = '﻿';

/** Campo entre aspas quando tem ";", aspas ou quebra de linha (aspas internas dobradas). */
function campo(valor: string | number | null): string {
  const texto = valor === null ? '' : String(valor);
  return /[;"\r\n]/.test(texto) ? `"${texto.replaceAll('"', '""')}"` : texto;
}

/** Texto do CSV: BOM, cabeçalho e uma linha por registro. */
export function paraCsv(cabecalho: string[], linhas: (string | number | null)[][]): string {
  return BOM + [cabecalho, ...linhas].map(l => l.map(campo).join(';')).join('\r\n') + '\r\n';
}

/** Baixa o texto como arquivo (link temporário criado e clicado fora do JSX). */
export function baixarCsv(nome: string, texto: string): void {
  const url = URL.createObjectURL(new Blob([texto], {type: 'text/csv;charset=utf-8'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = nome;
  link.click();
  URL.revokeObjectURL(url);
}
