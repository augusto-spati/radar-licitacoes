import {createContext, type ReactNode, useContext, useState} from 'react';
import {Flag} from 'lucide-react';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Collapsible} from '@astryxdesign/core/Collapsible';
import {Icon} from '@astryxdesign/core/Icon';
import {Link} from '@astryxdesign/core/Link';
import {List, ListItem} from '@astryxdesign/core/List';
import {RadioList, RadioListItem} from '@astryxdesign/core/RadioList';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextArea} from '@astryxdesign/core/TextArea';
import {useToast} from '@astryxdesign/core/Toast';
import {Token} from '@astryxdesign/core/Token';
import {mensagemDoErro} from '../dados/fonteApi';
import {useFonte} from '../dados/FonteContext';
import {formatarDataHora, linkHttp, nomeCampo, textoDoPrazo} from '../dados/formatos';
import type {
  Analise,
  Contestacao,
  DocumentoAnalise,
  ItemAnalise,
  PrazoProcesso,
  RiscoAnalise,
} from '../dados/tipos';
import type {Carga} from '../dados/useCarga';
import {DialogoFormulario} from './DialogoFormulario';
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

// "A análise está errada": os mesmos limites do back (radar.editais.modelos).
const MAX_TRECHO = 500;
const MAX_TEXTO = 500;
type Tipo = Contestacao['tipo'];
const TIPOS: Record<Tipo, string> = {
  errado: 'A leitura está errada',
  faltou: 'Faltou uma exigência',
};
const ehTipo = (v: string): v is Tipo => Object.hasOwn(TIPOS, v);
const NAO_MUDA_O_VEREDITO =
  'Viu um erro na leitura? "Está errado" registra o ponto para a conferência; o veredito não muda.';
const FALHA_AO_CONTESTAR = 'Não foi possível registrar. Tente de novo.';

/**
 * O trecho do item como vai na contestação: a API recusa acima de 500 caracteres, então ele é
 * cortado (e aparado, como ela grava). É também a âncora que casa a contestação com o item.
 */
export const trechoContestado = (trecho: string | null): string =>
  (trecho ?? '').trim().slice(0, MAX_TRECHO).trim();

const ehDoItem = (c: Contestacao, item: ItemAnalise): boolean =>
  c.campo === item.campo && c.trecho === trechoContestado(item.trecho);

// Uma pessoa contestando de novo o mesmo ponto só troca o texto (como na API).
const mesmoPonto = (a: Contestacao, b: Contestacao): boolean =>
  a.campo === b.campo && a.trecho === b.trecho && a.tipo === b.tipo && a.por === b.por;

/** Quem apontou, quando e o quê, em uma linha. */
const textoDaContestacao = (c: Contestacao): string =>
  `${c.por}, ${formatarDataHora(c.em)}: ${TIPOS[c.tipo]}${c.texto ? ` — ${c.texto}` : ''}`;

type Contestar = {de: (item: ItemAnalise) => Contestacao[]; abrir: (item: ItemAnalise) => void};
// Sem provedor (a análise mostrada fora do edital), as exigências ficam só de leitura.
const ContextoContestar = createContext<Contestar | null>(null);

type PropsDialogoContestar = {
  item: ItemAnalise;
  /** Grava; devolve a frase da falha, ou null quando deu certo. */
  aoEnviar: (tipo: Tipo, texto: string | null) => Promise<string | null>;
  aoFechar: () => void;
};

function DialogoContestar({item, aoEnviar, aoFechar}: PropsDialogoContestar) {
  const [tipo, setTipo] = useState<Tipo>('errado');
  const [texto, setTexto] = useState('');
  const [recusa, setRecusa] = useState<string | null>(null);
  const [gravando, setGravando] = useState(false);
  const enviar = async () => {
    const limpo = texto.trim();
    if (limpo.length > MAX_TEXTO) {
      setRecusa(`O texto pode ter até ${MAX_TEXTO} caracteres (este tem ${limpo.length}).`);
      return;
    }
    // A API não aceita "faltou" sem dizer o quê (nem trecho nem texto).
    if (tipo === 'faltou' && limpo === '' && trechoContestado(item.trecho) === '') {
      setRecusa('Diga qual exigência faltou.');
      return;
    }
    setGravando(true);
    const falha = await aoEnviar(tipo, limpo === '' ? null : limpo);
    setGravando(false);
    if (falha === null) aoFechar();
    else setRecusa(falha);
  };
  return (
    <DialogoFormulario
      titulo="A análise está errada"
      subtitulo={`${nomeCampo(item.campo)}. Fica registrado para a conferência; o veredito não muda.`}
      rotuloConfirmar="Registrar"
      aoConfirmar={() => void enviar()}
      aoFechar={aoFechar}
      ocupado={gravando}>
      <VStack gap={4}>
        <RadioList
          label="O que está errado?"
          value={tipo}
          onChange={valor => setTipo(ehTipo(valor) ? valor : 'errado')}>
          {(Object.keys(TIPOS) as Tipo[]).map(t => (
            <RadioListItem key={t} value={t} label={TIPOS[t]} />
          ))}
        </RadioList>
        <TextArea
          label="O que você viu"
          isOptional
          value={texto}
          onChange={novo => {
            setTexto(novo);
            setRecusa(null);
          }}
          maxLength={MAX_TEXTO}
          htmlMaxLength={MAX_TEXTO}
          rows={3}
          width="100%"
          status={recusa === null ? undefined : {type: 'error', message: recusa}}
        />
      </VStack>
    </DialogoFormulario>
  );
}

