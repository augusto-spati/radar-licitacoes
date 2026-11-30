import {Banner} from '@astryxdesign/core/Banner';
import {Collapsible} from '@astryxdesign/core/Collapsible';
import {Link} from '@astryxdesign/core/Link';
import {List, ListItem} from '@astryxdesign/core/List';
import {VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {formatarDataHora, linkHttp, nomeCampo, textoDoPrazo} from '../dados/formatos';
import type {
  Analise,
  DocumentoAnalise,
  ItemAnalise,
  PrazoProcesso,
  RiscoAnalise,
} from '../dados/tipos';
import type {Carga} from '../dados/useCarga';
import {Carregando, ErroAoCarregar} from './EstadoCarga';

type Veredito = Analise['veredito'];
type Situacao = ItemAnalise['situacao'];
type CorToken = 'green' | 'red' | 'yellow' | 'gray';

const VEREDITOS: Record<Veredito, {status: 'success' | 'error' | 'warning'; titulo: string}> = {
  apto: {status: 'success', titulo: 'Atende ao perfil da FR'},
  inapto: {status: 'error', titulo: 'Não atende ao perfil da FR'},
  verificar: {status: 'warning', titulo: 'Verificar antes de participar'},
};

const SITUACOES: Record<Situacao, {rotulo: string; cor: CorToken}> = {
  atende: {rotulo: 'Atende', cor: 'green'},
  nao_atende: {rotulo: 'Não atende', cor: 'red'},
  verificar: {rotulo: 'Verificar', cor: 'yellow'},
  informativo: {rotulo: 'Informativo', cor: 'gray'},
};

const STATUS_DOCUMENTO: Record<DocumentoAnalise['status'], string | null> = {
  extraido: null,
  parcial: 'texto extraído só em parte',
  sem_texto: 'sem texto (PDF escaneado)',
  nao_pdf: 'formato não lido (nem PDF nem Word)',
  grande_demais: 'grande demais para ler',
  falha: 'falhou ao baixar',
};

/** O motivo real de um documento não lido (ou lido em parte); null quando foi lido inteiro. */
function problemaDoDocumento(documento: DocumentoAnalise): string | null {
  const {status, paginas, paginas_total: total} = documento;
  if (status === 'parcial' && paginas !== null && total !== null) {
    return `texto extraído em parte: ${paginas} de ${total} páginas`;
  }
  if (status === 'falha' && documento.baixado) return 'baixado, mas o texto não foi extraído';
  if (status === 'nao_pdf' && documento.zip_sem_edital) {
    return 'ZIP sem edital, termo de referência ou habilitação';
  }
  return STATUS_DOCUMENTO[status];
}

// Grupos da ficha "Riscos e pagamento", na ordem em que aparecem.
const GRUPOS_RISCO: Record<RiscoAnalise['campo'], string> = {
  criterio_julgamento: 'Critério de julgamento',
  modo_disputa: 'Modo de disputa',
  pagamento: 'Pagamento',
  reajuste: 'Reajuste',
  bdi_referencia: 'BDI do orçamento do órgão',
  mobilizacao: 'Mobilização',
  exigencia_operacional: 'Exigência operacional',
  penalidade: 'Penalidade',
};
const ORDEM_RISCO = Object.keys(GRUPOS_RISCO);

const PRAZOS: Record<PrazoProcesso['tipo'], string> = {
  impugnacao: 'Limite para impugnação',
  esclarecimento: 'Limite para pedido de esclarecimento',
  sessao: 'Sessão pública',
  visita_tecnica: 'Visita técnica',
};

type Local = {documento: string | null; pagina: number | null};

function onde(item: Local): string | null {
  if (item.documento === null) return item.pagina === null ? null : `página ${item.pagina}`;
  return item.pagina === null ? item.documento : `${item.documento}, página ${item.pagina}`;
}

/** O trecho literal do edital, com o documento e a página quando há. */
function Trecho({trecho, local}: {trecho: string; local: Local}) {
  const lugar = onde(local);
  return (
    <Text type="supporting" color="secondary">
      “{trecho}”{lugar === null ? '' : ` (${lugar})`}
    </Text>
  );
}

// Verificação cruzada: um segundo modelo, de outra família, releu as páginas sem ver a 1ª leitura.
const VERIFICACOES: Record<Exclude<ItemAnalise['verificacao'], ''>, string> = {
  confirmada: 'Conferido por um 2º modelo',
  divergente: 'Divergência entre modelos — verificar',
};

// Selo do que a IA leu sem acerto medido: nunca aparece como dado firme.
const A_CONFERIR = <Token label="A conferir" size="sm" color="gray" />;

function Exigencia({item}: {item: ItemAnalise}) {
  const {rotulo, cor} = SITUACOES[item.situacao];
  return (
    <ListItem
      align="start"
      label={nomeCampo(item.campo)}
      endContent={item.medido ? <Token label={rotulo} size="sm" color={cor} /> : A_CONFERIR}
      description={
        <VStack gap={1}>
          {!item.medido && <Text type="supporting">Leitura da IA: {rotulo.toLowerCase()}</Text>}
          <Text type="supporting">Exigido: {item.exigido}</Text>
          <Text type="supporting">Perfil da FR: {item.perfil}</Text>
          <Text type="supporting">Por quê: {item.motivo}</Text>
          {item.trecho !== null && <Trecho trecho={item.trecho} local={item} />}
          {item.verificacao ? (
            <Text type="supporting" color="secondary">
              {VERIFICACOES[item.verificacao]}
            </Text>
          ) : null}
        </VStack>
      }
    />
  );
}

function Documento({documento}: {documento: DocumentoAnalise}) {
  const problema = problemaDoDocumento(documento);
  const quantas = documento.paginas_total ?? documento.paginas;
  const paginas = quantas === null ? '' : ` (${quantas} páginas)`;
  const destino = linkHttp(documento.url);
  const titulo = `${documento.titulo}${paginas}`;
  return (
    <ListItem
      label={
        destino === null ? (
          titulo
        ) : (
          <Link href={destino} target="_blank" rel="noopener noreferrer">
            {titulo}
          </Link>
        )
      }
      description={problema ?? undefined}
    />
  );
}

function Resultado({analise}: {analise: Analise}) {
  const {status, titulo} = VEREDITOS[analise.veredito];
  // Lidos/disponíveis são gravados na análise; nulos nas antigas (aí fica o texto genérico).
  const {documentos_lidos: lidos, documentos_disponiveis: disponiveis} = analise;
  const conhecido = lidos != null && disponiveis != null;
  const parcial =
    conhecido && lidos < disponiveis ? ` Lidos ${lidos} de ${disponiveis} documentos.` : '';
  const motivo = !conhecido
    ? ' Análise incompleta: algum documento não pôde ser lido.'
    : parcial
      ? ' Análise incompleta.'
      : ' Análise incompleta: parte do texto não foi analisada.';
  const incompleta = `${analise.incompleta ? motivo : ''}${parcial}`;
  const medidos = analise.itens.filter(item => item.medido);
  const aConferir = analise.itens.length - medidos.length;
  return (
    <VStack gap={3}>
      <Banner
        status={status}
        title={titulo}
        description={`${analise.aviso}${incompleta}`}
        collapsible={false}
      />
      {medidos.length === 0 ? (
        <Text type="body" color="secondary">
          {aConferir === 0
            ? 'A IA não achou exigência de habilitação nos documentos lidos.'
            : 'Nenhuma exigência com leitura conferida: o que a IA leu está logo abaixo, a conferir.'}
        </Text>
      ) : (
        <List hasDividers header={<Heading level={3}>Exigências do edital</Heading>}>
          {medidos.map((item, i) => (
            <Exigencia key={i} item={item} />
          ))}
        </List>
      )}
      <NaoConferidos analise={analise} />
      {analise.documentos.length > 0 && (
        <List hasDividers header={<Heading level={3}>Documentos lidos</Heading>}>
          {analise.documentos.map(documento => (
            <Documento key={documento.url} documento={documento} />
          ))}
        </List>
      )}
      <Text type="supporting" color="secondary">
        Analisado em {formatarDataHora(analise.criada_em)} por {analise.modelo}.
      </Text>
    </VStack>
  );
}

function Risco({risco}: {risco: RiscoAnalise}) {
  const conferir = risco.numero_a_conferir || risco.conflito;
  return (
    <ListItem
      align="start"
      label={GRUPOS_RISCO[risco.campo]}
      endContent={
        !risco.medido ? (
          A_CONFERIR
        ) : conferir ? (
          <Token label="Conferir" size="sm" color="yellow" />
        ) : undefined
      }
      description={
        <VStack gap={1}>
          <Text type="supporting">{risco.texto}</Text>
          {risco.numero_a_conferir && (
            <Text type="supporting">
              O número que a IA citou não está no trecho: confira no edital.
            </Text>
          )}
          {risco.conflito && (
            <Text type="supporting">O edital traz mais de um valor: confira no edital.</Text>
          )}
          <Trecho trecho={risco.trecho} local={risco} />
        </VStack>
      }
    />
  );
}

function Prazo({prazo}: {prazo: PrazoProcesso}) {
  return (
    <ListItem
      align="start"
      label={PRAZOS[prazo.tipo]}
      endContent={prazo.medido ? undefined : A_CONFERIR}
      description={
        <VStack gap={1}>
          <Text type="supporting">{textoDoPrazo(prazo)}</Text>
          <Trecho trecho={prazo.trecho} local={prazo} />
        </VStack>
      }
    />
  );
}

function emOrdem(riscos: RiscoAnalise[]): RiscoAnalise[] {
  return [...riscos].sort((a, b) => ORDEM_RISCO.indexOf(a.campo) - ORDEM_RISCO.indexOf(b.campo));
}

/** Prazos e condições do contrato, cada um com o trecho; lista vazia não aparece. */
type PropsFicha = {riscos: RiscoAnalise[]; prazos: PrazoProcesso[]; nivel: 3 | 4};

function ListasDaFicha({riscos, prazos, nivel}: PropsFicha) {
  return (
    <>
      {prazos.length > 0 && (
        <List hasDividers header={<Heading level={nivel}>Prazos do processo</Heading>}>
          {prazos.map((prazo, i) => (
            <Prazo key={i} prazo={prazo} />
          ))}
        </List>
      )}
      {riscos.length > 0 && (
        <List hasDividers header={<Heading level={nivel}>Condições do contrato</Heading>}>
          {riscos.map((risco, i) => (
            <Risco key={i} risco={risco} />
          ))}
        </List>
      )}
    </>
  );
}

/**
 * "Lido pela IA, ainda não conferido": os campos sem acerto medido (`medido: false`), juntos e
 * recolhidos, com o selo "A conferir". Não decidem o veredito.
 */
function NaoConferidos({analise}: {analise: Analise}) {
  const itens = analise.itens.filter(item => !item.medido);
  const riscos = emOrdem(analise.riscos.filter(risco => !risco.medido));
  const prazos = analise.prazos_processo.filter(prazo => !prazo.medido);
  const total = itens.length + riscos.length + prazos.length;
  if (total === 0) return null;
  return (
    <VStack gap={1}>
      <Heading level={3}>Lido pela IA, ainda não conferido (pode ter erros)</Heading>
      <Text type="supporting" color="secondary">
        A leitura destes campos ainda não teve o acerto medido: não decidem o veredito nem os
        pontos contestáveis firmes. Confira cada um no trecho do edital.
      </Text>
      <Collapsible
        trigger={`${total} ${total === 1 ? 'item' : 'itens'} a conferir`}
        defaultIsOpen={false}
      >
        <VStack gap={2}>
          {itens.length > 0 && (
            <List hasDividers header={<Heading level={4}>Exigências</Heading>}>
              {itens.map((item, i) => (
                <Exigencia key={i} item={item} />
              ))}
            </List>
          )}
          <ListasDaFicha riscos={riscos} prazos={prazos} nivel={4} />
        </VStack>
      </Collapsible>
    </VStack>
  );
}

/**
 * Seção "Riscos e pagamento": ficha informativa, somente leitura, fora do veredito. Só o que tem
 * acerto medido; o resto fica em "Lido pela IA, ainda não conferido".
 */
function RiscosPagamento({analise}: {analise: Analise}) {
  const riscos = emOrdem(analise.riscos.filter(risco => risco.medido));
  const prazos = analise.prazos_processo.filter(prazo => prazo.medido);
  const lidos = analise.riscos.length + analise.prazos_processo.length;
  return (
    <VStack gap={2}>
      <Heading level={2}>Riscos e pagamento</Heading>
      {riscos.length === 0 && prazos.length === 0 ? (
        <Text type="body" color="secondary">
          {lidos === 0
            ? 'A IA não achou prazos do processo, condições de pagamento nem penalidades nos documentos lidos.'
            : 'Nenhum item conferido ainda: o que a IA leu está em "Lido pela IA, ainda não conferido", acima.'}
        </Text>
      ) : (
        <Text type="supporting" color="secondary">
          Informativo: não muda o veredito. Segundo o que a IA extraiu; confira cada item no
          trecho.
        </Text>
      )}
      <ListasDaFicha riscos={riscos} prazos={prazos} nivel={3} />
    </VStack>
  );
}

type Props = {carga: Carga<Analise | null>; onTentarDeNovo: () => void};

/** Bloco "Aderência à FR" do detalhe: o resultado da análise por IA, quando há. */
export function Aderencia({carga, onTentarDeNovo}: Props) {
  return (
    <VStack gap={2}>
      <Heading level={2}>Aderência à FR</Heading>
      {carga.estado === 'carregando' && <Carregando rotulo="Carregando análise" alturas={[80]} />}
      {carga.estado === 'erro' && (
        <ErroAoCarregar
          titulo="Não foi possível carregar a análise"
          onTentarDeNovo={onTentarDeNovo}
        />
      )}
      {carga.estado === 'pronto' &&
        (carga.dados === null ? (
          <Text type="body" color="secondary">
            Este edital ainda não foi analisado. A análise por IA roda uma vez por dia, em parte dos
            editais abertos, assim que o órgão publica o edital.
          </Text>
        ) : (
          <VStack gap={4}>
            <Resultado analise={carga.dados} />
            <RiscosPagamento analise={carga.dados} />
          </VStack>
        ))}
    </VStack>
  );
}
