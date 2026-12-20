import {useSearchParams} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Table, proportional} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {ToggleButton, ToggleButtonGroup} from '@astryxdesign/core/ToggleButton';
import {AbasProspeccao} from '../componentes/AbasProspeccao';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {FiltrosEditais} from '../componentes/FiltrosEditais';
import {trocarNaConsulta} from '../dados/consulta';
import {baixarCsv, numeroCsv, paraCsv, textoCsv} from '../dados/csv';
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

/** Texto principal e, abaixo, o de apoio (menor e mais claro). */
function DuasLinhas({principal, apoio}: {principal: string; apoio?: string | null}) {
  return (
    <VStack gap={1}>
      <Text>{principal}</Text>
      {apoio ? (
        <Text type="supporting" color="secondary">
          {apoio}
        </Text>
      ) : null}
    </VStack>
  );
}

// "Vence em": rescindido em destaque (o órgão precisa contratar de novo); sem os termos lidos,
// a data é a do contrato e fica "a confirmar" (o PNCP não a atualiza com os aditivos).
function Vencimento({c}: {c: ContratoAVencer}) {
  if (c.rescindido_em !== null) {
    return (
      <VStack gap={1}>
        <Text weight="semibold" color="accent">
          {`Rescindido em ${formatarDia(c.rescindido_em)}`}
        </Text>
        <Text type="supporting" color="secondary">
          oportunidade: o órgão precisa contratar de novo
        </Text>
      </VStack>
    );
  }
  // TCE-PE: em execução com a data informada já vencida (a remessa não traz o aditivo).
  if (c.vencido_na_fonte) {
    return (
      <DuasLinhas
        principal={`Vencido no TCE-PE em ${formatarDia(c.vigencia_fim_efetiva)}`}
        apoio="provável prorrogação, confirmar"
      />
    );
  }
  return (
    <DuasLinhas
      principal={formatarDia(c.vigencia_fim_efetiva)}
      apoio={c.termos_consultados ? null : 'a confirmar (aditivos não lidos)'}
    />
  );
}

/** Data de vencimento e, se o TCE-PE marca o contrato como suspenso, o selo. */
function VencimentoComSelo({c}: {c: ContratoAVencer}) {
  if (!c.suspenso) return <Vencimento c={c} />;
  return (
    <VStack gap={1}>
      <Vencimento c={c} />
      <Text type="supporting" weight="semibold" color="accent">
        suspenso
      </Text>
    </VStack>
  );
}

const valorComOriginal = (c: ContratoAVencer) => (
  <DuasLinhas
    principal={formatarValor(c.valor_atual ?? c.valor_original)}
    apoio={c.valor_atual === null ? null : `original ${formatarValor(c.valor_original)}`}
  />
);

// Piso de cada coluna: no celular a tabela rola na horizontal (região de rolagem do Table)
// em vez de quebrar o texto letra a letra; no desktop as colunas dividem a largura.
const COLUNAS = [
  {
    key: 'vigencia_fim_efetiva',
    header: 'Vence em',
    width: proportional(1, {minWidth: 116}),
    renderCell: (c: ContratoAVencer) => <VencimentoComSelo c={c} />,
  },
  {
    key: 'orgao_nome',
    header: 'Órgão',
    width: proportional(2, {minWidth: 180}),
    renderCell: (c: ContratoAVencer) => (
      <DuasLinhas principal={c.orgao_nome} apoio={localidade(c.municipio, c.uf)} />
    ),
  },
  {
    key: 'fornecedor_nome',
    header: 'Fornecedor atual',
    width: proportional(2, {minWidth: 170}),
    renderCell: (c: ContratoAVencer) => (
      <DuasLinhas
        principal={c.fornecedor_nome ?? 'nome não informado'}
        apoio={formatarCnpj(c.fornecedor_cnpj)}
      />
    ),
  },
  {key: 'objeto', header: 'Objeto', width: proportional(2, {minWidth: 200})},
  {
    key: 'valor_original',
    header: 'Valor',
    width: proportional(1, {minWidth: 112}),
    renderCell: valorComOriginal,
  },
  {
    key: 'aditivos',
    header: 'Aditivos',
    width: proportional(1, {minWidth: 96}),
    renderCell: (c: ContratoAVencer) => (c.termos_consultados ? String(c.aditivos) : 'não lidos'),
  },
  // Fonte do contrato: o PNCP ou, para a Compesa (que não publica no PNCP), o TCE-PE.
  {
    key: 'link_pncp',
    header: 'Fonte',
    width: proportional(1, {minWidth: 112}),
    renderCell: (c: ContratoAVencer) => {
      const destino = linkHttp(c.link_pncp);
      return destino === null ? (
        c.fonte
      ) : (
        <Link href={destino} target="_blank" rel="noopener noreferrer">
          {`Abrir no ${c.fonte}`}
        </Link>
      );
    },
  },
];

