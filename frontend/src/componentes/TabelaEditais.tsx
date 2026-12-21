import {useState} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Link} from '@astryxdesign/core/Link';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {
  proportional,
  Table,
  type TableColumn,
  TableSelectionToolbar,
  useTablePagination,
  useTableRowStatus,
  useTableSelection,
  useTableSelectionState,
  useTableSortable,
} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {useToast} from '@astryxdesign/core/Toast';
import {baixarCsv, numeroCsv, paraCsv, textoCsv} from '../dados/csv';
import {
  DIAS_RETA_FINAL,
  diasAteEncerrar,
  ehNovo,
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
import type {EditalResumo, EstadoTriagem, Triagem} from '../dados/tipos';
import {ehFalhaDeTriagem, TRIAGEM_COM_ETAPA, type UsoTriagem} from '../dados/useTriagem';
import {SeloAConferir, SeloAderencia} from './SeloAderencia';
import {SeloAlterado} from './SeloAlterado';
import {TokensLinhas} from './TokensLinhas';
import {SeloAdiado} from './VerDepois';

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

/** Editais por página da tabela (a paginação é no navegador, sobre o que a API mandou). */
export const POR_PAGINA = 25;
// Até 3 dias a linha é marcada em vermelho; até o fim da reta final (7 dias), em amarelo.
const DIAS_URGENTE = 3;
// As ações do lote: os três estados e, por último, voltar a "sem triagem".
const EM_LOTE: (EstadoTriagem | null)[] = ['avaliando', 'participar', 'nao_vamos', null];
const SEM_TRIAGEM = 'Sem triagem';
const rotuloDoLote = (estado: EstadoTriagem | null) =>
  estado === null ? SEM_TRIAGEM : ROTULOS_TRIAGEM[estado];
// A API aceita rajadas de 10 e 5 pedidos por segundo: lote maior que a rajada vai no ritmo.
const RAJADA = 10;
const PAUSA_MS = 220;
const pausa = () => new Promise(resolve => setTimeout(resolve, PAUSA_MS));
const DESFAZER_LOTE_MS = 10_000;

/** O que não foi gravado num lote: os editais e, deles, quantos a etapa registrada travou. */
type Falhas = {ids: Set<string>; comEtapa: number};

/**
 * O aviso do lote que falhou. Edital com etapa registrada não adianta tentar de novo: a frase
 * diz o que fazer (sozinho, a mesma do aviso da triagem de um edital só).
 */
function textoDasFalhas({ids, comEtapa}: Falhas): string {
  const total = ids.size;
  if (comEtapa === total && total === 1) return TRIAGEM_COM_ETAPA;
  const gravados = `${total} ${total === 1 ? 'não foi gravado' : 'não foram gravados'}`;
  if (comEtapa === 0) return `${gravados}. Tente de novo.`;
  const travados =
    comEtapa === total
      ? 'todos têm etapa registrada'
      : `${comEtapa} ${comEtapa === 1 ? 'tem' : 'têm'} etapa registrada`;
  return `${gravados}: ${travados}. Desfaça a etapa no edital antes de mudar a triagem.`;
}

/** Os que o lote pulou por terem etapa registrada (a API recusaria com 409). */
const textoDosPulados = (pulados: number): string =>
  `${pulados} ${pulados === 1 ? 'pulado: tem' : 'pulados: têm'} etapa registrada.`;

function statusDoPrazo({edital: e}: Linha, agora: Date) {
  if (e.data_encerramento_proposta === null) return null;
  const dias = diasAteEncerrar(e.data_encerramento_proposta, agora);
  if (dias < 0 || dias > DIAS_RETA_FINAL) return null;
  return dias <= DIAS_URGENTE
    ? ({status: 'error', label: `Encerra em até ${DIAS_URGENTE} dias`} as const)
    : ({status: 'warning', label: `Encerra em até ${DIAS_RETA_FINAL} dias`} as const);
}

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

/** As linhas na ordem em que a tabela as mostra: a do servidor ou a do cabeçalho escolhido. */
function linhasEmOrdem(editais: EditalResumo[], triagem: UsoTriagem, escolhida: Ordenacao): Linha[] {
  return ordenar(
    editais.map((e, i) => ({id: e.id_publico, prioridade: i + 1, edital: e, triagem: triagem.de(e)})),
    paraOrdem(escolhida),
  );
}

type Exportacao = {
  editais: EditalResumo[];
  triagem: UsoTriagem;
  ordenacao: Ordenacao;
  agora: Date;
  comAderencia: boolean;
};

/** Baixa o CSV dos editais como estão na tela: os mesmos, na mesma ordem (todas as páginas). */
export function exportarEditais({editais, triagem, ordenacao, agora, comAderencia}: Exportacao) {
  baixarCsv(
    'editais.csv',
    paraCsv(
      CABECALHO_CSV,
      linhasEmOrdem(editais, triagem, ordenacao).map(l => linhaCsv(l, agora, comAderencia)),
    ),
  );
}

type Props = {
  /** Na ordem do servidor (a prioridade), já sem os descartados quando for o caso. */
  editais: EditalResumo[];
  agora: Date;
  hrefDe: (e: EditalResumo) => string;
  comAderencia: boolean;
  triagem: UsoTriagem;
  /** O "ver depois" a mostrar no selo (o da tela, que a triagem gravada apaga). */
  adiadoAte: (e: EditalResumo) => string | null;
  /** Vem da URL e volta para ela: sobrevive ao "Voltar" do detalhe e pode ser compartilhada. */
  ordenacao: Ordenacao;
  aoOrdenar: (o: Ordenacao) => void;
  /** Recarregando com a tabela na tela (troca de prioridade). */
  atualizando?: boolean;
  /** Página da tabela, a partir de 1. Vem da URL, como a ordenação, e volta para ela. */
  pagina: number;
  aoPaginar: (pagina: number) => void;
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
  adiadoAte,
  ordenacao: escolhida,
  aoOrdenar,
  atualizando = false,
  pagina: paginaPedida,
  aoPaginar,
}: Props) {
  const ordem = paraOrdem(escolhida);
  const ordenacao = useTableSortable<Linha>({
    sort: ordem,
    onSortChange: nova => aoOrdenar(paraOrdenacao(nova)),
  });
  const linhas = linhasEmOrdem(editais, triagem, escolhida);

  const colunas: TableColumn<Linha>[] = [
    {
      key: 'prazo',
      header: 'Prazo',
      width: proportional(14, {minWidth: 118}),
      sortable: true,
      renderCell: ({edital: e}) =>
        formatarPrazo(e.data_encerramento_proposta, agora, e.prazo_a_confirmar),
    },
    {
      key: 'orgao',
      header: 'Objeto e órgão',
      width: proportional(40, {minWidth: 220}),
      sortable: true,
      renderCell: ({edital: e, triagem: t}) => (
        <VStack gap={0}>
          <Link href={hrefDe(e)} weight="semibold" maxLines={2}>
            {e.objeto}
          </Link>
          <HStack gap={1} vAlign="center" wrap="wrap">
            <Text type="supporting" color="secondary">
              {`${e.orgao_nome} · ${localidadeDoEdital(e)} · ${NOMES_FONTE[e.fonte]}`}
            </Text>
            {e.municipio_do_edital && <SeloAConferir dado="local" />}
            {t === null && ehNovo(e.primeiro_visto_em, agora) && (
              <Token label="novo" size="sm" color="blue" />
            )}
            <SeloAlterado mudouEm={e.mudou_em} agora={agora} />
            {t === null && <SeloAdiado ate={adiadoAte(e)} />}
          </HStack>
        </VStack>
      ),
    },
    {
      key: 'linha',
      header: 'Linha',
      width: proportional(11, {minWidth: 96}),
      renderCell: ({edital: e}) => (e.linhas.length > 0 ? <TokensLinhas linhas={e.linhas} /> : '—'),
    },
    {
      key: 'valor',
      header: 'Valor estimado',
      sortable: true,
      align: 'end',
      width: proportional(12, {minWidth: 100}),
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
      width: proportional(12, {minWidth: 96}),
      renderCell: ({edital: e}) =>
        comAderencia ? <SeloAderencia veredito={e.veredito} motivo={e.motivo_verificar} /> : '—',
    },
    {
      key: 'triagem',
      header: 'Triagem',
      sortable: true,
      // Última coluna: leva o recuo da margem da página (24 px), e "sem triagem" não quebra.
      width: proportional(13, {minWidth: 112}),
      renderCell: l => rotuloTriagem(l.triagem),
    },
  ];
  // Página atual da tabela; se os editais diminuem (triagem, filtro), volta para a última.
  const paginas = Math.max(1, Math.ceil(linhas.length / POR_PAGINA));
  const pagina = Math.min(paginaPedida, paginas);
  const daPagina = linhas.slice((pagina - 1) * POR_PAGINA, pagina * POR_PAGINA);
  const paginacao = useTablePagination<Linha>({
    page: pagina,
    onPageChange: aoPaginar,
    totalItems: linhas.length,
    pageSize: POR_PAGINA,
  });

  const [selecionados, setSelecionados] = useState<Set<string>>(new Set());
  const {selectionConfig, selectionState} = useTableSelectionState<Linha>({
    data: daPagina,
    idKey: 'id',
    selectedKeys: selecionados,
    setSelectedKeys: setSelecionados,
  });
  const selecao = useTableSelection<Linha>({
    ...selectionConfig,
    getRowLabel: l => l.edital.objeto,
  });
  const prazoDaLinha = useTableRowStatus<Linha>({getStatus: l => statusDoPrazo(l, agora)});

  // Tria os selecionados em sequência (em ritmo, quando passam da rajada da API) e avisa uma
  // vez só. Os que falharam continuam selecionados, para tentar de novo; o aviso de sucesso
  // traz "Desfazer", que devolve cada um ao estado em que estava.
  const mostrar = useToast();
  const aplicar = async (
    alvos: {edital: EditalResumo; estado: EstadoTriagem | null; motivo?: string | null}[],
  ) => {
    const falhas: Falhas = {ids: new Set(), comEtapa: 0};
    for (const [i, alvo] of alvos.entries()) {
      if (i > 0 && alvos.length > RAJADA) await pausa();
      const resultado = await triagem.mudar(alvo.edital, alvo.estado, alvo.motivo);
      if (ehFalhaDeTriagem(resultado)) falhas.ids.add(alvo.edital.id_publico);
      if (resultado === 'etapa') falhas.comEtapa += 1;
    }
    return falhas;
  };
  const avisarFalhas = (falhas: Falhas, complemento = '') =>
    mostrar({type: 'error', body: `${textoDasFalhas(falhas)}${complemento}`, uniqueID: 'lote'});
  const triarSelecionados = async (estado: EstadoTriagem | null) => {
    const marcados = linhas.filter(l => selectionState.selectedKeys.has(l.id));
    // Quem tem etapa registrada fica de fora: a triagem dele só muda depois de desfazer a etapa.
    const alvos = marcados.filter(l => (l.edital.etapa ?? null) === null);
    const pulados = marcados.length - alvos.length;
    const sobreOsPulados = pulados === 0 ? '' : ` ${textoDosPulados(pulados)}`;
    if (alvos.length === 0) {
      setSelecionados(new Set());
      mostrar({
        type: 'error',
        body: `${textoDosPulados(pulados)} Desfaça a etapa no edital antes de mudar a triagem.`,
        uniqueID: 'lote',
      });
      return;
    }
    const anteriores = alvos.map(l => ({
      edital: l.edital,
      estado: l.triagem?.estado ?? null,
      motivo: l.triagem?.motivo ?? null,
    }));
    const falhas = await aplicar(alvos.map(l => ({edital: l.edital, estado})));
    setSelecionados(falhas.ids);
    if (falhas.ids.size > 0) {
      avisarFalhas(falhas, sobreOsPulados);
      return;
    }
    const fechar = mostrar({
      body: `${alvos.length} marcados como ${rotuloDoLote(estado)}.${sobreOsPulados}`,
      uniqueID: 'lote',
      autoHideDuration: DESFAZER_LOTE_MS,
      endContent: (
        <Button
          label="Desfazer"
          variant="ghost"
          size="md"
          onClick={() => {
            fechar();
            void aplicar(anteriores).then(naoVoltaram => {
              if (naoVoltaram.ids.size > 0) avisarFalhas(naoVoltaram);
            });
          }}
        />
      ),
    });
  };
  return (
    <VStack gap={3}>
      <Text color="secondary">
        {`Ordenar pelo cabeçalho reordena só os ${linhas.length} editais carregados. O CSV sai como está na tela.`}
      </Text>
      {selectionState.selectedKeys.size > 0 && (
        <TableSelectionToolbar
          selection={selectionState}
          label="Triagem em lote"
          clearLabel="Limpar seleção"
          renderSelectionLabel={n => (n === 1 ? '1 selecionado' : `${n} selecionados`)}
          startContent={EM_LOTE.map(estado => (
            <Button
              key={estado ?? SEM_TRIAGEM}
              label={rotuloDoLote(estado)}
              variant="secondary"
              onClick={() => void triarSelecionados(estado)}
            />
          ))}
        />
      )}
      <Table<Linha>
        data={daPagina}
        columns={colunas}
        idKey="id"
        aria-label="Editais"
        aria-busy={atualizando}
        density="compact"
        verticalAlign="top"
        hasHover
        plugins={{prazoDaLinha, selecao, ordenacao, paginacao}}
      />
    </VStack>
  );
}