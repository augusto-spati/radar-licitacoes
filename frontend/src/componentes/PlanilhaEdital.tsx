import {useState} from 'react';
import {Download} from 'lucide-react';
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Table, proportional} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {ToggleButton, ToggleButtonGroup} from '@astryxdesign/core/ToggleButton';
import {useFonte} from '../dados/FonteContext';
import {formatarPercentual, formatarValor, nomeUnidade} from '../dados/formatos';
import type {LinhaPlanilha, Planilha} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';
import {Carregando, ErroAoCarregar} from './EstadoCarga';

type Classe = NonNullable<LinhaPlanilha['classe']>;
const CLASSES: Classe[] = ['A', 'B', 'C'];
const TODAS = 'todas';
// Linhas fora das somas (src/radar/precos/modelos.py, `TipoLinha`).
const TIPOS: Record<LinhaPlanilha['tipo'], string> = {
  item: 'item',
  agrupadora: 'etapa',
  bdi: 'BDI',
  total: 'total',
};
// Razão total ÷ estimado fora disso não confere (a mesma folga de ±2% do back).
const FOLGA = 0.02;

/** Número em pt-BR com até `casas` decimais e pelo menos `minimo` ("0,125", "1.234,50"). */
function numeroBR(v: string | null, casas: number, minimo = 0): string {
  const n = v === null || v.trim() === '' ? NaN : Number(v);
  return Number.isFinite(n)
    ? n.toLocaleString('pt-BR', {minimumFractionDigits: minimo, maximumFractionDigits: casas})
    : '—';
}

/** Percentual com uma casa ("24,8%"), para o acumulado da curva e o BDI. */
const percentual1 = (fracao: string | null): string =>
  fracao === null ? '—' : `${numeroBR(String(Number(fracao) * 100), 1, 1)}%`;

/** Número numa linha só, com algarismos de largura igual (as colunas alinham). */
const numero = (texto: string) => (
  <Text type="inherit" textWrap="nowrap" hasTabularNumbers>
    {texto}
  </Text>
);

// Pesos iguais aos pisos (em décimos), para a tabela só rolar abaixo da soma deles (~950); a
// Descrição leva a sobra e os números não quebram.
const COLUNAS = [
  {
    key: 'item',
    header: 'Item',
    // A primeira e a última coluna levam o recuo da margem da página (24 px) no lugar dos 8 px.
    width: proportional(7.2, {minWidth: 72}),
    renderCell: (l: LinhaPlanilha) => numero(l.item ?? '—'),
  },
  {key: 'descricao', header: 'Descrição', width: proportional(44, {minWidth: 180})},
  {
    key: 'unidade',
    header: 'Un',
    width: proportional(4.4, {minWidth: 44}),
    renderCell: (l: LinhaPlanilha) => nomeUnidade(l.unidade),
  },
  {
    key: 'quantidade',
    header: 'Qtd',
    align: 'end' as const,
    width: proportional(8, {minWidth: 80}),
    renderCell: (l: LinhaPlanilha) => numero(numeroBR(l.quantidade, 4)),
  },
  {
    key: 'preco_unitario',
    header: 'PU (R$)',
    align: 'end' as const,
    width: proportional(9, {minWidth: 90}),
    renderCell: (l: LinhaPlanilha) => numero(numeroBR(l.preco_unitario, 4, 2)),
  },
  {
    key: 'preco_total',
    header: 'Total (R$)',
    align: 'end' as const,
    width: proportional(11, {minWidth: 110}),
    renderCell: (l: LinhaPlanilha) => numero(numeroBR(l.preco_total, 2, 2)),
  },
  {
    key: 'percentual_acumulado',
    header: '% acum.',
    align: 'end' as const,
    width: proportional(7, {minWidth: 70}),
    renderCell: (l: LinhaPlanilha) => numero(percentual1(l.percentual_acumulado)),
  },
  {
    key: 'classe',
    header: 'ABC',
    width: proportional(7.2, {minWidth: 72}),
    renderCell: (l: LinhaPlanilha) => l.classe ?? TIPOS[l.tipo],
  },
];

// Texto que começa assim vira fórmula no Excel e no LibreOffice (injeção de CSV): a planilha
// vem do PDF do órgão, então todo texto leva um apóstrofo na frente.
const FORMULA = /^[=+\-@\t\r]/;

