import {useState} from 'react';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Collapsible} from '@astryxdesign/core/Collapsible';
import {List, ListItem} from '@astryxdesign/core/List';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {formatarDataHora} from '../dados/formatos';
import type {
  Contestaveis,
  EvidenciaContestavel,
  FundamentoContestavel,
  PontoContestavel,
  PrazoContestavel,
} from '../dados/tipos';
import type {Carga} from '../dados/useCarga';
import {Carregando, ErroAoCarregar} from './EstadoCarga';

type CorToken = 'green' | 'yellow' | 'gray';

/** De onde vem o argumento: é o que o cartão mostra, no lugar de "tese forte/média". */
const ORIGENS: Record<PontoContestavel['origem'], {rotulo: string; cor: CorToken}> = {
  lei: {rotulo: 'Limite da lei', cor: 'green'},
  tcu: {rotulo: 'Entendimento do TCU', cor: 'yellow'},
  analogia: {rotulo: 'Analogia (estatal)', cor: 'gray'},
};

type Grupos = {
  impugnar: PontoContestavel[];
  perguntar: PontoContestavel[];
  hipoteses: PontoContestavel[];
  fracas: number;
};

/**
 * Vale impugnar: limite violado no texto do edital. Vale perguntar: a exigência é legítima se
 * justificada no processo, que o Radar não vê. Hipótese: o Radar não tem o dado que decide.
 * Tese fraca de impugnação não aparece (só é contada), nem na tela nem na minuta: a API
 * aplica a mesma regra (`pontos_da_peca`).
 */
export function agrupar(pontos: PontoContestavel[]): Grupos {
  const firmes = pontos.filter(p => !p.condicional);
  const deImpugnar = firmes.filter(p => p.tipo_pedido === 'impugnacao');
  return {
    impugnar: deImpugnar.filter(p => p.forca !== 'fraca'),
    perguntar: firmes.filter(p => p.tipo_pedido === 'esclarecimento'),
    hipoteses: pontos.filter(p => p.condicional),
    fracas: deImpugnar.filter(p => p.forca === 'fraca').length,
  };
}

const REGIMES: Record<Contestaveis['regime'], string> = {
  'lei_14133': 'Lei 14.133/2021',
  'lei_13303':
    'estatal (Lei 13.303/2016 e regulamento próprio); a Lei 14.133/2021 vale por analogia',
  'nao_identificado':
    'não identificado. O Radar não sabe se o órgão é estatal (Lei 13.303/2016) ou administração direta (Lei 14.133/2021): confirme no edital',
};

/** "AAAA-MM-DD" em "dd/mm/aaaa" (data pura, sem fuso). */
const dataPura = (iso: string): string => iso.split('-').reverse().join('/');

function onde({documento, pagina}: EvidenciaContestavel): string | null {
  if (documento === null) return pagina === null ? null : `página ${pagina}`;
  return pagina === null ? documento : `${documento}, página ${pagina}`;
}

const citar = (fundamentos: FundamentoContestavel[]): string =>
  fundamentos.map(f => (f.por_analogia ? `${f.texto} (por analogia)` : f.texto)).join('; ');

/** O limite estimado em uma frase: o último dia e quantos dias úteis faltam. */
export function textoDoPrazo(prazo: PrazoContestavel): string {
  if (prazo.data_limite === null) {
    return 'Prazo para impugnar: o edital não tem data de sessão conhecida.';
  }
  const base = `Limite estimado para impugnar: ${dataPura(prazo.data_limite)}`;
  if (prazo.vencido === true) return `${base} (já passou).`;
  const resta = prazo.dias_uteis_restantes ?? 0;
  const falta = resta === 1 ? 'último dia útil' : `${resta} dias úteis, contando hoje`;
  return `${base} (${falta}).`;
}

const SESSOES: Record<NonNullable<PrazoContestavel['origem_sessao']>, string> = {
  abertura: 'data de abertura do cadastro',
  encerramento: 'encerramento do recebimento das propostas',
  mais_cedo: 'a mais cedo das datas do cadastro',
};

/** A sessão que o cálculo considerou, para conferir no edital. */
export function textoDaSessao(prazo: PrazoContestavel): string | null {
  if (prazo.data_sessao === null || prazo.origem_sessao === null) return null;
  const sessao = formatarDataHora(prazo.data_sessao);
  return `Sessão considerada: ${sessao} (${SESSOES[prazo.origem_sessao]}). Confira no edital.`;
}

const NOMES_REGIME: Record<PrazoContestavel['opcoes'][number]['regime'], string> = {
  'lei_14133': 'Se for administração direta, autarquia ou fundação',
  'lei_13303': 'Se for empresa pública ou sociedade de economia mista',
};

/** Regime não identificado: o prazo de cada lei, para a pessoa ver os dois. */
export function textoDaOpcao(opcao: PrazoContestavel['opcoes'][number]): string {
  const limite = opcao.data_limite === null ? 'sem data de sessão' : dataPura(opcao.data_limite);
  return `${NOMES_REGIME[opcao.regime]}: ${opcao.dias_uteis_antes} dias úteis antes da sessão, limite ${limite} (${opcao.fundamento.texto}).`;
}

