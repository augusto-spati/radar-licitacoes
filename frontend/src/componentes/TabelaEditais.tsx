import * as stylex from '@stylexjs/stylex';
import {Download} from 'lucide-react';
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {Link} from '@astryxdesign/core/Link';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {proportional, Table, type TableColumn, useTableSortable} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {spacingVars} from '@astryxdesign/core/theme/tokens.stylex';
import {baixarCsv, numeroCsv, paraCsv, textoCsv} from '../dados/csv';
import {
  diasAteEncerrar,
  formatarDataHora,
  formatarPrazo,
  instante,
  LIDO_PELA_IA,
  localidadeDoEdital,
  NOMES_FONTE,
  ROTULOS_TRIAGEM,
  rotuloAderencia,
  valorDoEdital,
} from '../dados/formatos';
import type {EditalResumo, Triagem} from '../dados/tipos';
import type {UsoTriagem} from '../dados/useTriagem';
import {SeloAConferir, SeloAderencia} from './CartaoEdital';
import {SeloFonte} from './SeloFonte';

/** Uma linha da tabela: o edital, a posição na ordem do servidor e a triagem atual. */
type Linha = {
  id: string;
  prioridade: number;
  edital: EditalResumo;
  triagem: Triagem | null;
};

type Chave = 'prioridade' | 'prazo' | 'orgao' | 'fonte' | 'modalidade' | 'valor' | 'veredito' | 'triagem';
type Ordem = Array<{sortKey: string; direction: 'ascending' | 'descending'}>;

/** A ordenação escolhida no cabeçalho, como fica na URL (`?ordenar=valor&sentido=desc`). */
export type Ordenacao = {coluna: string; sentido: 'asc' | 'desc'} | null;

// Alvo de toque de 44 px, como na triagem: --spacing-11 (2,75rem) sobre o lg de 36 px.
const estilos = stylex.create({alvo: {minHeight: spacingVars['--spacing-11']}});

const ORDEM_VEREDITO = {apto: 0, verificar: 1, inapto: 2} as const;
const ORDEM_TRIAGEM = {participar: 0, avaliando: 1, nao_vamos: 2} as const;

// Valor de ordenação de cada coluna; nulo vai sempre para o fim, nos dois sentidos.
const VALORES: Record<Chave, (l: Linha) => number | string | null> = {
  prioridade: l => l.prioridade,
  prazo: l =>
    l.edital.data_encerramento_proposta === null
      ? null
      : instante(l.edital.data_encerramento_proposta),
  orgao: l => l.edital.orgao_nome,
  fonte: l => NOMES_FONTE[l.edital.fonte],
  modalidade: l => l.edital.modalidade_nome,
  valor: l => (l.edital.valor_estimado === null ? null : Number(l.edital.valor_estimado)),
  veredito: l => (l.edital.veredito === null ? 3 : ORDEM_VEREDITO[l.edital.veredito]),
  triagem: l => (l.triagem === null ? 3 : ORDEM_TRIAGEM[l.triagem.estado]),
};

const ehChave = (k: string): k is Chave => Object.hasOwn(VALORES, k);

function ordenar(linhas: Linha[], ordem: Ordem): Linha[] {
  const [criterio] = ordem;
  if (criterio === undefined || !ehChave(criterio.sortKey)) return linhas;
  const valor = VALORES[criterio.sortKey];
  const sinal = criterio.direction === 'ascending' ? 1 : -1;
  return [...linhas].sort((a, b) => {
    const [x, y] = [valor(a), valor(b)];
    if (x === null || y === null) return x === y ? a.prioridade - b.prioridade : x === null ? 1 : -1;
    const comparado =
      typeof x === 'string' && typeof y === 'string'
        ? x.localeCompare(y, 'pt-BR')
        : Number(x) - Number(y);
    return comparado === 0 ? a.prioridade - b.prioridade : sinal * comparado;
  });
}

/** Da URL para o plugin; coluna desconhecida vira "sem ordenação" (a prioridade). */
const paraOrdem = (o: Ordenacao): Ordem =>
  o === null || !ehChave(o.coluna)
    ? []
    : [{sortKey: o.coluna, direction: o.sentido === 'asc' ? 'ascending' : 'descending'}];

const paraOrdenacao = ([criterio]: Ordem): Ordenacao =>
  criterio === undefined
    ? null
    : {coluna: criterio.sortKey, sentido: criterio.direction === 'ascending' ? 'asc' : 'desc'};

const rotuloTriagem = (t: Triagem | null) => (t === null ? 'sem triagem' : ROTULOS_TRIAGEM[t.estado]);

const CABECALHO_CSV = [
  'Prioridade',
  'Encerramento',
  'Dias restantes',
  'Órgão',
  'Município/UF',
  'Origem do município',
  'Objeto',
  'Fonte',
  'Modalidade',
  'Valor estimado (R$)',
  'Origem do valor',
  'Aderência',
  'Triagem',
  'Id',
];

function linhaCsv({prioridade, edital: e, triagem}: Linha, agora: Date, comAderencia: boolean) {
  const prazo = e.data_encerramento_proposta;
  const origemValor =
    e.valor_estimado === null
      ? e.orcamento_sigiloso
        ? 'sigiloso'
        : ''
      : e.valor_do_edital
        ? LIDO_PELA_IA
        : 'fonte';
  const origemMunicipio = e.municipio === null ? '' : e.municipio_do_edital ? LIDO_PELA_IA : 'fonte';
  const textos = [
    e.orgao_nome,
    localidadeDoEdital(e),
    origemMunicipio,
    e.objeto,
    NOMES_FONTE[e.fonte],
    e.modalidade_nome,
  ].map(textoCsv);
  return [
    String(prioridade),
    prazo === null ? (e.prazo_a_confirmar ? 'a confirmar' : '') : formatarDataHora(prazo),
    prazo === null ? '' : String(diasAteEncerrar(prazo, agora)),
    ...textos,
    numeroCsv(e.valor_estimado),
    origemValor,
    comAderencia ? textoCsv(rotuloAderencia(e.veredito, e.motivo_verificar)) : '',
    rotuloTriagem(triagem),
    textoCsv(e.id_publico),
  ];
}

