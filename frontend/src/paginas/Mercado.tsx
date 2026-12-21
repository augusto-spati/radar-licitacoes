import {useSearchParams} from 'react-router';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {MultiSelector} from '@astryxdesign/core/MultiSelector';
import {VStack} from '@astryxdesign/core/Stack';
import {proportional, Table, type TableColumn, useTableSortable} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {ToggleButton} from '@astryxdesign/core/ToggleButton';
import {AbasProspeccao} from '../componentes/AbasProspeccao';
import {BarraFiltros} from '../componentes/BarraFiltros';
import {CabecalhoPagina} from '../componentes/CabecalhoPagina';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import type {FiltrosMercado} from '../dados/fonte';
import {useFonte} from '../dados/FonteContext';
import {
  LINK_SINISA,
  UFS,
  ehUF,
  formatarPercentual100,
  formatarPerdasLigacao,
  formatarPopulacao,
  nomePrestador,
  textoDelegacao,
  textoPotencial,
} from '../dados/formatos';
import type {MunicipioMercado, OrdenacaoMercado} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';

// O botão "vence em breve" pede as delegações que terminam em até 5 anos (as vencidas entram).
const ANOS_VENCIMENTO = 5;

// Coluna ordenável → `ordenar` da API, com o sentido que o servidor aplica.
const ORDEM_DA_COLUNA: Record<string, {ordenar: OrdenacaoMercado; crescente: boolean}> = {
  potencial: {ordenar: 'potencial', crescente: false},
  perdas_distribuicao: {ordenar: 'perdas', crescente: false},
  perdas_por_ligacao: {ordenar: 'perdas_ligacao', crescente: false},
  hidrometracao: {ordenar: 'hidrometracao', crescente: true},
  populacao_atendida: {ordenar: 'populacao', crescente: false},
  termino_delegacao: {ordenar: 'vencimento', crescente: true},
};
const ORDENACOES = Object.values(ORDEM_DA_COLUNA).map(o => o.ordenar);
const ehOrdenacao = (v: string): v is OrdenacaoMercado =>
  (ORDENACOES as string[]).includes(v);

/** A consulta com `chave` trocada por `valores` (nenhum valor tira a chave). */
function comValores(atual: URLSearchParams, chave: string, valores: string[]) {
  const nova = new URLSearchParams(atual);
  nova.delete(chave);
  valores.forEach(v => nova.append(chave, v));
  return nova;
}

// O piso de cada coluna cabe o rótulo inteiro com a seta de ordenar ao lado ("Hidrometração"
// e "Perdas" quebravam letra a letra). Pesos iguais aos pisos (em décimos): a tabela nunca
// precisa de mais que a soma deles (1.098 px), que cabe na tela de 1366 px sem rolar.
const COLUNAS: TableColumn<MunicipioMercado>[] = [
  {
    key: 'municipio',
    width: proportional(12.4, {minWidth: 124}),
    header: 'Município',
    renderCell: m => `${m.municipio}/${m.uf}`,
  },
  {
    key: 'prestador',
    width: proportional(12.4, {minWidth: 124}),
    header: 'Prestador',
    renderCell: m => nomePrestador(m),
  },
  {
    key: 'potencial',
    width: proportional(11, {minWidth: 110}),
    header: 'Potencial (Radar)',
    align: 'end',
    sortable: true,
    renderCell: m => textoPotencial(m),
  },
  {
    key: 'perdas_distribuicao',
    width: proportional(10, {minWidth: 100}),
    header: 'Perdas',
    align: 'end',
    sortable: true,
    renderCell: m => formatarPercentual100(m.perdas_distribuicao),
  },
  {
    key: 'perdas_por_ligacao',
    width: proportional(11.6, {minWidth: 116}),
    header: 'Por ligação',
    align: 'end',
    sortable: true,
    renderCell: m => formatarPerdasLigacao(m.perdas_por_ligacao),
  },
  {
    key: 'hidrometracao',
    width: proportional(15.2, {minWidth: 152}),
    header: 'Hidrometração',
    align: 'end',
    sortable: true,
    renderCell: m => formatarPercentual100(m.hidrometracao),
  },
  {
    key: 'populacao_atendida',
    width: proportional(11.6, {minWidth: 116}),
    header: 'População atendida',
    align: 'end',
    sortable: true,
    renderCell: m => formatarPopulacao(m.populacao_atendida ?? m.populacao_total),
  },
  {
    key: 'termino_delegacao',
    width: proportional(12.8, {minWidth: 128}),
    header: 'Fim da delegação',
    sortable: true,
    renderCell: m => textoDelegacao(m) ?? '—',
  },
  {
    key: 'editais_total',
    width: proportional(12.8, {minWidth: 128}),
    header: 'Editais vistos',
    align: 'end',
    renderCell: m => `${m.editais_total} (${m.editais_abertos} abertos)`,
  },
];

/** "SINISA 2023" das linhas carregadas (uma ou mais séries); sem dados, só "SINISA". */
function fontesDe(municipios: MunicipioMercado[]): string {
  const fontes = [...new Set(municipios.map(m => m.fonte))].sort();
  return fontes.length === 0 ? 'SINISA' : fontes.join(', ');
}

