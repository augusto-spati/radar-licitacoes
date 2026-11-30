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

type Classe = LinhaPlanilha['classe'];
const CLASSES: Classe[] = ['A', 'B', 'C'];
const TODAS = 'todas';

/** Número em pt-BR com `casas` decimais ("1.234,50"); inválido vira travessão. */
function numeroBR(v: string | null, casas: number): string {
  const n = v === null || v.trim() === '' ? NaN : Number(v);
  return Number.isFinite(n)
    ? n.toLocaleString('pt-BR', {minimumFractionDigits: casas, maximumFractionDigits: casas})
    : '—';
}

/** Percentual com uma casa ("24,8%"), para o acumulado da curva e o BDI. */
const percentual1 = (fracao: string | null): string =>
  fracao === null ? '—' : `${numeroBR(String(Number(fracao) * 100), 1)}%`;

const COLUNAS = [
  {key: 'item', header: 'Item', width: proportional(1), renderCell: (l: LinhaPlanilha) => l.item ?? '—'},
  {key: 'descricao', header: 'Descrição', width: proportional(5, {minWidth: 160})},
  {
    key: 'unidade',
    header: 'Un',
    width: proportional(1),
    renderCell: (l: LinhaPlanilha) => nomeUnidade(l.unidade),
  },
  {
    key: 'quantidade',
    header: 'Qtd',
    align: 'end' as const,
    width: proportional(1.5),
    renderCell: (l: LinhaPlanilha) => numeroBR(l.quantidade, 2),
  },
  {
    key: 'preco_unitario',
    header: 'PU (R$)',
    align: 'end' as const,
    width: proportional(1.5),
    renderCell: (l: LinhaPlanilha) => numeroBR(l.preco_unitario, 2),
  },
  {
    key: 'preco_total',
    header: 'Total (R$)',
    align: 'end' as const,
    width: proportional(2),
    renderCell: (l: LinhaPlanilha) => numeroBR(l.preco_total, 2),
  },
  {
    key: 'percentual_acumulado',
    header: '% acum.',
    align: 'end' as const,
    width: proportional(1.2),
    renderCell: (l: LinhaPlanilha) => percentual1(l.percentual_acumulado),
  },
  {key: 'classe', header: 'ABC', width: proportional(0.8)},
];

/** Campo do CSV: entre aspas quando tem separador, aspas ou quebra de linha. */
const campo = (v: string): string => (/[;"\r\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);

// Marca de ordem de bytes: o Excel só lê o UTF-8 (acentos) com ela.
const BOM = String.fromCharCode(0xfeff);

/** CSV para o Excel em pt-BR: `;`, vírgula decimal e BOM (acentos certos ao abrir). */
export function csvDaPlanilha(linhas: LinhaPlanilha[]): string {
  const cabecalho = [
    'Item',
    'Código',
    'Fonte',
    'Descrição',
    'Unidade',
    'Quantidade',
    'Preço unitário',
    'Total',
    '% acumulado',
    'Classe ABC',
  ];
  const decimal = (v: string) => v.replace('.', ',');
  const corpo = linhas.map(l =>
    [
      l.item ?? '',
      l.codigo_referencia ?? '',
      l.fonte_referencia ?? '',
      l.descricao,
      l.unidade,
      decimal(l.quantidade),
      decimal(l.preco_unitario),
      decimal(l.preco_total),
      decimal(l.percentual_acumulado),
      l.classe,
    ]
      .map(campo)
      .join(';'),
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

/** "Total R$ 8,42 mi · 97% do estimado (confere)" e o BDI declarado, quando há. */
function Resumo({planilha: p}: {planilha: Planilha}) {
  const estimado =
    p.razao_estimado === null
      ? 'sem valor estimado para comparar'
      : `${formatarPercentual(p.razao_estimado)} do estimado de ${formatarValor(p.valor_estimado)}` +
        (p.confere_estimado ? ' (confere)' : ' (não confere: pode ser só um lote ou parte)');
  const abc = p.abc
    .map(c => `${c.classe}: ${c.linhas} ${c.linhas === 1 ? 'linha' : 'linhas'} (${formatarPercentual(c.percentual)})`)
    .join(' · ');
  const bdi = p.bdis[0];
  return (
    <VStack gap={1}>
      <Text type="body">{`Total ${formatarValor(p.total_planilha)} · ${estimado}`}</Text>
      <Text type="supporting">{`Curva ABC: ${abc}`}</Text>
      <Text type="supporting" color="secondary">
        {`${p.total_linhas} linhas, ${p.linhas_conferidas} conferidas pela conta ` +
          `(qtd × PU = total), ${p.linhas_com_servico} em serviços-padrão · ` +
          (bdi === undefined
            ? 'BDI não declarado nas linhas'
            : `BDI declarado ${percentual1(bdi.bdi)} em ${bdi.linhas} de ${p.total_linhas} linhas`) +
          (p.documento === null ? '' : ` · ${p.documento}`)}
      </Text>
    </VStack>
  );
}

function Tabela({id, planilha}: {id: string; planilha: Planilha}) {
  const [classe, setClasse] = useState<Classe | null>(null);
  const linhas = classe === null ? planilha.linhas : planilha.linhas.filter(l => l.classe === classe);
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
        Linhas do maior total para o menor. Preços com BDI, como a planilha do órgão traz; A soma
        80% do valor, B até 95%, C o resto.
      </Text>
    </VStack>
  );
}

const SEM_PLANILHA = (
  <Text type="body" color="secondary">
    Sem planilha orçamentária lida para este edital.
  </Text>
);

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
          SEM_PLANILHA
        ) : (
          <Tabela id={id} planilha={carga.dados} />
        ))}
    </VStack>
  );
}
