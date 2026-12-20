import {useState} from 'react';
import * as stylex from '@stylexjs/stylex';
import {Card} from '@astryxdesign/core/Card';
import {Link} from '@astryxdesign/core/Link';
import {MoreMenu} from '@astryxdesign/core/MoreMenu';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {StatusDot, type StatusDotVariant} from '@astryxdesign/core/StatusDot';
import {proportional, Table, type TableColumn, useTableGroupedRows} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {
  formatarDiaMes,
  formatarPrazo,
  hojeEmBrasilia,
  instante,
  localidadeDoEdital,
  MOTIVOS_PERDA,
  ROTULOS_ETAPA,
  ROTULOS_RESULTADO,
  valorDoEdital,
} from '../dados/formatos';
import type {CartaoAcompanhamento, EtapaDoQuadro} from '../dados/tipos';
import type {Mudanca} from '../dados/useEtapas';
import {useAcoesDaEtapa} from './EtapaDoEdital';
import {corDoPrazo} from './FilaEditais';

type Chave = EtapaDoQuadro['chave'];

type Props = {
  /** As quatro etapas, na ordem do quadro, já com o cartão na etapa em que está agora. */
  etapas: EtapaDoQuadro[];
  agora: Date;
  /** Tela estreita: as colunas do quadro empilham e a lista fica só com o edital e o menu. */
  estreita: boolean;
  aoMudar: (cartao: CartaoAcompanhamento, mudanca: Mudanca) => void;
};

const ETAPAS: Record<Chave, {ponto: StatusDotVariant; vazio: string}> = {
  avaliando: {ponto: 'neutral', vazio: 'Nenhum edital em avaliação.'},
  participar: {ponto: 'accent', vazio: 'Nenhum edital esperando a proposta.'},
  proposta_enviada: {ponto: 'warning', vazio: 'Nenhuma proposta esperando resultado.'},
  resultado: {ponto: 'success', vazio: 'Nenhum resultado nos últimos 90 dias.'},
};

const hrefEdital = (id: string, consulta = '') => `/edital/${encodeURIComponent(id)}${consulta}`;

/** "4 de 6 documentos prontos"; sem checklist, nulo. */
function textoDoChecklist({checklist_feitos: feitos, checklist_total: total}: CartaoAcompanhamento) {
  if (total === 0) return null;
  return `${feitos} de ${total} ${total === 1 ? 'documento pronto' : 'documentos prontos'}`;
}

// Prazo passado não é urgência: o selo fica cinza.
const corDoSelo = (cartao: CartaoAcompanhamento, agora: Date) =>
  cartao.data_encerramento_proposta !== null &&
  instante(cartao.data_encerramento_proposta) < agora.getTime()
    ? 'gray'
    : corDoPrazo(cartao, agora);

type PropsCartao = {cartao: CartaoAcompanhamento; chave: Chave; agora: Date};

// Com o resultado registrado o prazo de encerramento não diz mais nada: o selo mostra o dia
// (de Brasília) em que o resultado entrou.
function SeloDePrazo({cartao, agora}: Omit<PropsCartao, 'chave'>) {
  const {etapa, alterado_em: quando} = cartao.acompanhamento ?? {};
  if (etapa === 'resultado' && quando !== undefined) {
    const dia = formatarDiaMes(hojeEmBrasilia(new Date(quando)));
    return <Token label={`registrado em ${dia}`} size="sm" color="gray" />;
  }
  return (
    <Token
      label={formatarPrazo(cartao.data_encerramento_proposta, agora, cartao.prazo_a_confirmar)}
      size="sm"
      color={corDoSelo(cartao, agora)}
    />
  );
}

/** O resultado (com o motivo da perda) e o selo de edital alterado; nada se não há nenhum. */
function Situacao({cartao}: {cartao: CartaoAcompanhamento}) {
  const {resultado = null, motivo = null} = cartao.acompanhamento ?? {};
  if (resultado === null && !cartao.alterado) return null;
  return (
    <HStack gap={1} wrap="wrap">
      {resultado !== null && (
        <Token
          label={`${ROTULOS_RESULTADO[resultado]}${motivo === null ? '' : `: ${MOTIVOS_PERDA[motivo]}`}`}
          size="sm"
          color={resultado === 'vencemos' ? 'green' : 'red'}
        />
      )}
      {cartao.alterado && <Token label="Edital alterado" size="sm" color="orange" />}
    </HStack>
  );
}

