import {Tab, TabList} from '@astryxdesign/core/TabList';

const PAGINAS = [
  {caminho: '/vai-sair', rotulo: 'Vai sair'},
  {caminho: '/contratos', rotulo: 'Contratos a vencer'},
  {caminho: '/mercado', rotulo: 'Mercado'},
  {caminho: '/diarios', rotulo: 'Diários oficiais'},
] as const;

type Props = {atual: (typeof PAGINAS)[number]['caminho']};

// Cada aba é um link: a navegação é do roteador, a aba marcada vem de `atual`.
const semTroca = () => undefined;

/**
 * As quatro páginas de prospecção (o que ainda não virou edital), ligadas por abas. Vão no
 * `abas` do `CabecalhoPagina`, cujo divisor é o delas.
 */
export function AbasProspeccao({atual}: Props) {
  return (
    <TabList value={atual} onChange={semTroca}>
      {PAGINAS.map(pagina => (
        <Tab key={pagina.caminho} value={pagina.caminho} label={pagina.rotulo} href={pagina.caminho} />
      ))}
    </TabList>
  );
}
