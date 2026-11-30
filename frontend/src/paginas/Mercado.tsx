import {useSearchParams} from 'react-router';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {MultiSelector} from '@astryxdesign/core/MultiSelector';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Table, type TableColumn, useTableSortable} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {ToggleButton} from '@astryxdesign/core/ToggleButton';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import type {FiltrosMercado} from '../dados/fonte';
import {useFonte} from '../dados/FonteContext';
import {
  UFS,
  ehUF,
  formatarMesAno,
  formatarPercentual100,
  formatarPerdasLigacao,
  formatarPopulacao,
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

const COLUNAS: TableColumn<MunicipioMercado>[] = [
  {
    key: 'municipio',
    header: 'Município',
    renderCell: m => `${m.municipio}/${m.uf}`,
  },
  {
    key: 'prestador',
    header: 'Prestador',
    renderCell: m => m.sigla_prestador ?? m.prestador ?? '—',
  },
  {key: 'potencial', header: 'Potencial', align: 'end', sortable: true},
  {
    key: 'perdas_distribuicao',
    header: 'Perdas',
    align: 'end',
    sortable: true,
    renderCell: m => formatarPercentual100(m.perdas_distribuicao),
  },
  {
    key: 'perdas_por_ligacao',
    header: 'Por ligação',
    align: 'end',
    sortable: true,
    renderCell: m => formatarPerdasLigacao(m.perdas_por_ligacao),
  },
  {
    key: 'hidrometracao',
    header: 'Hidrometração',
    align: 'end',
    sortable: true,
    renderCell: m => formatarPercentual100(m.hidrometracao),
  },
  {
    key: 'populacao_atendida',
    header: 'População atendida',
    align: 'end',
    sortable: true,
    renderCell: m => formatarPopulacao(m.populacao_atendida ?? m.populacao_total),
  },
  {
    key: 'termino_delegacao',
    header: 'Fim da delegação',
    sortable: true,
    renderCell: m => (m.termino_delegacao === null ? '—' : formatarMesAno(m.termino_delegacao)),
  },
  {
    key: 'editais_total',
    header: 'Editais vistos',
    align: 'end',
    renderCell: m => `${m.editais_total} (${m.editais_abertos} abertos)`,
  },
];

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
        <LayoutHeader hasDivider padding={6}>
          <VStack gap={1}>
            <Heading level={1}>Mercado</Heading>
            <Text type="supporting" color="secondary">
              Indicadores de água por município (SINISA, Ministério das Cidades): perdas na
              distribuição, perdas por ligação, hidrometração e fim da delegação, com os editais
              que o radar já viu em cada um.
            </Text>
          </VStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={6}>
          <VStack gap={4}>
            <HStack gap={2} wrap="wrap" vAlign="center">
              <MultiSelector
                label="UFs do mercado"
                placeholder="Todas as UFs do filtro"
                options={UFS}
                value={ufs}
                onChange={u => mudar('uf', u.filter(ehUF))}
                triggerDisplay="labels"
                hasClear
              />
              <ToggleButton
                label={`Delegação vence em até ${ANOS_VENCIMENTO} anos`}
                isPressed={vencendo}
                onPressedChange={marcado => mudar('vence', marcado ? [String(ANOS_VENCIMENTO)] : [])}
              />
            </HStack>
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
                <Text type="supporting" color="secondary">
                  {carga.dados.total > carga.dados.municipios.length
                    ? `${carga.dados.municipios.length} de ${carga.dados.total} municípios`
                    : `${carga.dados.total} municípios`}
                </Text>
                <Table<MunicipioMercado>
                  data={carga.dados.municipios}
                  columns={COLUNAS}
                  idKey="codigo_ibge"
                  density="compact"
                  hasHover
                  plugins={{ordenacao}}
                  emptyState={
                    <EmptyState
                      title="Sem indicadores para esse recorte"
                      description="Carregue o CSV do SINISA (radar mercado carregar) ou troque as UFs."
                      isCompact
                    />
                  }
                />
              </VStack>
            )}
          </VStack>
        </LayoutContent>
      }
    />
  );
}