type PropsMenu = Omit<PropsCartao, 'agora'> & {aoMudar: Props['aoMudar']};

// O menu do cartão: abrir o edital e, de "Vamos participar" em diante, os passos da etapa.
// "Avaliando" ainda é triagem, que se muda no edital.
function MenuDoCartao({cartao, chave, aoMudar}: PropsMenu) {
  const {acoes, dialogo} = useAcoesDaEtapa(cartao.acompanhamento, m => aoMudar(cartao, m));
  return (
    <>
      <MoreMenu
        label={`Ações: ${cartao.objeto}`}
        size="sm"
        alignment="end"
        items={[
          {label: 'Abrir o edital', href: hrefEdital(cartao.id_publico)},
          {label: 'Abrir o checklist', href: hrefEdital(cartao.id_publico, '?aba=checklist')},
          ...(chave === 'avaliando' ? [] : [{type: 'divider' as const}, ...acoes]),
        ]}
      />
      {dialogo}
    </>
  );
}

const estilos = stylex.create({
  // Quatro colunas iguais, que encolhem juntas; o conteúdo não as alarga.
  coluna: {flexGrow: 1, flexBasis: 0, minWidth: 0},
  // O objeto ocupa o que sobra ao lado do menu.
  folga: {flexGrow: 1, minWidth: 0},
});

function Cartao({cartao, chave, agora, aoMudar}: PropsCartao & {aoMudar: Props['aoMudar']}) {
  const checklist = textoDoChecklist(cartao);
  return (
    <Card padding={3} role="listitem">
      <VStack gap={2}>
        <HStack gap={1} vAlign="center">
          <HStack xstyle={estilos.folga}>
            <SeloDePrazo cartao={cartao} agora={agora} />
          </HStack>
          <MenuDoCartao cartao={cartao} chave={chave} aoMudar={aoMudar} />
        </HStack>
        <VStack gap={1}>
          <Link href={hrefEdital(cartao.id_publico)} weight="semibold" color="primary" maxLines={3}>
            {cartao.objeto}
          </Link>
          <Text type="supporting" color="secondary" maxLines={2} hasTruncateTooltip={false}>
            {`${cartao.orgao_nome} · ${localidadeDoEdital(cartao)} · ${valorDoEdital(cartao)}`}
          </Text>
        </VStack>
        {checklist !== null && (
          <VStack gap={1}>
            <Text type="supporting">{checklist}</Text>
            <ProgressBar
              label={`Checklist: ${cartao.objeto}`}
              isLabelHidden
              value={cartao.checklist_feitos}
              max={cartao.checklist_total}
              variant={cartao.checklist_feitos === cartao.checklist_total ? 'success' : 'accent'}
            />
          </VStack>
        )}
        <Situacao cartao={cartao} />
      </VStack>
    </Card>
  );
}

/**
 * O quadro do Acompanhamento: uma coluna por etapa, com contador, e um cartão por edital. Mover
 * de etapa é pelo menu do cartão (não há arrastar).
 */
export function QuadroEtapas({etapas, agora, estreita, aoMudar}: Props) {
  const Colunas = estreita ? VStack : HStack;
  return (
    <Colunas gap={3} vAlign="start">
      {etapas.map(({chave, editais}) => (
        <Card
          key={chave}
          variant="muted"
          padding={3}
          xstyle={estreita ? undefined : estilos.coluna}
          role="region"
          aria-label={ROTULOS_ETAPA[chave]}>
          <VStack gap={3}>
            <HStack gap={2} vAlign="center">
              <StatusDot variant={ETAPAS[chave].ponto} label="" />
              <HStack xstyle={estilos.folga}>
                <Heading level={4} accessibilityLevel={2}>
                  {ROTULOS_ETAPA[chave]}
                </Heading>
              </HStack>
              <Text type="supporting" color="secondary" hasTabularNumbers>
                {editais.length}
              </Text>
            </HStack>
            {editais.length === 0 ? (
              <Text type="supporting" color="secondary">
                {ETAPAS[chave].vazio}
              </Text>
            ) : (
              <VStack gap={2} role="list">
                {editais.map(cartao => (
                  <Cartao
                    key={cartao.id_publico}
                    cartao={cartao}
                    chave={chave}
                    agora={agora}
                    aoMudar={aoMudar}
                  />
                ))}
              </VStack>
            )}
          </VStack>
        </Card>
      ))}
    </Colunas>
  );
}

