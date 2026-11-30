import {numeroCsv, paraCsv, textoCsv} from './csv';
import {formatarMesAno, nomeLinha} from './formatos';
import type {ItemVaiSair} from './tipos';

export const ROTULOS_MOTIVO_PCA: Record<ItemVaiSair['motivo'], string> = {
  termo: 'termo da linha',
  classificacao: 'classificação de esgoto',
  orgao_agua: 'engenharia de órgão de água',
};

/** "edital publicado", "possível edital" ou "previsto". */
export function situacaoPca(i: Pick<ItemVaiSair, 'casamento'>): string {
  if (i.casamento === 'publicado') return 'edital publicado';
  if (i.casamento === 'possivel') return 'possível edital';
  return 'previsto';
}

/** Município/UF; UF nula é "UF desconhecida" (órgão federal ou de mais de uma UF). */
export function lugarPca(i: Pick<ItemVaiSair, 'municipio' | 'uf'>): string {
  if (i.uf === null) return 'UF desconhecida';
  return i.municipio === null ? i.uf : `${i.municipio}/${i.uf}`;
}

// O texto livre vem do órgão (terceiros): passa por `textoCsv` contra injeção de fórmula.
const COLUNAS: [string, (i: ItemVaiSair) => string][] = [
  ['Mês desejado', i => formatarMesAno(i.data_desejada)],
  ['Órgão', i => textoCsv(i.orgao_nome)],
  ['CNPJ', i => i.orgao_cnpj],
  ['Município', i => textoCsv(i.municipio ?? '')],
  ['UF', i => i.uf ?? 'desconhecida'],
  ['Ano do PCA', i => String(i.ano)],
  ['Item', i => textoCsv(i.descricao ?? '')],
  ['Classificação', i => textoCsv(i.classificacao ?? '')],
  ['Categoria', i => textoCsv(i.categoria ?? '')],
  ['Valor estimado (R$)', i => numeroCsv(i.valor_estimado)],
  ['Linhas', i => i.linhas.map(nomeLinha).join(', ')],
  ['Por que entrou', i => ROTULOS_MOTIVO_PCA[i.motivo]],
  ['Situação', situacaoPca],
  ['Edital', i => i.edital_id ?? ''],
];

export const csvVaiSair = (itens: ItemVaiSair[]): string =>
  paraCsv(
    COLUNAS.map(([titulo]) => titulo),
    itens.map(i => COLUNAS.map(([, valor]) => valor(i))),
  );
