import {useState} from 'react';
import {Banner} from '@astryxdesign/core/Banner';
import {Divider} from '@astryxdesign/core/Divider';
import {Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {StatusDot, type StatusDotVariant} from '@astryxdesign/core/StatusDot';
import {proportional, Table} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Timestamp} from '@astryxdesign/core/Timestamp';
import {CabecalhoPagina} from '../componentes/CabecalhoPagina';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {useFonte} from '../dados/FonteContext';
import {formatarDataHora, NOMES_FONTE} from '../dados/formatos';
import type {FonteEdital, MetricasIa, SaudeFonte, SaudeIa} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';

type Situacao = SaudeFonte['situacao'];

const SITUACOES: Record<Situacao, {rotulo: string; variante: StatusDotVariant}> = {
  em_dia: {rotulo: 'Em dia', variante: 'success'},
  atrasada: {rotulo: 'Atrasada', variante: 'warning'},
  falhou: {rotulo: 'Falhou', variante: 'error'},
  sem_leitura: {rotulo: 'Sem leitura', variante: 'neutral'},
};

// A API manda só a categoria da falha, nunca o texto do erro (ele traz o endereço da fonte).
const PROBLEMAS: Record<NonNullable<SaudeFonte['problema']>, string> = {
  tempo_esgotado: 'O site não respondeu a tempo',
  conexao: 'O site recusou a conexão',
  resposta_invalida: 'O site respondeu de um jeito inesperado',
  outro: 'A leitura falhou',
};

const precisaDeAtencao = (f: SaudeFonte): boolean =>
  f.situacao === 'falhou' || f.situacao === 'atrasada';

/** O que aconteceu na última leitura terminada, em uma frase. */
function oQueAconteceu(f: SaudeFonte): string {
  if (f.situacao === 'falhou') return PROBLEMAS[f.problema ?? 'outro'];
  if (f.situacao === 'sem_leitura') return 'Esta fonte ainda não foi lida';
  if (f.situacao === 'atrasada') {
    return f.dados_de === null
      ? 'A leitura rodou, mas ainda não chegou nenhum dado'
      : 'Não chega dado novo há mais tempo que o esperado';
  }
  // No PNCP `registros` é de uma janela (um dia e uma modalidade), não da leitura inteira:
  // mostrar o número passaria por total do dia.
  // Zero registros não é notícia ("com 0 registros" parecia defeito): fica só a conclusão.
  return f.registros === null || f.registros === 0 || f.fonte === 'pncp'
    ? 'Leitura concluída'
    : `Leitura concluída, com ${f.registros} ${f.registros === 1 ? 'registro' : 'registros'}`;
}

/** A rodada mais recente, que pode ainda estar em andamento. */
function ultimaRodada(f: SaudeFonte): string | null {
  if (f.ultima_execucao === null) return null;
  const quando = formatarDataHora(f.ultima_execucao);
  return f.ultimo_status === 'em_andamento'
    ? `Nova leitura em andamento desde ${quando}`
    : `Última leitura em ${quando}`;
}

function CelulaSituacao({fonte}: {fonte: SaudeFonte}) {
  const {rotulo, variante} = SITUACOES[fonte.situacao];
  return (
    <HStack gap={2} vAlign="center">
      <StatusDot variant={variante} label={rotulo} />
      <Text type="body">{rotulo}</Text>
    </HStack>
  );
}

function CelulaUltimoDado({fonte}: {fonte: SaudeFonte}) {
  if (fonte.dados_de === null) return <Text type="body">—</Text>;
  return (
    <VStack gap={1}>
      <Text type="body">{formatarDataHora(fonte.dados_de)}</Text>
      <Timestamp value={fonte.dados_de} format="relative" hasTooltip={false} />
    </VStack>
  );
}