// A linha da tabela leva a etapa em que o cartão está. O resultado e o selo de edital alterado
// vão embaixo do objeto: com uma coluna a mais a tabela não cabe em 1280 px sem rolar.
type Linha = CartaoAcompanhamento & {chave: Chave};

type PropsColunas = Omit<Props, 'etapas'>;

// Peso igual ao piso (em décimos): a tabela só fica mais larga que a tela se a soma dos pisos
// não couber, e o que sobra é dividido na mesma proporção.
const largura = (piso: number) => proportional(piso / 10, {minWidth: piso});

// Em tela estreita só cabem o edital e o menu: o prazo e o checklist descem para a célula do
// edital, em vez de ficarem em colunas que só aparecem rolando a tabela para o lado.
const colunasDaLista = ({agora, estreita, aoMudar}: PropsColunas): TableColumn<Linha>[] => {
  const edital: TableColumn<Linha> = {
    key: 'edital',
    header: 'Edital',
    width: largura(estreita ? 240 : 360),
    renderCell: linha => (
      <VStack gap={1}>
        <Link href={hrefEdital(linha.id_publico)} maxLines={2}>
          {linha.objeto}
        </Link>
        <Text type="supporting" color="secondary" maxLines={1} hasTruncateTooltip={false}>
          {`${linha.orgao_nome} · ${localidadeDoEdital(linha)}`}
        </Text>
        {estreita && (
          <HStack gap={2} vAlign="center" wrap="wrap">
            <SeloDePrazo cartao={linha} agora={agora} />
            <Text type="supporting">{textoDoChecklist(linha) ?? 'Sem checklist'}</Text>
          </HStack>
        )}
        <Situacao cartao={linha} />
      </VStack>
    ),
  };
  const acoes: TableColumn<Linha> = {
    key: 'acoes',
    header: 'Ações',
    align: 'end',
    width: largura(estreita ? 64 : 88),
    renderCell: linha => <MenuDoCartao cartao={linha} chave={linha.chave} aoMudar={aoMudar} />,
  };
  return estreita ? [edital, acoes] : [edital, ...colunasLargas(agora), acoes];
};

const colunasLargas = (agora: Date): TableColumn<Linha>[] => [
  {
    key: 'prazo',
    header: 'Prazo',
    width: largura(200),
    renderCell: linha => <SeloDePrazo cartao={linha} agora={agora} />,
  },
  {
    key: 'valor',
    header: 'Valor',
    align: 'end',
    width: largura(100),
    renderCell: valorDoEdital,
  },
  {
    key: 'checklist',
    header: 'O que falta',
    width: largura(180),
    renderCell: linha => textoDoChecklist(linha) ?? 'Sem checklist',
  },
];

const ORDEM_DOS_GRUPOS = Object.values(ROTULOS_ETAPA);

/** A mesma informação do quadro numa tabela, com as linhas agrupadas por etapa. */
export function ListaEtapas({etapas, ...resto}: Props) {
  const [recolhidos, setRecolhidos] = useState<Set<string>>(new Set());
  const grupos = useTableGroupedRows<Linha>({
    data: etapas.flatMap(({chave, editais}) => editais.map(cartao => ({...cartao, chave}))),
    groupBy: linha => ROTULOS_ETAPA[linha.chave],
    groupOrder: ORDEM_DOS_GRUPOS,
    getRowKey: linha => linha.id_publico,
    collapsedGroups: recolhidos,
    onToggleGroup: grupo =>
      setRecolhidos(atuais => {
        const novos = new Set(atuais);
        if (!novos.delete(grupo)) novos.add(grupo);
        return novos;
      }),
  });
  return (
    <Table
      aria-label="Editais acompanhados"
      data={grupos.data}
      columns={colunasDaLista(resto)}
      idKey={grupos.idKey}
      plugins={{grupos: grupos.plugin}}
      verticalAlign="top"
    />
  );
}
