import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Table, type TableColumn} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {ToggleButton, ToggleButtonGroup} from '@astryxdesign/core/ToggleButton';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {FiltrosEditais} from '../componentes/FiltrosEditais';
import {ROTULOS_MOTIVO_PCA, baixarArquivo, csvVaiSair} from '../dados/csv';
import {useFonte} from '../dados/FonteContext';
import {
  formatarDataHora,
  formatarMesAno,
  formatarValor,
  localidade,
  nomeLinha,
} from '../dados/formatos';
import type {ItemVaiSair} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';
import {useFiltrosDaUrl} from '../dados/useFiltrosDaUrl';

const PERIODOS = [3, 6, 12, 24] as const;
const PERIODO_PADRAO = 12;

function lerMeses(valor: string | null): number {
  const n = Number(valor);
  return PERIODOS.some(p => p === n) ? n : PERIODO_PADRAO;
}

const COLUNAS: TableColumn<ItemVaiSair>[] = [
  {key: 'data_desejada', header: 'Mês', renderCell: i => formatarMesAno(i.data_desejada)},
  {
    key: 'orgao_nome',
    header: 'Órgão',
    renderCell: i => (
      <VStack gap={0}>
        <Text>{i.orgao_nome}</Text>
        <Text type="supporting" color="secondary">
          {localidade(i.municipio, i.uf)}
        </Text>
      </VStack>
    ),
  },
  {
    key: 'descricao',
    header: 'O que vai contratar',
    renderCell: i => (
      <VStack gap={0}>
        <Text>{i.descricao ?? i.classificacao ?? 'sem descrição no PCA'}</Text>
        <Text type="supporting" color="secondary">
          {[i.linhas.map(nomeLinha).join(', '), ROTULOS_MOTIVO_PCA[i.motivo]]
            .filter(p => p !== '')
            .join(' · ')}
        </Text>
      </VStack>
    ),
  },
  {key: 'valor_estimado', header: 'Valor', align: 'end', renderCell: i => formatarValor(i.valor_estimado)},
  {
    key: 'publicado',
    header: 'Situação',
    renderCell: i =>
      i.edital_id === null ? (
        'previsto'
      ) : (
        <Link href={`/edital/${encodeURIComponent(i.edital_id)}`}>edital publicado</Link>
      ),
  },
];

// "Vai sair": o Plano de Contratações Anual (PCA) dos órgãos mostra o que eles querem contratar
// meses antes do edital. Tabela compacta por mês desejado; filtros na URL, como na Lista.
export function VaiSair() {
  const fonte = useFonte();
  const {consulta, mudar, linha, ufs, linhaEUfs} = useFiltrosDaUrl();
  const meses = lerMeses(consulta.get('meses'));
  const soPrevistos = consulta.get('previstos') === 'true';
  const {carga, tentarDeNovo} = useCarga(
    () => fonte.vaiSair({meses, ufs}),
    `${meses}|${ufs.join(',')}`,
  );
  const itens =
    carga.estado === 'pronto'
      ? carga.dados.itens
          .filter(i => linha === null || i.linhas.includes(linha))
          .filter(i => !soPrevistos || !i.publicado)
      : [];

  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={6}>
          <VStack gap={1}>
            <Heading level={1}>Vai sair</Heading>
            <Text type="supporting" color="secondary">
              O que os órgãos planejam contratar, pelo Plano de Contratações Anual publicado no PNCP.
            </Text>
          </VStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={6}>
          <VStack gap={6}>
            <ToggleButtonGroup
              label="Período"
              value={String(meses)}
              onChange={v => mudar('meses', typeof v === 'string' ? [v] : [])}>
              <HStack gap={1} wrap="wrap">
                {PERIODOS.map(p => (
                  <ToggleButton key={p} label={`${p} meses`} value={String(p)} size="lg" />
                ))}
              </HStack>
            </ToggleButtonGroup>
            <FiltrosEditais {...linhaEUfs} />
            <HStack gap={2} wrap="wrap" align="center">
              <ToggleButton
                label="Só os que ainda não viraram edital"
                size="lg"
                isPressed={soPrevistos}
                onPressedChange={marcado => mudar('previstos', marcado ? ['true'] : [])}
              />
              <Button
                label="Baixar CSV"
                variant="secondary"
                isDisabled={itens.length === 0}
                onClick={() => baixarArquivo(`vai-sair-${meses}-meses.csv`, csvVaiSair(itens))}
              />
            </HStack>
            {carga.estado === 'carregando' && (
              <Carregando rotulo="Carregando o que vai sair" alturas={[48, 48, 48]} />
            )}
            {carga.estado === 'erro' && (
              <ErroAoCarregar
                titulo="Não foi possível carregar o que vai sair"
                descricao="Verifique a conexão e tente de novo."
                onTentarDeNovo={tentarDeNovo}
              />
            )}
            {carga.estado === 'pronto' && (
              <VStack gap={2}>
                <Text type="supporting" color="secondary">
                  {`${itens.length} itens · PCA lido em ${formatarDataHora(carga.dados.lido_em)}`}
                </Text>
                <Table
                  data={itens}
                  columns={COLUNAS}
                  idKey="id"
                  density="compact"
                  verticalAlign="top"
                  hasHover
                  emptyState={
                    <EmptyState
                      title="Nada previsto com esses filtros"
                      description="Aumente o período ou troque a linha e as UFs."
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