/** Prazo que a IA leu no edital sem acerto medido: nunca é o limite, só a conferir. */
export function textoDoPrazoLido(prazo: PrazoContestavel): string | null {
  const data = prazo.limite_lido_a_conferir ?? null;
  const dias = prazo.dias_lidos_a_conferir ?? null;
  if (data !== null) return `O edital parece indicar o limite ${dataPura(data)} (lido pela IA, a conferir no trecho).`;
  if (dias !== null) {
    return `O edital parece indicar ${dias} dias úteis antes da sessão (lido pela IA, a conferir no trecho).`;
  }
  return null;
}

function PrazoLimite({prazo}: {prazo: PrazoContestavel}) {
  const sessao = textoDaSessao(prazo);
  const lido = textoDoPrazoLido(prazo);
  const contagem =
    prazo.origem === 'edital'
      ? 'Prazo lido no próprio edital.'
      : prazo.fundamento === null
        ? null
        : `Contagem: ${prazo.dias_uteis_antes ?? '?'} dias úteis antes da sessão (${prazo.fundamento.texto}).`;
  return (
    <VStack gap={1}>
      {prazo.data_segura !== null && prazo.vencido !== true && (
        <Text type="body">Data segura para protocolar: {dataPura(prazo.data_segura)}.</Text>
      )}
      <Text type="body">{textoDoPrazo(prazo)}</Text>
      {sessao !== null && <Text type="supporting">{sessao}</Text>}
      {contagem !== null && <Text type="supporting">{contagem}</Text>}
      {lido !== null && <Text type="supporting">{lido}</Text>}
      {prazo.opcoes.length > 1 &&
        prazo.opcoes.map(opcao => (
          <Text key={opcao.regime} type="supporting">
            {textoDaOpcao(opcao)}
          </Text>
        ))}
      <Text type="supporting" color="secondary">
        {prazo.aviso}
      </Text>
    </VStack>
  );
}

function Evidencia({evidencia}: {evidencia: EvidenciaContestavel}) {
  const local = onde(evidencia);
  return (
    <Text type="supporting" color="secondary">
      “{evidencia.trecho}”{local === null ? '' : ` (${local})`}
    </Text>
  );
}

function Ponto({ponto}: {ponto: PontoContestavel}) {
  // Hipótese não tem "fundamento": o Radar não decidiu se há o que contestar.
  const fundamentos = ponto.condicional ? [] : ponto.fundamentos;
  const verificados = fundamentos.filter(f => f.status === 'verificado');
  const aConferir = fundamentos.filter(f => f.status !== 'verificado');
  const {rotulo, cor} = ponto.condicional
    ? {rotulo: 'A conferir', cor: 'gray' as const}
    : ORIGENS[ponto.origem];
  return (
    <ListItem
      align="start"
      label={ponto.titulo}
      endContent={<Token label={rotulo} size="sm" color={cor} />}
      description={
        <VStack gap={1}>
          <Text type="supporting">{ponto.resumo}</Text>
          {verificados.length > 0 && (
            <Text type="supporting">Fundamento: {citar(verificados)}.</Text>
          )}
          {aConferir.length > 0 && (
            <Text type="supporting" color="secondary">
              A conferir no inteiro teor antes de citar: {citar(aConferir)}.
            </Text>
          )}
          {!ponto.condicional && ponto.ressalva !== null && (
            <Text type="supporting" color="secondary">
              Ressalva: {ponto.ressalva}
            </Text>
          )}
          {ponto.evidencias.map((evidencia, i) => (
            <Evidencia key={i} evidencia={evidencia} />
          ))}
        </VStack>
      }
    />
  );
}

type PropsGrupo = {titulo: string; explicacao: string; pontos: PontoContestavel[]};

function Grupo({titulo, explicacao, pontos}: PropsGrupo) {
  if (pontos.length === 0) return null;
  return (
    <List
      hasDividers
      header={
        <VStack gap={1}>
          <Heading level={3}>{titulo}</Heading>
          <Text type="supporting" color="secondary">
            {explicacao}
          </Text>
        </VStack>
      }
    >
      {pontos.map(ponto => (
        <Ponto key={`${ponto.id}-${String(ponto.condicional)}`} ponto={ponto} />
      ))}
    </List>
  );
}

