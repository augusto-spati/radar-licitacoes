import {formatarMesAno, nomeLinha} from './formatos';
import type {ItemVaiSair} from './tipos';

// Planilha em pt-BR: ponto e vírgula entre colunas, vírgula decimal e BOM para o Excel ler UTF-8.
const SEPARADOR = ';';
const BOM = '﻿';

/** Aspas em volta quando precisa (separador, aspas ou quebra de linha), com aspas dobradas. */
export function celula(valor: string | number | null): string {
  if (valor === null) return '';
  const texto = String(valor);
  return /[;"\n\r]/.test(texto) ? `"${texto.replaceAll('"', '""')}"` : texto;
}

const decimal = (v: string | null): string | null => (v === null ? null : v.replace('.', ','));

export const ROTULOS_MOTIVO_PCA: Record<ItemVaiSair['motivo'], string> = {
  termo: 'termo da linha',
  classificacao: 'classificação de saneamento',
  orgao_agua: 'engenharia de órgão de água',
};

const COLUNAS: [string, (i: ItemVaiSair) => string | number | null][] = [
  ['Mês desejado', i => formatarMesAno(i.data_desejada)],
  ['Órgão', i => i.orgao_nome],
  ['CNPJ', i => i.orgao_cnpj],
  ['Município', i => i.municipio],
  ['UF', i => i.uf],
  ['Ano do PCA', i => i.ano],
  ['Item', i => i.descricao],
  ['Classificação', i => i.classificacao],
  ['Categoria', i => i.categoria],
  ['Valor estimado (R$)', i => decimal(i.valor_estimado)],
  ['Linhas', i => i.linhas.map(nomeLinha).join(', ')],
  ['Por que entrou', i => ROTULOS_MOTIVO_PCA[i.motivo]],
  ['Situação', i => (i.publicado ? 'edital publicado' : 'previsto')],
  ['Edital', i => i.edital_id],
];

export function csvVaiSair(itens: ItemVaiSair[]): string {
  const linhas = [
    COLUNAS.map(([titulo]) => celula(titulo)).join(SEPARADOR),
    ...itens.map(i => COLUNAS.map(([, valor]) => celula(valor(i))).join(SEPARADOR)),
  ];
  return BOM + linhas.join('\r\n') + '\r\n';
}

/** Entrega `texto` como download (sem elemento na tela: o link é criado só para o clique). */
export function baixarArquivo(nome: string, texto: string, tipo = 'text/csv;charset=utf-8'): void {
  const url = URL.createObjectURL(new Blob([texto], {type: tipo}));
  const link = document.createElement('a');
  link.href = url;
  link.download = nome;
  link.click();
  URL.revokeObjectURL(url);
}
