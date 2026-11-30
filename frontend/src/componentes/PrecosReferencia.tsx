import {VStack} from '@astryxdesign/core/Stack';
import {proportional, Table, type TableColumn} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {formatarMesAno, formatarPercentual, formatarReais, nomeUnidade} from '../dados/formatos';
import type {Historico, Precos, ReferenciaPreco, Regua} from '../dados/tipos';
import type {Carga} from '../dados/useCarga';
import {Carregando, ErroAoCarregar} from './EstadoCarga';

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
    header: 'Desconto mediano',
    align: 'end',
    renderCell: ({r}) =>
      r.processos_contratado === 0 ? (
        '—'
      ) : (
        <VStack gap={0} hAlign="end">
          <Text type="supporting">{formatarPercentual(r.desconto_mediano)}</Text>
          <Text type="supporting" color="secondary">
            {`contratado ${formatarReais(r.mediana_contratado)}, ${casos(r.processos_contratado, r.itens_contratado)}, PE`}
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
        density="compact"
        verticalAlign="top"
      />
      <Text type="supporting" color="secondary">
        Estimado é o preço do órgão, com BDI, por unidade: TCE-PE e planilhas de editais do PNCP.
        Mín., P25, mediana, P75 e máx. são das medianas de cada processo (amostra = processo).
        Desconto mediano: 1 − contratado ÷ estimado dos mesmos itens, só Pernambuco (TCE-PE).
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

// Lei 14.133, art. 59, § 4º: em obras e serviços de engenharia, proposta abaixo de 75% do
// estimado é presumida inexequível. Estatal da Lei 13.303 usa 70% (vem do histórico).
const PISO_14133 = '0.75';

/** A régua com mediana e mais casos: é dela que sai o corte provável. */
function reguaDoCorte(historico: Historico | null): Regua | null {
  const com = (historico?.reguas ?? []).filter(r => r.mediana !== null);
  return com.reduce<Regua | null>((melhor, r) => (melhor === null || r.casos > melhor.casos ? r : melhor), null);
}

const vezes = (valor: number, fracao: string | null) =>
  fracao === null ? null : formatarReais(valor * (1 - Number(fracao)));

type PropsEstimativas = {valorEstimado: string | null; historico: Historico | null};

/**
 * Topo da tabela: corte provável (estimado × (1 − desconto mediano dos vencedores)) e o piso
 * de inexequibilidade. São estimativas, não o preço que ganha.
 */
function Estimativas({valorEstimado, historico}: PropsEstimativas) {
  const valor = valorEstimado === null ? NaN : Number(valorEstimado);
  if (!Number.isFinite(valor) || valor <= 0) {
    return (
      <Text type="supporting" color="secondary">
        Sem valor estimado no edital: não dá para estimar o corte nem o piso.
      </Text>
    );
  }
  const limite = historico?.limite_inexequivel ?? PISO_14133;
  const lei =
    Number(limite) === Number(PISO_14133)
      ? 'Lei 14.133, art. 59, § 4º, obras e serviços de engenharia'
      : 'Lei 13.303, estatais';
  const regua = reguaDoCorte(historico);
  const corte =
    regua === null
      ? 'Corte provável (estimativa): sem desconto histórico para calcular.'
      : `Corte provável (estimativa): ${vezes(valor, regua.mediana)}, com o desconto mediano de ` +
        `${formatarPercentual(regua.mediana)} dos vencedores (${regua.casos} ${regua.casos === 1 ? 'caso' : 'casos'}; ` +
        `faixa ${vezes(valor, regua.p75)} a ${vezes(valor, regua.p25)}).`;
  return (
    <VStack gap={1}>
      <Text type="body">{corte}</Text>
      <Text type="body">
        {`Piso de inexequibilidade (estimativa): ${formatarReais(valor * Number(limite))}, ` +
          `${formatarPercentual(limite)} do estimado de ${formatarReais(valor)} (${lei}).`}
      </Text>
    </VStack>
  );
}

type Props = {
  carga: Carga<Precos | null>;
  onTentarDeNovo: () => void;
  valorEstimado: string | null;
  /** O histórico do órgão já carregado (régua e limite), ou nulo enquanto não há. */
  historico: Historico | null;
};

/** Bloco "Preços de referência" do detalhe: corte e piso estimados e a tabela por serviço. */
export function PrecosReferencia({carga, onTentarDeNovo, valorEstimado, historico}: Props) {
  return (
    <VStack gap={2}>
      <VStack gap={0}>
        <Heading level={2}>Preços de referência</Heading>
        <Text type="supporting" color="secondary">
          Preço unitário por serviço, nas linhas de serviço deste edital
        </Text>
      </VStack>
      <Estimativas valorEstimado={valorEstimado} historico={historico} />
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