/** As contestações feitas nesta tela e como acrescentar uma (a que a API acabou de gravar). */
export type ContestacoesNovas = {lista: Contestacao[]; juntar: (gravada: Contestacao) => void};

/**
 * O estado das contestações feitas agora. Mora em quem carrega a análise (a página do edital),
 * não na aba: a análise é carregada uma vez, e o que foi apontado não pode sumir ao trocar de
 * aba e voltar.
 */
export function useContestacoesNovas(): ContestacoesNovas {
  const [lista, setLista] = useState<Contestacao[]>([]);
  const juntar = (gravada: Contestacao) =>
    setLista(atual => [...atual.filter(c => !mesmoPonto(c, gravada)), gravada]);
  return {lista, juntar};
}

type PropsContestacoes = {
  id: string;
  analise: Analise;
  novas: ContestacoesNovas;
  children: ReactNode;
};

/**
 * Dá às exigências a ação "Está errado" e as contestações já registradas (as da análise e as
 * feitas agora), e mostra, no fim, as que não casam com nenhuma exigência.
 */
function ContestacoesDaAnalise({id, analise, novas: {lista: novas, juntar}, children}: PropsContestacoes) {
  const fonte = useFonte();
  const mostrar = useToast();
  const [contestando, setContestando] = useState<ItemAnalise | null>(null);
  const antigas = (analise.contestacoes ?? []).filter(c => !novas.some(n => mesmoPonto(n, c)));
  const todas = [...antigas, ...novas];
  const outras = todas.filter(c => !analise.itens.some(item => ehDoItem(c, item)));

  const enviar = (item: ItemAnalise) => (tipo: Tipo, texto: string | null) =>
    fonte.contestar(id, {campo: item.campo, trecho: trechoContestado(item.trecho), tipo, texto}).then(
      gravada => {
        juntar(gravada);
        mostrar({body: 'Registrado para a conferência. O veredito não muda.', uniqueID: `contestar-${id}`});
        return null;
      },
      // O teto de contestações (409) chega com a frase da API.
      (erro: unknown) => mensagemDoErro(erro, FALHA_AO_CONTESTAR),
    );

  return (
    <ContextoContestar
      value={{de: item => todas.filter(c => ehDoItem(c, item)), abrir: setContestando}}>
      {children}
      {outras.length > 0 && (
        <VStack gap={1}>
          <Heading level={3}>Outras observações sobre a análise</Heading>
          {outras.map((c, i) => (
            <Text key={i} type="supporting">
              {`${nomeCampo(c.campo)} · ${textoDaContestacao(c)}`}
            </Text>
          ))}
        </VStack>
      )}
      {contestando !== null && (
        <DialogoContestar
          item={contestando}
          aoEnviar={enviar(contestando)}
          aoFechar={() => setContestando(null)}
        />
      )}
    </ContextoContestar>
  );
}

function Exigencia({item}: {item: ItemAnalise}) {
  const {rotulo, cor} = SITUACOES[item.situacao];
  const contestar = useContext(ContextoContestar);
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
          {contestar?.de(item).map((c, i) => (
            <Text key={i} type="supporting" weight="semibold">
              {`Apontado por ${textoDaContestacao(c)}`}
            </Text>
          ))}
          {contestar !== null && (
            <HStack gap={2}>
              <Button
                label={`Está errado: ${nomeCampo(item.campo)}`}
                variant="ghost"
                size="sm"
                icon={<Icon icon={Flag} size="sm" />}
                onClick={() => contestar.abrir(item)}>
                Está errado
              </Button>
            </HStack>
          )}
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
      {analise.itens.length > 0 && (
        <Text type="supporting" color="secondary">
          {NAO_MUDA_O_VEREDITO}
        </Text>
      )}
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

type Props = {
  /** O `id_publico` do edital, para registrar "a análise está errada". */
  id: string;
  carga: Carga<Analise | null>;
  onTentarDeNovo: () => void;
  /** As contestações feitas nesta tela (`useContestacoesNovas`, em quem carrega a análise). */
  novas: ContestacoesNovas;
};

/** Bloco "Aderência à FR" do detalhe: o resultado da análise por IA, quando há. */
export function Aderencia({id, carga, onTentarDeNovo, novas}: Props) {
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
            <ContestacoesDaAnalise id={id} analise={carga.dados} novas={novas}>
              <Resultado analise={carga.dados} />
            </ContestacoesDaAnalise>
            <RiscosPagamento analise={carga.dados} />
          </VStack>
        ))}
    </VStack>
  );
}