function CelulaOQueAconteceu({fonte}: {fonte: SaudeFonte}) {
  const rodada = ultimaRodada(fonte);
  return (
    <VStack gap={1}>
      <Text type="body">{oQueAconteceu(fonte)}</Text>
      {rodada !== null && (
        <Text type="supporting" color="secondary">
          {rodada}
        </Text>
      )}
    </VStack>
  );
}

// Pesos iguais aos pisos (em décimos), com sobra para a frase.
const COLUNAS = [
  {
    key: 'fonte',
    header: 'Fonte',
    width: proportional(14, {minWidth: 140}),
    renderCell: (f: SaudeFonte) => NOMES_FONTE[f.fonte],
  },
  {
    key: 'situacao',
    header: 'Situação',
    width: proportional(13, {minWidth: 130}),
    renderCell: (f: SaudeFonte) => <CelulaSituacao fonte={f} />,
  },
  {
    key: 'dados_de',
    header: 'Último dado',
    width: proportional(16, {minWidth: 160}),
    renderCell: (f: SaudeFonte) => <CelulaUltimoDado fonte={f} />,
  },
  {
    key: 'aconteceu',
    header: 'O que aconteceu',
    width: proportional(30, {minWidth: 240}),
    renderCell: (f: SaudeFonte) => <CelulaOQueAconteceu fonte={f} />,
  },
  {
    key: 'pendentes',
    header: 'Pendentes',
    align: 'end' as const,
    width: proportional(9, {minWidth: 90}),
    renderCell: (f: SaudeFonte) => String(f.pendentes),
  },
];

/** Faixa no topo quando alguma fonte falhou ou está atrasada: diz quais e o que aconteceu. */
function AvisoDasFontes({fontes}: {fontes: SaudeFonte[]}) {
  const comProblema = fontes.filter(precisaDeAtencao);
  if (comProblema.length === 0) return null;
  const titulo =
    comProblema.length === 1
      ? '1 fonte precisa de atenção'
      : `${comProblema.length} fontes precisam de atenção`;
  return (
    <Banner
      status={comProblema.some(f => f.situacao === 'falhou') ? 'error' : 'warning'}
      title={titulo}
      collapsible={false}>
      <VStack gap={1}>
        {comProblema.map(f => (
          <Text key={f.fonte} type="body">
            {`${NOMES_FONTE[f.fonte]}: ${oQueAconteceu(f)}`}
          </Text>
        ))}
      </VStack>
    </Banner>
  );
}

function Coletas({fontes}: {fontes: SaudeFonte[]}) {
  return (
    <VStack gap={4}>
      <AvisoDasFontes fontes={fontes} />
      <Table
        aria-label="Fontes"
        data={fontes}
        columns={COLUNAS}
        idKey="fonte"
        verticalAlign="top"
      />
      <Text color="secondary">
        Pendentes é o que já foi coletado e ainda não virou edital na lista.
      </Text>
    </VStack>
  );
}

const ehFonte = (v: string): v is FonteEdital => Object.hasOwn(NOMES_FONTE, v);
const nomeNaIa = (fonte: string): string =>
  fonte === 'todas' ? 'Todas as fontes' : ehFonte(fonte) ? NOMES_FONTE[fonte] : fonte;
const contar = (n: number, um: string, varios: string): string => `${n} ${n === 1 ? um : varios}`;

function resumoDaIa(m: MetricasIa): string {
  return [
    contar(m.incompletas, 'análise incompleta', 'análises incompletas'),
    contar(m.editais_leitura_parcial, 'com leitura parcial', 'com leitura parcial'),
    contar(m.versao_antiga, 'em versão antiga', 'em versão antiga'),
  ].join(' · ');
}