/** Atribuição: a fonte oficial com link, e a nota separada como cálculo do Radar. */
function Atribuicao({fonte}: {fonte: string}) {
  return (
    <Text color="secondary">
      {`Fonte: ${fonte} — Ministério das Cidades (`}
      <Link href={LINK_SINISA} target="_blank" rel="noopener noreferrer">
        resultados do SINISA
      </Link>
      {'), dados reproduzidos citando a fonte; nota de potencial calculada pelo Radar ' +
        '(perdas, hidrometração baixa e tamanho do mercado), não é indicador oficial.'}
    </Text>
  );
}

// Mapa de prospecção (template `table-page` adaptado): onde estão as perdas altas, a
// hidrometração baixa e as delegações perto do fim. Filtros e ordem vivem na URL
// (#/mercado?uf=SP&ordenar=perdas&vence=5); quem ordena é o servidor.
export function Mercado() {
  const fonte = useFonte();
  const [consulta, setConsulta] = useSearchParams();
  const ufs = consulta.getAll('uf').filter(ehUF);
  const pedida = consulta.get('ordenar');
  const ordenar: OrdenacaoMercado = pedida !== null && ehOrdenacao(pedida) ? pedida : 'potencial';
  const vencendo = consulta.get('vence') === String(ANOS_VENCIMENTO);
  const filtros: FiltrosMercado = {ufs, ordenar};
  if (vencendo) filtros.venceEmAnos = ANOS_VENCIMENTO;
  const {carga, tentarDeNovo} = useCarga(() => fonte.mercado(filtros), consulta.toString());

  const mudar = (chave: string, valores: string[]) =>
    setConsulta(atual => comValores(atual, chave, valores));

  const [colunaAtual, sentido] = Object.entries(ORDEM_DA_COLUNA).find(
    ([, o]) => o.ordenar === ordenar,
  ) ?? ['potencial', ORDEM_DA_COLUNA.potencial];
  const ordenacao = useTableSortable<MunicipioMercado>({
    sort: [{sortKey: colunaAtual, direction: sentido.crescente ? 'ascending' : 'descending'}],
    onSortChange: proxima => {
      const escolhida = ORDEM_DA_COLUNA[proxima[0]?.sortKey ?? 'potencial'];
      mudar('ordenar', escolhida === undefined || escolhida.ordenar === 'potencial' ? [] : [escolhida.ordenar]);
    },
    allowUnsortedState: false,
  });

  return (
    <Layout
      header={
        <CabecalhoPagina
          titulo="Mercado"
          subtitulo="Indicadores de água por município: perdas na distribuição, perdas por ligação, hidrometração e fim da delegação, com os editais que o radar já viu em cada um."
          abas={<AbasProspeccao atual="/mercado" />}
        />
      }
      content={
        <LayoutContent padding={6}>
          <VStack gap={4}>
            <BarraFiltros>
              <MultiSelector
                label="UFs do mercado"
                isLabelHidden
                size="lg"
                placeholder="Todas as UFs do filtro"
                options={UFS}
                value={ufs}
                onChange={u => mudar('uf', u.filter(ehUF))}
                triggerDisplay="labels"
                hasClear
              />
              <ToggleButton
                label={`Delegação vence em até ${ANOS_VENCIMENTO} anos`}
                size="lg"
                isPressed={vencendo}
                onPressedChange={marcado => mudar('vence', marcado ? [String(ANOS_VENCIMENTO)] : [])}
              />
            </BarraFiltros>
            {vencendo && (
              <Text color="secondary">
                {'Contado a partir de hoje sobre as datas do ano-base do SINISA; datas ' +
                  'genéricas do prestador ficam de fora.'}
              </Text>
            )}
            {carga.estado === 'carregando' && (
              <Carregando rotulo="Carregando mercado" alturas={[40, 320]} />
            )}
            {carga.estado === 'erro' && (
              <ErroAoCarregar
                titulo="Não foi possível carregar o mercado"
                onTentarDeNovo={tentarDeNovo}
              />
            )}
            {carga.estado === 'pronto' && (
              <VStack gap={2}>
                <Text color="secondary">
                  {carga.dados.total > carga.dados.municipios.length
                    ? `${carga.dados.municipios.length} de ${carga.dados.total} municípios`
                    : `${carga.dados.total} municípios`}
                </Text>
                <Table<MunicipioMercado>
                  aria-label="Municípios"
                  data={carga.dados.municipios}
                  columns={COLUNAS}
                  idKey="codigo_ibge"
                  density="compact"
                  hasHover
                  plugins={{ordenacao}}
                  emptyState={
                    <EmptyState
                      title="Sem indicadores para esse recorte"
                      description="Troque as UFs ou tire o filtro de vencimento."
                      isCompact
                    />
                  }
                />
              </VStack>
            )}
            {/* A nota de fonte fecha o conteúdo, com a série das linhas carregadas. */}
            <Atribuicao
              fonte={carga.estado === 'pronto' ? fontesDe(carga.dados.municipios) : 'SINISA'}
            />
          </VStack>
        </LayoutContent>
      }
    />
  );
}
