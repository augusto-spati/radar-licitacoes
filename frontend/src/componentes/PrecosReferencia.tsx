import {VStack} from '@astryxdesign/core/Stack';
import {proportional, Table, type TableColumn} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {
  formatarMesAno,
  formatarPercentual,
  formatarReais,
  LEI_DO_PISO,
  naturezaDoObjeto,
  nomeLinha,
  nomeUnidade,
} from '../dados/formatos';
import type {EditalResumo, Historico, Precos, ReferenciaPreco, Regua} from '../dados/tipos';
import type {Carga} from '../dados/useCarga';
import {Carregando, ErroAoCarregar} from './EstadoCarga';
import {recorte} from './ReguaDesconto';

// Nomes de tela das chaves dos serviços-padrão (config/servicos.toml e
// src/radar/precos/servicos.py). Valor novo sem nome aqui aparece como veio da API.
const MATERIAIS: Record<string, string> = {
  pvc: 'PVC',
  pead: 'PEAD',
  fofo: 'ferro fundido',
  ceramico: 'cerâmico',
};
const ESCOPOS: Record<string, string> = {
  material: 'só o tubo',
  assentamento: 'só assentamento',
  completo: 'fornecimento e assentamento',
};
const FAIXAS: Record<string, string> = {
  ate_1_5m: 'até 1,5 m',
  '1_5_a_3m': '1,5 a 3 m',
  '3_a_6m': '3 a 6 m',
};

const nome = (nomes: Record<string, string>, valor: string) => nomes[valor] ?? valor;
/** "14 processos (37 itens)"; sem o parêntese quando cada processo tem um item. */
function casos(processos: number, itens: number): string {
  const p = processos === 1 ? '1 processo' : `${processos} processos`;
  if (itens === processos) return p;
  return `${p} (${itens === 1 ? '1 item' : `${itens} itens`})`;
}

// Fontes do estimado (src/radar/precos/modelos.py, `Origem`).
const ORIGENS: Record<string, string> = {
  tce_pe: 'TCE-PE',
  pncp_planilha: 'planilhas de editais do PNCP',
};

/**
 * "PE (TCE-PE)"; fora da UF do edital, "SP (planilhas de editais do PNCP) — sem dados na
 * UF do edital". Nunca "Brasil".
 */
function origem(r: ReferenciaPreco, ufEdital: string | null): string {
  const fontes = r.origens.map(o => nome(ORIGENS, o)).join(', ');
  const ufs = fontes === '' ? r.ufs.join(', ') : `${r.ufs.join(', ')} (${fontes})`;
  if (r.abrangencia === 'uf' || ufEdital === null) return ufs;
  const falta = r.ufs.includes(ufEdital) ? 'poucos dados' : 'sem dados';
  return `${ufs} — ${falta} na UF do edital`;
}

/** "Rede de água · PVC DN 150 · fornecimento e assentamento (m)". */
function titulo(r: ReferenciaPreco): string {
  const tubo = [
    r.material === null ? null : nome(MATERIAIS, r.material),
    r.dn === null ? null : `DN ${r.dn}`,
  ].filter(p => p !== null);
  const partes = [
    r.rotulo,
    tubo.length === 0 ? null : tubo.join(' '),
    r.escopo === null ? null : nome(ESCOPOS, r.escopo),
    r.faixa === null ? null : nome(FAIXAS, r.faixa),
  ].filter(p => p !== null);
  return `${partes.join(' · ')} (${nomeUnidade(r.unidade)})`;
}

/** "preços de 05/2025 a 06/2025" (ou de um mês só); sem data-base, nada. */
function periodo({data_base_inicio: inicio, data_base_fim: fim}: ReferenciaPreco): string | null {
  if (inicio === null || fim === null) return null;
  const [de, ate] = [formatarMesAno(inicio), formatarMesAno(fim)];
  return de === ate ? `preços de ${de}` : `preços de ${de} a ${ate}`;
}

// Abaixo de tantas amostras (processos do estimado) a referência não basta sozinha: o Banco
// de Preços pede justificativa com menos de 3 preços (o mesmo `CASOS_MINIMOS` do back).
const AMOSTRAS_MINIMAS = 3;

