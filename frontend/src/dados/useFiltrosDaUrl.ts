import {useSearchParams} from 'react-router';
import {trocarNaConsulta} from './consulta';
import {ehLinha, ehUF} from './formatos';
import type {Linha, UF} from './tipos';

/**
 * Filtros que vivem na consulta da URL (`?linha=redes&uf=SP&uf=PR`), para o "Voltar" trazê-los
 * de volta. Só valores do contrato da API: o resto é ignorado (a API daria 422).
 * `mudar` troca todos os valores de uma chave; `linhaEUfs` vai direto no `FiltrosEditais`.
 * `tambemTira`: chaves que saem da URL quando um filtro muda (o nome da visão salva aberta, na
 * lista: com outro filtro a URL já não é a visão).
 */
export function useFiltrosDaUrl(tambemTira: readonly string[] = []) {
  const [consulta, setConsulta] = useSearchParams();
  const pedida = consulta.get('linha');
  const linha: Linha | null = pedida !== null && ehLinha(pedida) ? pedida : null;
  const ufs: UF[] = consulta.getAll('uf').filter(ehUF);

  const mudar = (chave: string, valores: string[]) =>
    setConsulta(atual => {
      const nova = trocarNaConsulta(atual, chave, valores);
      for (const outra of tambemTira) nova.delete(outra);
      return nova;
    });

  const linhaEUfs = {
    linha,
    ufs,
    onLinha: (l: Linha | null) => mudar('linha', l === null ? [] : [l]),
    onUfs: (u: UF[]) => mudar('uf', u),
  };
  return {consulta, setConsulta, mudar, linha, ufs, linhaEUfs};
}
