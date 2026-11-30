import {useSearchParams} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Table, proportional} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {ToggleButton, ToggleButtonGroup} from '@astryxdesign/core/ToggleButton';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {FiltrosEditais} from '../componentes/FiltrosEditais';
import {trocarNaConsulta} from '../dados/consulta';
import {baixarCsv, paraCsv} from '../dados/csv';
import {JANELAS_CONTRATOS, type FiltrosContratos, type JanelaContratos} from '../dados/fonte';
import {useFonte} from '../dados/FonteContext';
import {
  ehUF,
  formatarCnpj,
  formatarDia,
  formatarValor,
  linkHttp,
  localidade,
} from '../dados/formatos';
import type {ContratoAVencer} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';

const JANELA_PADRAO: JanelaContratos = 24;

function lerJanela(valor: string | null): JanelaContratos {
  const n = Number(valor);
  return JANELAS_CONTRATOS.find(j => j === n) ?? JANELA_PADRAO;
}

const aditivos = (c: ContratoAVencer): string =>
  c.termos_consultados ? String(c.aditivos) : `${c.aditivos} (termos não lidos)`;

// Piso de cada coluna: no celular a tabela rola na horizontal (região de rolagem do Table)
// em vez de quebrar o texto letra a letra; no desktop as colunas dividem a largura.
const COLUNAS = [
  {
    key: 'vigencia_fim_efetiva',
    header: 'Vence em',
    width: proportional(1, {minWidth: 104}),
    renderCell: (c: ContratoAVencer) => formatarDia(c.vigencia_fim_efetiva),
  },
  {
    key: 'orgao_nome',
    header: 'Órgão',
    width: proportional(2, {minWidth: 180}),
    renderCell: (c: ContratoAVencer) => (
      <VStack gap={1}>
        <Text>{c.orgao_nome}</Text>
        <Text type="supporting" color="secondary">
          {localidade(c.municipio, c.uf)}
        </Text>
      </VStack>
    ),
  },
  {
    key: 'fornecedor_nome',
    header: 'Fornecedor atual',
    width: proportional(2, {minWidth: 170}),
    renderCell: (c: ContratoAVencer) => (
      <VStack gap={1}>
        <Text>{c.fornecedor_nome ?? '—'}</Text>
        <Text type="supporting" color="secondary">
          {formatarCnpj(c.fornecedor_cnpj)}
        </Text>
      </VStack>
    ),
  },
  {key: 'objeto', header: 'Objeto', width: proportional(3, {minWidth: 220})},
  {
    key: 'valor_global',
    header: 'Valor',
    width: proportional(1, {minWidth: 104}),
    renderCell: (c: ContratoAVencer) => formatarValor(c.valor_global),
  },
  {
    key: 'aditivos',
    header: 'Aditivos',
    width: proportional(1, {minWidth: 112}),
    renderCell: aditivos,
  },
  {
    key: 'link_pncp',
    header: 'PNCP',
    width: proportional(1, {minWidth: 128}),
    renderCell: (c: ContratoAVencer) => {
      const destino = linkHttp(c.link_pncp);
      return destino === null ? (
        '—'
      ) : (
        <Link href={destino} target="_blank" rel="noopener noreferrer">
          Abrir no PNCP
        </Link>
      );
    },
  },
];

const CABECALHO_CSV = [
  'Vence em',
  'Vigência do contrato',
  'Órgão',
  'CNPJ do órgão',
  'Município',
  'UF',
  'Fornecedor atual',
  'CNPJ do fornecedor',
  'Objeto',
  'Valor global',
  'Aditivos',
  'Termos lidos',
  'Link PNCP',
];

const linhaCsv = (c: ContratoAVencer) => [
  formatarDia(c.vigencia_fim_efetiva),
  formatarDia(c.vigencia_fim),
  c.orgao_nome,
  formatarCnpj(c.orgao_cnpj),
  c.municipio,
  c.uf,
  c.fornecedor_nome,
  formatarCnpj(c.fornecedor_cnpj),
  c.objeto,
  // Valor com vírgula decimal: a planilha em pt-BR lê como número.
  c.valor_global === null ? null : c.valor_global.replace('.', ','),
  c.aditivos,
  c.termos_consultados ? 'sim' : 'não',
  c.link_pncp,
];

// Contratos de serviço publicados no PNCP que vencem na janela: a próxima licitação do órgão.
// Janela e UFs vivem na consulta da URL (#/contratos?meses=12&uf=SP).
export function ContratosAVencer() {
  const fonte = useFonte();
  const [consulta, setConsulta] = useSearchParams();
  const meses = lerJanela(consulta.get('meses'));
  const ufs = consulta.getAll('uf').filter(ehUF);
  const filtros: FiltrosContratos = {meses, ufs};
  const {carga, tentarDeNovo} = useCarga(
    () => fonte.contratosAVencer(filtros),
    `${meses}|${ufs.join(',')}`,
  );

  const mudar = (chave: string, valores: string[]) =>
    setConsulta(atual => trocarNaConsulta(atual, chave, valores));

  const contratos = carga.estado === 'pronto' ? carga.dados.contratos : [];
  const exportar = () =>
    baixarCsv(
      `contratos-a-vencer-${meses}-meses.csv`,
      paraCsv(CABECALHO_CSV, contratos.map(linhaCsv)),
    );

  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={6}>
          <Heading level={1}>Contratos a vencer</Heading>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={6}>
          <VStack gap={6}>
            <Text type="supporting" color="secondary">
              Contratos de serviço publicados no PNCP que vencem na janela. A data conta os
              aditivos já lidos; órgãos que não publicam contratos no PNCP ficam de fora.
            </Text>
            <ToggleButtonGroup
              label="Vencem em até"
              value={String(meses)}
              onChange={v => mudar('meses', typeof v === 'string' ? [v] : [])}>
              <HStack gap={1} wrap="wrap">
                {JANELAS_CONTRATOS.map(j => (
                  <ToggleButton key={j} label={`${j} meses`} value={String(j)} size="lg" />
                ))}
              </HStack>
            </ToggleButtonGroup>
            <FiltrosEditais ufs={ufs} onUfs={u => mudar('uf', u)} />
            {carga.estado === 'carregando' && (
              <Carregando rotulo="Carregando contratos" alturas={[48, 240]} />
            )}
            {carga.estado === 'erro' && (
              <ErroAoCarregar
                titulo="Não foi possível carregar os contratos"
                descricao="Verifique a conexão e tente de novo."
                onTentarDeNovo={tentarDeNovo}
              />
            )}
            {carga.estado === 'pronto' && (
              <VStack gap={4}>
                <HStack gap={3} align="center" wrap="wrap">
                  <Text type="supporting" color="secondary">
                    {contratos.length === 1 ? '1 contrato' : `${contratos.length} contratos`}
                  </Text>
                  <Button
                    label="Exportar CSV"
                    variant="secondary"
                    isDisabled={contratos.length === 0}
                    onClick={exportar}
                  />
                </HStack>
                <Table
                  data={contratos}
                  columns={COLUNAS}
                  idKey="id_pncp"
                  density="compact"
                  verticalAlign="top"
                  emptyState={
                    <EmptyState
                      title="Nenhum contrato vence nessa janela"
                      description="Aumente a janela ou troque as UFs."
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