const COLUNAS: TableColumn<Linha>[] = [
  {
    key: 'servico',
    header: 'Serviço',
    width: proportional(3, {minWidth: 180}),
    renderCell: ({r}) => <Text type="supporting">{titulo(r)}</Text>,
  },
  {key: 'unidade', header: 'Un.', renderCell: ({r}) => nomeUnidade(r.unidade)},
  {
    key: 'amostras',
    header: 'Amostras',
    align: 'end',
    renderCell: ({r}) => (
      <VStack gap={1} hAlign="end">
        <Text type="supporting">{String(r.processos_estimado)}</Text>
        {r.processos_estimado < AMOSTRAS_MINIMAS && (
          <Token label="menos de 3" size="sm" color="yellow" />
        )}
      </VStack>
    ),
  },
  ...(
    [
      ['minimo_estimado', 'Mín.'],
      ['p25_estimado', 'P25'],
      ['mediana_estimado', 'Mediana'],
      ['p75_estimado', 'P75'],
      ['maximo_estimado', 'Máx.'],
    ] as const
  ).map(
    ([campo, rotulo]): TableColumn<Linha> => ({
      key: campo,
      header: rotulo,
      align: 'end',
      renderCell: ({r}) => formatarReais(r[campo]),
    }),
  ),
  {
    key: 'desconto',
    header: 'Desconto por item (TCE-PE)',
    align: 'end',
    renderCell: ({r}) =>
      r.processos_contratado === 0 ? (
        '—'
      ) : (
        <VStack gap={0} hAlign="end">
          <Text type="supporting">{formatarPercentual(r.desconto_mediano)}</Text>
          <Text type="supporting" color="secondary">
            {`contratado ${formatarReais(r.mediana_contratado)} sobre estimado ` +
              `${formatarReais(r.mediana_estimado_contratados)} dos mesmos itens, ` +
              casos(r.processos_contratado, r.itens_contratado)}
          </Text>
        </VStack>
      ),
  },
  {
    key: 'base',
    header: 'Data-base e fonte',
    width: proportional(2, {minWidth: 160}),
    renderCell: ({r, ufEdital}) => (
      <VStack gap={0}>
        <Text type="supporting">{periodo(r) ?? 'sem data-base'}</Text>
        <Text type="supporting" color="secondary">
          {origem(r, ufEdital)}
        </Text>
      </VStack>
    ),
  },
];

type Linha = {id: number; r: ReferenciaPreco; ufEdital: string | null};

const SEM_PRECOS = (
  <Text type="body" color="secondary">
    Sem preços de referência para as linhas deste edital.
  </Text>
);

function Lista({precos}: {precos: Precos}) {
  if (precos.referencias.length === 0) return SEM_PRECOS;
  return (
    <VStack gap={2}>
      <Table<Linha>
        data={precos.referencias.map((r, i) => ({id: i, r, ufEdital: precos.uf}))}
        columns={COLUNAS}
        idKey="id"
        aria-label="Preços de referência por serviço"
        density="compact"
        verticalAlign="top"
      />
      <Text type="supporting" color="secondary">
        Estimado é o preço do órgão, com BDI, por unidade: TCE-PE e planilhas de editais do PNCP.
        Mín., P25, mediana, P75 e máx. são das medianas de cada processo (amostra = processo).
        Desconto por item: 1 − contratado ÷ estimado dos mesmos itens, só Pernambuco (TCE-PE);
        não é o desconto do vencedor por contratação, que dá o corte provável acima.
        Datas-base diferentes, sem correção monetária.
      </Text>
      {precos.referencias.some(r => r.processos_estimado < AMOSTRAS_MINIMAS) && (
        <Text type="supporting" color="secondary">
          Com menos de 3 amostras a referência não basta sozinha: confira com outra fonte antes de
          usar o número.
        </Text>
      )}
    </VStack>
  );
}

// Abaixo de tantos casos a régua não dá corte provável (o mesmo corte das amostras de preço).
const CASOS_CORTE = 3;
// Lei 14.133, art. 59, § 4º (obras e engenharia): 75% do estimado, presunção relativa.
const PISO_14133 = 0.75;
// Lei 13.303, art. 56, § 3º: 70% do menor entre orçamento e média das propostas; aqui só o teto.
const TETO_13303 = 0.7;

/** A régua da linha de serviço do edital (a primeira) com mediana e pelo menos 3 casos. */
function reguaDoCorte(reguas: Regua[], linha: string | null): {regua: Regua | null; casos: number} {
  const da = reguas.filter(r => r.linha === linha && r.mediana !== null);
  return {
    regua: da.find(r => r.casos >= CASOS_CORTE) ?? null,
    casos: Math.max(0, ...da.map(r => r.casos)),
  };
}

const primeiraMaiuscula = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);

const vezes = (valor: number, fracao: string | null) => valor * (1 - Number(fracao ?? NaN));

type DadosEdital = Pick<EditalResumo, 'valor_estimado' | 'valor_do_edital' | 'objeto' | 'linhas'>;
type PropsEstimativas = {edital: DadosEdital; historico: Carga<Historico | null>};

const SUPORTE = (texto: string) => (
  <Text type="supporting" color="secondary">
    {texto}
  </Text>
);

/**
 * Topo da tabela: corte provável (estimado × (1 − desconto mediano do vencedor por contratação))
 * e o piso de inexequibilidade pelo regime do órgão. São estimativas, não o preço que ganha.
 * Nada aparece antes do histórico, que diz o regime e traz a régua.
 */