function Triagem({pontos}: {pontos: PontoContestavel[]}) {
  const {impugnar, perguntar, hipoteses, fracas} = agrupar(pontos);
  return (
    <VStack gap={3}>
      {impugnar.length + perguntar.length === 0 && (
        <Text type="body" color="secondary">
          Nenhum ponto firme para impugnar ou perguntar neste edital.
        </Text>
      )}
      <Grupo
        titulo="Vale impugnar"
        explicacao="O trecho parece passar de um limite: confira o trecho no edital e leve à revisão jurídica."
        pontos={impugnar}
      />
      <Grupo
        titulo="Vale perguntar"
        explicacao="A exigência é legítima quando justificada no processo, que o Radar não vê: o caminho é o pedido de esclarecimento."
        pontos={perguntar}
      />
      {fracas > 0 && (
        <Text type="supporting" color="secondary">
          {fracas === 1
            ? 'Mais 1 tese fraca de impugnação ficou fora desta tela e da minuta.'
            : `Mais ${fracas} teses fracas de impugnação ficaram fora desta tela e da minuta.`}
        </Text>
      )}
      {hipoteses.length > 0 && (
        <Collapsible trigger={`Hipóteses a conferir (${hipoteses.length})`} defaultIsOpen={false}>
          <Grupo
            titulo="Hipóteses a conferir"
            explicacao="O Radar não tem o dado que decide (a quantidade total da parcela, o preço da proposta). Não são achados: são itens para a equipe conferir."
            pontos={hipoteses}
          />
        </Collapsible>
      )}
    </VStack>
  );
}

/** Entrega o texto como arquivo, sem ir ao servidor. */
function baixarTexto(nome: string, texto: string): void {
  const url = URL.createObjectURL(new Blob([texto], {type: 'text/markdown;charset=utf-8'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = nome;
  link.click();
  URL.revokeObjectURL(url);
}

type PropsMinuta = {minuta: string; arquivo: string; cabecalho: string};

function Minuta({minuta, arquivo, cabecalho}: PropsMinuta) {
  const [recado, setRecado] = useState<string | null>(null);
  const copiar = async () => {
    try {
      await navigator.clipboard.writeText(minuta);
      setRecado('Minuta copiada.');
    } catch {
      setRecado('Não foi possível copiar. Use "Baixar minuta".');
    }
  };
  return (
    <VStack gap={2}>
      <Heading level={3}>Minuta</Heading>
      <Text type="supporting">
        {cabecalho}. O texto é montado por modelo, só com as teses do catálogo e os trechos do
        edital; não é escrito por IA. As notas internas, no fim do arquivo, não se protocolam.
      </Text>
      <HStack gap={2} wrap="wrap">
        <Button label="Copiar minuta" variant="secondary" onClick={() => void copiar()} />
        <Button
          label="Baixar minuta"
          variant="secondary"
          onClick={() => baixarTexto(arquivo, minuta)}
        />
      </HStack>
      {recado !== null && <Text type="supporting">{recado}</Text>}
    </VStack>
  );
}

function Resultado({dados}: {dados: Contestaveis}) {
  const pontos = dados.pontos_contestaveis;
  return (
    <VStack gap={3}>
      <PrazoLimite prazo={dados.prazo} />
      <Text type="supporting" color="secondary">
        Regime considerado: {REGIMES[dados.regime]}.
        {dados.regime === 'lei_13303' && dados.regime_origem === 'nome_orgao'
          ? ' O regime foi deduzido do nome do órgão: confirme no edital.'
          : ''}
      </Text>
      {!dados.analisado && (
        <Text type="body" color="secondary">
          Este edital ainda não foi analisado: os pontos contestáveis aparecem depois da análise
          das exigências.
        </Text>
      )}
      {dados.analisado && pontos.length === 0 && (
        <Text type="body" color="secondary">
          Nenhum ponto do catálogo apareceu nas exigências extraídas deste edital.
        </Text>
      )}
      {pontos.length > 0 && (
        <VStack gap={3}>
          <Banner
            status="warning"
            title="Triagem, não parecer jurídico"
            description={dados.aviso}
            collapsible={false}
          />
          <Triagem pontos={pontos} />
          {dados.minuta !== null && (
            <Minuta
              minuta={dados.minuta}
              arquivo={dados.minuta_arquivo}
              cabecalho={dados.minuta_cabecalho}
            />
          )}
          {dados.minuta_indisponivel !== null && (
            <Banner
              status="error"
              title="Minuta indisponível"
              description={dados.minuta_indisponivel}
              collapsible={false}
            />
          )}
        </VStack>
      )}
    </VStack>
  );
}

type Props = {carga: Carga<Contestaveis | null>; onTentarDeNovo: () => void};

/** Bloco "Pontos contestáveis" do detalhe: prazo-limite, teses do catálogo e a minuta. */
export function PontosContestaveis({carga, onTentarDeNovo}: Props) {
  return (
    <VStack gap={2}>
      <Heading level={2}>Pontos contestáveis</Heading>
      {carga.estado === 'carregando' && (
        <Carregando rotulo="Carregando pontos contestáveis" alturas={[80]} />
      )}
      {carga.estado === 'erro' && (
        <ErroAoCarregar
          titulo="Não foi possível carregar os pontos contestáveis"
          onTentarDeNovo={onTentarDeNovo}
        />
      )}
      {carga.estado === 'pronto' &&
        (carga.dados === null ? (
          <Text type="body" color="secondary">
            Sem pontos contestáveis para este edital.
          </Text>
        ) : (
          <Resultado dados={carga.dados} />
        ))}
    </VStack>
  );
}