const CABECALHO_CSV = [
  'Vence em',
  'Vigência a confirmar',
  'Rescindido em',
  'Vigência do contrato',
  'Órgão',
  'CNPJ do órgão',
  'Município',
  'UF',
  'Fornecedor atual',
  'CNPJ do fornecedor',
  'Objeto',
  'Valor original',
  'Valor atual',
  'Aditivos',
  'Link',
  'Fonte',
];

// Texto livre do PNCP (órgão, fornecedor, objeto, município) passa pela proteção de fórmula;
// valor vai com vírgula decimal (a planilha em pt-BR lê como número, o negativo inclusive).
const linhaCsv = (c: ContratoAVencer): string[] => [
  formatarDia(c.vigencia_fim_efetiva),
  c.termos_consultados ? 'não' : 'sim',
  c.rescindido_em === null ? '' : formatarDia(c.rescindido_em),
  formatarDia(c.vigencia_fim),
  textoCsv(c.orgao_nome),
  formatarCnpj(c.orgao_cnpj),
  textoCsv(c.municipio ?? ''),
  c.uf ?? '',
  textoCsv(c.fornecedor_nome ?? ''),
  formatarCnpj(c.fornecedor_cnpj),
  textoCsv(c.objeto),
  numeroCsv(c.valor_original),
  numeroCsv(c.valor_atual),
  c.termos_consultados ? String(c.aditivos) : '',
  c.link_pncp,
  c.fonte,
];

/** "N contratos", ou o aviso de lista cortada quando a API devolveu menos que o total. */
function contagem(mostrados: number, total: number): string {
  if (total > mostrados) {
    const n = (v: number) => v.toLocaleString('pt-BR');
    return `Mostrando ${n(mostrados)} de ${n(total)} contratos: filtre por UF ou diminua a janela para ver todos`;
  }
  return mostrados === 1 ? '1 contrato' : `${mostrados} contratos`;
}

// Contratos publicados no PNCP (e os da Compesa, pelo TCE-PE) que vencem na janela (ou foram
// rescindidos): a próxima licitação do órgão.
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
  const total = carga.estado === 'pronto' ? carga.dados.total : 0;
  const exportar = () =>
    baixarCsv(
      `contratos-a-vencer-${meses}-meses.csv`,
      paraCsv(CABECALHO_CSV, contratos.map(linhaCsv)),
    );

  return (
    <Layout
      header={
        <LayoutHeader padding={6}>
          <VStack gap={3}>
            <Heading level={1}>Contratos a vencer</Heading>
            <AbasProspeccao atual="/contratos" />
          </VStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={6}>
          <VStack gap={6}>
            <Text type="supporting" color="secondary">
              Contratos de serviço e obra publicados no PNCP que vencem na janela, e os
              rescindidos há até 12 meses. A data conta os aditivos já lidos; órgãos que não
              publicam contratos no PNCP ficam de fora.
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
                    {contagem(contratos.length, total)}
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