function Estimativas({edital, historico}: PropsEstimativas) {
  if (historico.estado === 'carregando') return SUPORTE('Corte e piso: aguardando o histórico do órgão.');
  if (historico.estado === 'erro' || historico.dados === null) {
    return SUPORTE('Sem histórico do órgão: não dá para estimar o corte nem o piso.');
  }
  const valor = edital.valor_estimado === null ? NaN : Number(edital.valor_estimado);
  if (!Number.isFinite(valor) || valor <= 0) {
    return SUPORTE('Sem valor estimado no edital: não dá para estimar o corte nem o piso.');
  }
  const {regime, reguas} = historico.dados;
  const estimado = formatarReais(valor) + (edital.valor_do_edital ? ' (valor tirado do edital)' : '');
  const linha = edital.linhas[0] ?? null;
  const {regua, casos: n} = reguaDoCorte(reguas, linha);
  const corte = regua === null ? null : vezes(valor, regua.mediana);
  const faixaBaixa = regua === null ? null : vezes(valor, regua.p75);
  const textoCorte =
    regua === null || corte === null
      ? `Corte provável: poucos casos (${n}) na linha ${linha === null ? 'do edital' : nomeLinha(linha)} ` +
        'para estimar.'
      : `Corte provável (estimativa): ${formatarReais(corte)}, com o desconto mediano do vencedor por ` +
        `contratação de ${formatarPercentual(regua.mediana)} (${recorte(regua)}; ${regua.casos} casos; ` +
        `faixa ${formatarReais(faixaBaixa)} a ${formatarReais(vezes(valor, regua.p25))}).`;

  const natureza = naturezaDoObjeto(edital);
  const ressalva = natureza === 'indefinida' ? 'Se for obra/serviço de engenharia: ' : '';
  const texto14133 =
    `${ressalva}piso de inexequibilidade (estimativa): ${formatarReais(valor * PISO_14133)}, ` +
    `75% do estimado de ${estimado}. ${LEI_DO_PISO.lei_14133}.`;
  const texto13303 =
    `${ressalva}${LEI_DO_PISO.lei_13303}; referência máxima: 70% do estimado = ` +
    `${formatarReais(valor * TETO_13303)}.`;
  const textosPiso =
    natureza === 'comum'
      ? ['Fornecimento ou serviço comum: a lei não fixa piso percentual de inexequibilidade.']
      : regime === 'lei_14133'
        ? [texto14133]
        : regime === 'lei_13303'
          ? [texto13303]
          : ['Regime do órgão não identificado: valem as duas regras abaixo, conforme o órgão.', texto14133, texto13303];
  // O aviso só quando o piso é um número firme: 14.133 e objeto de engenharia (ou indefinido).
  const piso = natureza !== 'comum' && regime === 'lei_14133' ? valor * PISO_14133 : null;
  const aviso =
    piso === null || corte === null || faixaBaixa === null
      ? null
      : corte < piso
        ? 'Atenção: o corte provável fica abaixo do piso; proposta nesse valor exige demonstrar exequibilidade.'
        : faixaBaixa < piso
          ? 'Atenção: parte da faixa do corte fica abaixo do piso; proposta ali exige demonstrar exequibilidade.'
          : null;
  return (
    <VStack gap={1}>
      <Text type="body">{textoCorte}</Text>
      {textosPiso.map(t => (
        <Text key={t} type="body">
          {primeiraMaiuscula(t)}
        </Text>
      ))}
      {aviso !== null && (
        <Text type="body" weight="semibold">
          {aviso}
        </Text>
      )}
    </VStack>
  );
}

type Props = {
  carga: Carga<Precos | null>;
  onTentarDeNovo: () => void;
  edital: DadosEdital;
  /** A carga do histórico do órgão: regime e régua de desconto. */
  historico: Carga<Historico | null>;
};

/** Bloco "Preços de referência" do detalhe: corte e piso estimados e a tabela por serviço. */
export function PrecosReferencia({carga, onTentarDeNovo, edital, historico}: Props) {
  return (
    <VStack gap={2}>
      <VStack gap={0}>
        <Heading level={2}>Preços de referência</Heading>
        <Text type="supporting" color="secondary">
          Preço unitário por serviço, nas linhas de serviço deste edital
        </Text>
      </VStack>
      <Estimativas edital={edital} historico={historico} />
      {carga.estado === 'carregando' && <Carregando rotulo="Carregando preços" alturas={[80]} />}
      {carga.estado === 'erro' && (
        <ErroAoCarregar
          titulo="Não foi possível carregar os preços"
          onTentarDeNovo={onTentarDeNovo}
        />
      )}
      {carga.estado === 'pronto' &&
        (carga.dados === null ? SEM_PRECOS : <Lista precos={carga.dados} />)}
    </VStack>
  );
}