type Props = {
  /** Na ordem do servidor (a prioridade), já sem os descartados quando for o caso. */
  editais: EditalResumo[];
  agora: Date;
  hrefDe: (e: EditalResumo) => string;
  comAderencia: boolean;
  triagem: UsoTriagem;
  /** Vem da URL e volta para ela: sobrevive ao "Voltar" do detalhe e pode ser compartilhada. */
  ordenacao: Ordenacao;
  aoOrdenar: (o: Ordenacao) => void;
  /** Recarregando com a tabela na tela (troca de prioridade). */
  atualizando?: boolean;
};

/**
 * A lista em tabela compacta. A ordem do servidor (prioridade) vem antes do limite da API;
 * clicar num cabeçalho reordena só os editais já carregados, aqui no navegador.
 */
export function TabelaEditais({
  editais,
  agora,
  hrefDe,
  comAderencia,
  triagem,
  ordenacao: escolhida,
  aoOrdenar,
  atualizando = false,
}: Props) {
  const ordem = paraOrdem(escolhida);
  const ordenacao = useTableSortable<Linha>({
    sort: ordem,
    onSortChange: nova => aoOrdenar(paraOrdenacao(nova)),
  });
  const linhas = ordenar(
    editais.map((e, i) => ({id: e.id_publico, prioridade: i + 1, edital: e, triagem: triagem.de(e)})),
    ordem,
  );

  const colunas: TableColumn<Linha>[] = [
    // Pesos iguais aos pisos (em décimos), com sobra para órgão e objeto.
    {
      key: 'prioridade',
      header: 'Prior.',
      sortable: true,
      align: 'end',
      width: proportional(7, {minWidth: 70}),
      renderCell: l => l.prioridade,
    },
    {
      key: 'prazo',
      header: 'Prazo',
      width: proportional(13, {minWidth: 130}),
      sortable: true,
      renderCell: ({edital: e}) =>
        formatarPrazo(e.data_encerramento_proposta, agora, e.prazo_a_confirmar),
    },
    {
      key: 'orgao',
      header: 'Órgão/UF',
      width: proportional(18, {minWidth: 160}),
      sortable: true,
      renderCell: ({edital: e}) => (
        <VStack gap={0}>
          <Text type="supporting" maxLines={2}>
            {e.orgao_nome}
          </Text>
          <HStack gap={1} vAlign="center" wrap="wrap">
            <Text type="supporting" color="secondary">
              {localidadeDoEdital(e)}
            </Text>
            {e.municipio_do_edital && <SeloAConferir dado="local" />}
          </HStack>
        </VStack>
      ),
    },
    {
      key: 'objeto',
      header: 'Objeto',
      width: proportional(24, {minWidth: 200}),
      renderCell: ({edital: e}) => (
        <Link href={hrefDe(e)} type="supporting" maxLines={2} tooltip={e.objeto}>
          {e.objeto}
        </Link>
      ),
    },
    {
      key: 'fonte',
      header: 'Fonte',
      sortable: true,
      width: proportional(9, {minWidth: 90}),
      renderCell: ({edital: e}) => <SeloFonte fonte={e.fonte} />,
    },
    {
      key: 'modalidade',
      header: 'Modalidade',
      sortable: true,
      width: proportional(13, {minWidth: 130}),
      renderCell: l => l.edital.modalidade_nome,
    },
    {
      key: 'valor',
      header: 'Valor estimado',
      sortable: true,
      align: 'end',
      width: proportional(12, {minWidth: 120}),
      renderCell: l => (
        <VStack gap={0} hAlign="end">
          <Text type="inherit" textWrap="nowrap" hasTabularNumbers>
            {valorDoEdital(l.edital)}
          </Text>
          {l.edital.valor_do_edital && <SeloAConferir dado="valor" />}
        </VStack>
      ),
    },
    {
      key: 'veredito',
      header: 'Aderência',
      sortable: true,
      width: proportional(10, {minWidth: 100}),
      renderCell: ({edital: e}) =>
        comAderencia ? <SeloAderencia veredito={e.veredito} motivo={e.motivo_verificar} /> : '—',
    },
    {
      key: 'triagem',
      header: 'Triagem',
      sortable: true,
      width: proportional(11, {minWidth: 110}),
      renderCell: l => rotuloTriagem(l.triagem),
    },
  ];

  const exportar = () =>
    baixarCsv(
      'editais.csv',
      paraCsv(
        CABECALHO_CSV,
        linhas.map(l => linhaCsv(l, agora, comAderencia)),
      ),
    );

  return (
    <VStack gap={3}>
      <HStack gap={3} vAlign="center" wrap="wrap">
        <Button
          label="Exportar CSV"
          variant="secondary"
          size="lg"
          onClick={exportar}
          xstyle={estilos.alvo}
          icon={<Icon icon={Download} />}
        />
        <Text type="supporting" color="secondary">
          {`Prior. é a ordem do servidor. Ordenar pelo cabeçalho reordena só os ${linhas.length} editais carregados. O CSV sai como está na tela.`}
        </Text>
      </HStack>
      <Table<Linha>
        data={linhas}
        columns={colunas}
        idKey="id"
        aria-label="Editais abertos"
        aria-busy={atualizando}
        density="compact"
        verticalAlign="top"
        hasHover
        plugins={{ordenacao}}
      />
    </VStack>
  );
}