// Mesma tabela das fontes de cima (e a mesma primeira coluna): as duas seções alinham entre si
// e com a margem da página. Em lista, o texto ficava 8 px para dentro.
const COLUNAS_DA_IA = [
  {
    key: 'fonte',
    header: 'Fonte',
    width: proportional(14, {minWidth: 140}),
    renderCell: (m: MetricasIa) => nomeNaIa(m.fonte),
  },
  {
    key: 'analises',
    header: 'Como foram as análises',
    width: proportional(36, {minWidth: 300}),
    renderCell: (m: MetricasIa) => resumoDaIa(m),
  },
  {
    key: 'editais',
    header: 'Editais analisados',
    align: 'end' as const,
    width: proportional(13, {minWidth: 130}),
    renderCell: (m: MetricasIa) => contar(m.editais, 'edital', 'editais'),
  },
];

function FontesDaIa({saude}: {saude: SaudeIa}) {
  const [dias, setDias] = useState(String(saude.janelas[0]?.dias ?? ''));
  const janela = saude.janelas.find(j => String(j.dias) === dias);
  return (
    <VStack gap={3}>
      <SegmentedControl value={dias} onChange={setDias} label="Período da análise por IA" size="sm">
        {saude.janelas.map(j => (
          <SegmentedControlItem key={j.dias} value={String(j.dias)} label={`${j.dias} dias`} />
        ))}
      </SegmentedControl>
      {janela === undefined || janela.fontes.length === 0 ? (
        <Text type="body" color="secondary">
          Nenhum edital analisado no período.
        </Text>
      ) : (
        <Table
          aria-label="Análise por IA, por fonte"
          data={janela.fontes}
          columns={COLUNAS_DA_IA}
          idKey="fonte"
        />
      )}
      {saude.editais_versao_antiga > 0 && (
        <Text color="secondary">
          {`${contar(saude.editais_versao_antiga, 'edital foi analisado', 'editais foram analisados')} com uma versão anterior das instruções da IA.`}
        </Text>
      )}
    </VStack>
  );
}

/** Saúde da IA por fonte (`GET /api/saude-ia`): quantos editais foram analisados e como. */
function SaudeDaIa() {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(() => fonte.saudeIa(), 'saude-ia');
  return (
    <VStack gap={3} role="region" aria-label="Análise por IA">
      <Heading level={2}>Análise por IA</Heading>
      {carga.estado === 'carregando' && (
        <Carregando rotulo="Carregando a saúde da IA" alturas={[32, 96]} />
      )}
      {carga.estado === 'erro' && (
        <ErroAoCarregar
          titulo="Não foi possível carregar a saúde da IA"
          onTentarDeNovo={tentarDeNovo}
        />
      )}
      {carga.estado === 'pronto' &&
        (carga.dados === null ? (
          <Text type="body" color="secondary">
            A análise por IA está desligada neste ambiente.
          </Text>
        ) : (
          <FontesDaIa saude={carga.dados} />
        ))}
    </VStack>
  );
}

// Saúde das coletas, a partir do template `dashboard-alert-rail`: cabeçalho, a faixa de aviso
// e a tabela das fontes. O template põe o segundo bloco num painel ao lado; aqui a saúde da IA
// fica abaixo, porque com o painel a tabela de cinco colunas não cabe em 1280 px sem rolar.
export function Saude() {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(() => fonte.saudeColetas(), 'saude-coletas');
  return (
    <Layout
      header={
        <CabecalhoPagina
          titulo="Saúde das coletas"
          subtitulo="Se cada fonte de editais foi lida e de quando é o dado mais novo."
        />
      }
      content={
        <LayoutContent padding={6}>
          <VStack gap={6}>
            {carga.estado === 'carregando' && (
              <Carregando rotulo="Carregando a saúde das coletas" alturas={[48, 240]} />
            )}
            {carga.estado === 'erro' && (
              <ErroAoCarregar
                titulo="Não foi possível carregar a saúde das coletas"
                descricao="Verifique a conexão e tente de novo."
                onTentarDeNovo={tentarDeNovo}
              />
            )}
            {carga.estado === 'pronto' && <Coletas fontes={carga.dados.fontes} />}
            <Divider />
            <SaudeDaIa />
          </VStack>
        </LayoutContent>
      }
    />
  );
}