/** Campo de texto do CSV: sem fórmula, e entre aspas quando tem separador, aspas ou quebra. */
function campo(v: string): string {
  const seguro = FORMULA.test(v) ? `'${v}` : v;
  return /[;"\r\n]/.test(seguro) ? `"${seguro.replace(/"/g, '""')}"` : seguro;
}

/** Número da API ("1234.5") com vírgula decimal; vazio quando não há. */
const decimal = (v: string | null): string => (v === null ? '' : v.replace(/\./g, ','));
/** Fração da API ("0.8500") como percentual com vírgula ("85,00"). */
const comoPercentual = (v: string | null): string =>
  v === null ? '' : decimal((Number(v) * 100).toFixed(2));

// Marca de ordem de bytes: o Excel só lê o UTF-8 (acentos) com ela.
const BOM = String.fromCharCode(0xfeff);

/** CSV para o Excel em pt-BR: `;`, vírgula decimal e BOM (acentos certos ao abrir). */
export function csvDaPlanilha(linhas: LinhaPlanilha[]): string {
  const cabecalho = [
    'Item',
    'Código',
    'Fonte',
    'Data-base',
    'Seção',
    'Descrição',
    'Unidade',
    'Quantidade',
    'Preço unitário sem BDI',
    'BDI (%)',
    'Preço unitário',
    'Total',
    '% acumulado',
    'Classe ABC',
    'Tipo',
  ];
  const corpo = linhas.map(l =>
    [
      campo(l.item ?? ''),
      campo(l.codigo_referencia ?? ''),
      campo(l.fonte_referencia ?? ''),
      l.data_base ?? '',
      campo(l.secao ?? ''),
      campo(l.descricao),
      campo(l.unidade),
      decimal(l.quantidade),
      decimal(l.preco_sem_bdi),
      comoPercentual(l.bdi),
      decimal(l.preco_unitario),
      decimal(l.preco_total),
      comoPercentual(l.percentual_acumulado),
      l.classe ?? '',
      TIPOS[l.tipo],
    ].join(';'),
  );
  return `${BOM}${[cabecalho.join(';'), ...corpo].join('\r\n')}\r\n`;
}

function baixarCsv(nome: string, conteudo: string) {
  const url = URL.createObjectURL(new Blob([conteudo], {type: 'text/csv;charset=utf-8'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = nome;
  link.click();
  URL.revokeObjectURL(url);
}

const nomeDoArquivo = (id: string) => `planilha-${id.replace(/[^\w-]+/g, '_')}.csv`;

/** Total contra o estimado; fora de ±2%, o que provavelmente explica a diferença. */
export function frenteAoEstimado(p: Planilha): string {
  if (p.razao_estimado === null) return 'sem valor estimado para comparar';
  const base = `${formatarPercentual(p.razao_estimado)} do estimado de ${formatarValor(p.valor_estimado)}`;
  const razao = Number(p.razao_estimado);
  if (Math.abs(razao - 1) <= FOLGA) return `${base} (confere)`;
  if (razao > 1) {
    return `${base}: acima do estimado, conferir linhas de subtotal, etapa ou BDI contadas em dobro`;
  }
  return p.bdi_nos_precos === 'desconhecido'
    ? `${base}: abaixo do estimado, pode ser só um lote ou parte, ou BDI fora das linhas`
    : `${base}: abaixo do estimado, pode ser só um lote ou parte da obra`;
}

/** O que se sabe do BDI: nas linhas, fora delas (rodapé) ou nada. */
export function textoBdi(p: Planilha): string {
  const bdi = p.bdis[0];
  if (p.bdi_nos_precos === 'nao' && p.bdi_fora_das_linhas !== null) {
    return (
      `BDI aplicado fora das linhas (${percentual1(p.bdi_fora_das_linhas)}): ` +
      `soma dos itens ${formatarValor(p.total_planilha)}, com BDI ${formatarValor(p.total_com_bdi)}`
    );
  }
  if (bdi !== undefined) {
    const itens = p.total_linhas - p.linhas_fora_das_somas;
    return `BDI declarado ${percentual1(bdi.bdi)} em ${bdi.linhas} de ${itens} itens`;
  }
  if (p.bdi_nos_precos === 'sim') return 'Preços com e sem BDI nas linhas';
  // O BDI citado no documento só vira "fora das linhas" quando o total declarado confirma;
  // sem isso é só dica (pode ser o BDI já embutido nos preços, ou uma cláusula do edital).
  return p.bdi_citado === null
    ? 'BDI não identificado nas linhas: os preços podem estar sem BDI'
    : `BDI não identificado nas linhas; o documento menciona BDI de ${percentual1(p.bdi_citado)}`;
}

function textoDeclarado(p: Planilha): string | null {
  if (p.total_declarado === null) return null;
  const declarado = formatarValor(p.total_declarado);
  return p.soma_confere
    ? `Soma dos itens confere com o total declarado na planilha (${declarado})`
    : `Soma dos itens não confere com o total declarado na planilha (${declarado}): ` +
        'pode faltar ou sobrar linha na leitura';
}

function Resumo({planilha: p}: {planilha: Planilha}) {
  const abc = p.abc
    .map(c => `${c.classe}: ${c.linhas} ${c.linhas === 1 ? 'item' : 'itens'} (${formatarPercentual(c.percentual)})`)
    .join(' · ');
  const declarado = textoDeclarado(p);
  const itens = p.total_linhas - p.linhas_fora_das_somas;
  return (
    <VStack gap={1}>
      <Text type="body">{`Total ${formatarValor(p.total_com_bdi)} · ${frenteAoEstimado(p)}`}</Text>
      {declarado !== null && <Text type="supporting">{declarado}</Text>}
      <Text type="supporting">{textoBdi(p)}</Text>
      <Text type="supporting">{`Curva ABC: ${abc}`}</Text>
      <Text type="supporting" color="secondary">
        {`${itens} itens (${p.linhas_conta_exata} com a conta exata ao centavo), ` +
          `${p.linhas_com_servico} em serviços-padrão` +
          (p.linhas_fora_das_somas > 0
            ? ` · ${p.linhas_fora_das_somas} linhas de etapa, BDI ou total fora das somas`
            : '') +
          (p.documento === null ? '' : ` · ${p.documento}`)}
      </Text>
    </VStack>
  );
}

const RODAPE: Record<Planilha['bdi_nos_precos'], string> = {
  sim: 'Preços como a planilha do órgão traz, com o BDI declarado nas linhas.',
  nao: 'Preços das linhas sem o BDI, que a planilha aplica no total.',
  desconhecido: 'Preços como a planilha do órgão traz; não dá para saber se incluem BDI.',
};

function Tabela({id, planilha}: {id: string; planilha: Planilha}) {
  const [classe, setClasse] = useState<Classe | null>(null);
  const linhas =
    classe === null ? planilha.linhas : planilha.linhas.filter(l => l.classe === classe);
  return (
    <VStack gap={3}>
      <Resumo planilha={planilha} />
      <HStack gap={2} vAlign="center" wrap="wrap">
        <ToggleButtonGroup
          label="Classe da curva ABC"
          value={classe ?? TODAS}
          onChange={v => setClasse(CLASSES.find(c => c === v) ?? null)}>
          <HStack gap={1}>
            <ToggleButton label="Todas" value={TODAS} />
            {CLASSES.map(c => (
              <ToggleButton key={c} label={c} value={c} />
            ))}
          </HStack>
        </ToggleButtonGroup>
        <Button
          label="Exportar CSV"
          variant="secondary"
          icon={<Icon icon={Download} size="sm" />}
          onClick={() => baixarCsv(nomeDoArquivo(id), csvDaPlanilha(linhas))}
        />
      </HStack>
      <Table data={linhas} columns={COLUNAS} idKey="ordem" density="compact" hasHover />
      <Text type="supporting" color="secondary">
        {`Itens do maior total para o menor; A soma 80% do valor, B até 95%, C o resto. Etapas, ` +
          `BDI e totais lidos como linha vêm no fim, fora das somas. ${RODAPE[planilha.bdi_nos_precos]}`}
      </Text>
    </VStack>
  );
}

function Vazia({planilha}: {planilha: Planilha | null}) {
  // A 7b.2 já leu a planilha, mas a tabela completa ainda não foi gerada (`regravar`).
  const lida = planilha !== null && ['extraida', 'republicada'].includes(planilha.status ?? '');
  return (
    <Text type="body" color="secondary">
      {lida
        ? 'Planilha lida; a tabela completa deste edital ainda não foi gerada.'
        : 'Sem planilha orçamentária lida para este edital.'}
    </Text>
  );
}

/** Seção "Planilha do edital" do detalhe: a planilha orçamentária inteira, com curva ABC. */
export function PlanilhaEdital({id}: {id: string}) {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(() => fonte.planilha(id), id);
  return (
    <VStack gap={2}>
      <VStack gap={0}>
        <Heading level={2}>Planilha do edital</Heading>
        <Text type="supporting" color="secondary">
          Todas as linhas da planilha orçamentária, com a curva ABC
        </Text>
      </VStack>
      {carga.estado === 'carregando' && <Carregando rotulo="Carregando planilha" alturas={[120]} />}
      {carga.estado === 'erro' && (
        <ErroAoCarregar titulo="Não foi possível carregar a planilha" onTentarDeNovo={tentarDeNovo} />
      )}
      {carga.estado === 'pronto' &&
        (carga.dados === null || carga.dados.total_linhas === 0 ? (
          <Vazia planilha={carga.dados} />
        ) : (
          <Tabela id={id} planilha={carga.dados} />
        ))}
    </VStack>
  );
}
