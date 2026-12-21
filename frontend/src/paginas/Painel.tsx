import {type ReactNode, useEffect, useRef, useState} from 'react';
import * as stylex from '@stylexjs/stylex';
import {Navigate, useSearchParams} from 'react-router';
import {Card} from '@astryxdesign/core/Card';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Grid} from '@astryxdesign/core/Grid';
import {useMediaQuery} from '@astryxdesign/core/hooks';
import {Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Table, type TableColumn} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {spacingVars} from '@astryxdesign/core/theme/tokens.stylex';
import {AvisoColeta} from '../componentes/AvisoColeta';
import {CabecalhoPagina} from '../componentes/CabecalhoPagina';
import {ContadorPainel} from '../componentes/ContadorPainel';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {FilaEditais} from '../componentes/FilaEditais';
import {OrdemCriterios} from '../componentes/OrdemCriterios';
import {PreviaEdital} from '../componentes/PreviaEdital';
import {bloqueioPorEtapa, useMudarTriagem} from '../componentes/TriagemEdital';
import {DIAS_DA_TECLA, ficaNaFila, useMudarAdiamento} from '../componentes/VerDepois';
import {useFonte} from '../dados/FonteContext';
import {
  DIAS_DECIDIR,
  DIAS_RETA_FINAL,
  ROTULOS_TRIAGEM,
  formatarDataHora,
  formatarPrazo,
  hojeEmBrasilia,
  idNaFonte,
  localidade,
  somarDias,
} from '../dados/formatos';
import type {
  Painel as DadosPainel,
  EditalResumo,
  ItemTalvez,
  SecaoDoPainel,
  TalvezInteresse,
} from '../dados/tipos';
import {type UsoAdiamentos, useAdiamentos} from '../dados/useAdiamentos';
import {useAtalhosTriagem} from '../dados/useAtalhosTriagem';
import {useCarga} from '../dados/useCarga';
import {type UsoPrioridade, usePrioridade} from '../dados/usePrioridade';
import {type UsoTriagem, useTriagem} from '../dados/useTriagem';

// Contadores lado a lado no desktop; no celular (390 px) dois por linha.
const COLUNAS_CONTADORES = {minWidth: 150, max: 4} as const;

// Cada contador leva à Lista com o mesmo recorte, para o número bater com o que ela mostra.
const TRIADOS = 'triagem=participar&triagem=avaliando';
const HREF_RETA_FINAL = `/editais?encerra_em_dias=${DIAS_RETA_FINAL}&${TRIADOS}`;
const HREF_NOVOS = '/editais?novos=true&triagem=sem';
// Com perfil de exemplo não há aderência: o contador não filtra por veredito.
const VEREDITOS_DECIDIR = 'veredito=apto&veredito=verificar&veredito=sem_analise';
const hrefDecidir = (perfilExemplo: boolean) =>
  `/editais?encerra_em_dias=${DIAS_DECIDIR}&triagem=sem${perfilExemplo ? '' : `&${VEREDITOS_DECIDIR}`}`;

type Chave = SecaoDoPainel['chave'];
const NOMES_DE_ABA = ['decidir', 'acompanhando', 'talvez'] as const;
type Aba = (typeof NOMES_DE_ABA)[number];
const FILA = 'fila';
const ehAba = (valor: string | null): valor is Aba => NOMES_DE_ABA.some(nome => nome === valor);

// As abas da fila e as seções do painel que cada uma junta, na ordem em que aparecem.
// O link para a Lista não leva número: o recorte de lá não é o mesmo das seções somadas.
type DefinicaoAba = {
  chaves: Chave[];
  vazio: string;
  /** O que fazer com a fila vazia. */
  oQueFazer: string;
  hrefLista: string;
  rotuloLista: string;
};
const ABAS: Record<Exclude<Aba, 'talvez'>, DefinicaoAba> = {
  decidir: {
    chaves: ['decidir', 'mais_adiante'],
    vazio: 'Nada para decidir agora.',
    oQueFazer: 'Os editais novos entram aqui a cada coleta. Os adiados voltam no dia marcado.',
    hrefLista: '/editais?triagem=sem',
    rotuloLista: 'Ver todos os sem triagem na lista',
  },
  acompanhando: {
    chaves: ['reta_final', 'acompanhando'],
    vazio: 'Nada em acompanhamento.',
    oQueFazer: 'Marque um edital como Avaliando ou Vamos participar para ele aparecer aqui.',
    hrefLista: `/editais?${TRIADOS}`,
    rotuloLista: 'Ver os triados na lista',
  },
};

const hrefEdital = (id: string) => `/edital/${encodeURIComponent(id)}`;

/** Editais e total das seções de uma aba, sem repetir quem aparece em duas. */
function daAba(dados: DadosPainel, chaves: Chave[]): {editais: EditalResumo[]; total: number} {
  const secoes = chaves.flatMap(chave => dados.secoes.filter(s => s.chave === chave));
  const vistos = new Set<string>();
  const editais = secoes
    .flatMap(s => s.editais)
    .filter(e => !vistos.has(e.id_publico) && vistos.add(e.id_publico));
  return {editais, total: secoes.reduce((soma, s) => soma + s.total, 0)};
}

// Nível da semelhança com o "parecido com" (faixas do back, sem calibração): nunca "%".
const NIVEIS: Record<ItemTalvez['nivel'], string> = {alta: 'alta', media: 'média', baixa: 'baixa'};
const semelhanca = ({nivel, similaridade}: ItemTalvez) =>
  `${NIVEIS[nivel]} (${similaridade.toFixed(2).replace('.', ',')})`;

const colunasTalvez = (agora: Date): TableColumn<ItemTalvez>[] => [
  {
    key: 'edital',
    header: 'Edital',
    renderCell: ({edital}) => (
      <VStack gap={1}>
        <Link href={hrefEdital(edital.id_publico)}>{edital.objeto}</Link>
        <Text type="supporting" color="secondary">
          {`${edital.orgao_nome} · ${localidade(edital.municipio, edital.uf)}`}
        </Text>
      </VStack>
    ),
  },
  {
    key: 'parecido',
    header: 'Parecido com',
    renderCell: ({parecido}) => (
      <VStack gap={1}>
        <Link href={hrefEdital(parecido.id_publico)}>
          {parecido.objeto ?? idNaFonte(parecido.id_publico)}
        </Link>
        <Text type="supporting" color="secondary">
          {parecido.triagem === null ? 'pego pelo filtro' : ROTULOS_TRIAGEM[parecido.triagem]}
        </Text>
      </VStack>
    ),
  },
  {key: 'similaridade', header: 'Semelhança', renderCell: semelhanca},
  {
    key: 'prazo',
    header: 'Prazo',
    renderCell: ({edital}) =>
      formatarPrazo(edital.data_encerramento_proposta, agora, edital.prazo_a_confirmar),
  },
];

/** Janela e de onde vem a comparação: triados e, com poucos deles, os que o filtro pega. */
function origemTalvez(dados: TalvezInteresse): string {
  const quando = `publicados nos últimos ${dados.dias} dias, calculado em ${formatarDataHora(dados.calculado_em)}`;
  if (dados.metodo !== 'sementes') return `Comparados com ${dados.rotulos} editais triados (${quando}).`;
  if (dados.rotulos === 0) {
    return `Ainda sem triagem: comparados com os editais que o filtro pega (${quando}).`;
  }
  return `Comparados com ${dados.rotulos} editais triados e, com peso menor, com os que o filtro pega (${quando}).`;
}

// Editais que as palavras do filtro não pegaram, mas que lembram os triados. É só sugestão:
// nada some da Lista por causa dela. A triagem fica no detalhe do edital (link da linha).
// Só carrega quando a aba é aberta.
function TalvezInteresseDaFila({agora}: {agora: Date}) {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(() => fonte.talvezInteresse(), 'talvez');
  if (carga.estado === 'carregando') return <Carregando rotulo="Carregando" alturas={[96]} />;
  if (carga.estado === 'erro') {
    return (
      <ErroAoCarregar
        titulo="Não foi possível carregar o talvez interesse"
        descricao="Verifique a conexão e tente de novo."
        onTentarDeNovo={tentarDeNovo}
      />
    );
  }
  const dados = carga.dados;
  if (dados.calculado_em === null) {
    return (
      <Text type="body" color="secondary">
        A lista ainda não foi calculada.
      </Text>
    );
  }
  return (
    <VStack gap={3}>
      <Text color="secondary">
        {`Fora das palavras do filtro, parecidos com o que já foi triado. ${origemTalvez(dados)}`}
      </Text>
      <Table
        aria-label="Talvez interesse"
        data={dados.itens}
        columns={colunasTalvez(agora)}
        idKey={item => item.edital.id_publico}
        density="compact"
        verticalAlign="top"
        emptyState={
          <EmptyState
            isCompact
            title="Nada parecido fora do filtro agora"
            description="A lista é refeita a cada coleta, com o que for triado até lá."
          />
        }
      />
    </VStack>
  );
}

// Fila e prévia lado a lado, em proporção (5 para 4), sem medida fixa; as duas encolhem.
const estilos = stylex.create({
  fila: {flexGrow: 5, flexBasis: 0, minWidth: 0},
  // A prévia acompanha a rolagem: quem marca a 15ª linha da fila continua vendo a decisão.
  // Nunca mais alta que a janela (menos a folga de cima e a de baixo): numa janela baixa ela
  // rola por dentro, e a triagem não fica abaixo da dobra esperando o fim da fila.
  previa: {
    flexGrow: 4,
    flexBasis: 0,
    minWidth: 0,
    position: 'sticky',
    top: spacingVars['--spacing-4'],
    maxHeight: `calc(100dvh - ${spacingVars['--spacing-8']})`,
    overflowY: 'auto',
  },
});

/** A fila num cartão e, com espaço na tela, a prévia em outro ao lado. */
function LadoALado({fila, previa}: {fila: ReactNode; previa: ReactNode | null}) {
  return (
    <HStack gap={4} vAlign="start">
      {/* A linha da fila já tem 8 px de recuo: com mais 8 do cartão, o texto fica a 16 px da
          borda, como na prévia ao lado. */}
      <Card padding={2} xstyle={estilos.fila}>
        {fila}
      </Card>
      {previa !== null && (
        <Card padding={4} xstyle={estilos.previa}>
          {previa}
        </Card>
      )}
    </HStack>
  );
}

type PropsFila = {
  dados: DadosPainel;
  aba: Exclude<Aba, 'talvez'>;
  triagem: UsoTriagem;
  adiamentos: UsoAdiamentos;
  /** Tela estreita: sem prévia, a linha abre o edital. */
  estreita: boolean;
};

// A fila de uma aba e a prévia do edital marcado. "Não vamos" e "ver depois" tiram a linha na
// hora e a marcação passa para a linha que ocupou o lugar. O adiado que encerra em até 7 dias
// continua na fila (a regra da API), com o selo "adiado até".
function FilaComPrevia({dados, aba, triagem, adiamentos, estreita}: PropsFila) {
  const agora = new Date();
  const {chaves, vazio, oQueFazer, hrefLista, rotuloLista} = ABAS[aba];
  const {editais, total} = daAba(dados, chaves);
  const adiadoAgora = (e: EditalResumo) => adiamentos.aqui(e) !== null && !ficaNaFila(e, agora);
  const visiveis = editais.filter(e => triagem.de(e)?.estado !== 'nao_vamos' && !adiadoAgora(e));
  const [marcado, setMarcado] = useState<{id: string; indice: number} | null>(null);
  // O marcado saiu da fila (foi descartado): fica a linha que ocupou o lugar dele.
  const indice = marcado === null ? 0 : visiveis.findIndex(e => e.id_publico === marcado.id);
  const atual =
    visiveis[indice === -1 ? Math.min(marcado?.indice ?? 0, visiveis.length - 1) : indice] ?? null;
  const selecionar = (id: string) =>
    setMarcado({id, indice: visiveis.findIndex(e => e.id_publico === id)});
  // Andar com J e K traz a linha marcada para a tela; o clique não rola nada.
  const porTeclado = useRef(false);
  const idAtual = atual?.id_publico ?? null;
  useEffect(() => {
    if (!porTeclado.current) return;
    porTeclado.current = false;
    const linha = document.querySelector('[role="main"] li [aria-current="true"]');
    // O jsdom dos testes não tem `scrollIntoView`.
    linha?.scrollIntoView?.({block: 'nearest'});
  }, [idAtual]);

  // Os atalhos triam o edital marcado com o mesmo aviso (e o mesmo "Desfazer") dos botões.
  const mudar = useMudarTriagem({
    idPublico: atual?.id_publico ?? '',
    triagem: atual === null ? null : triagem.de(atual),
    aoMudar: (estado, motivo) =>
      atual === null ? Promise.resolve('obsoleto') : triagem.mudar(atual, estado, motivo),
  });
  const mudarAdiamento = useMudarAdiamento(adiamentos);
  const adiavel = atual !== null && triagem.de(atual) === null;
  useAtalhosTriagem({
    ids: estreita ? [] : visiveis.map(e => e.id_publico),
    selecionado: estreita ? null : (atual?.id_publico ?? null),
    aoSelecionar: id => {
      porTeclado.current = true;
      selecionar(id);
    },
    // Com etapa registrada a triagem não muda (os botões da prévia ficam desabilitados).
    aoTriar: bloqueioPorEtapa(atual?.etapa) === undefined ? mudar : undefined,
    // A tecla D adia por 7 dias; edital triado não tem "ver depois".
    aoAdiar: adiavel
      ? () => mudarAdiamento(atual, somarDias(hojeEmBrasilia(agora), DIAS_DA_TECLA))
      : undefined,
  });

  const previa = estreita ? null : (
    <PreviaEdital
      edital={atual}
      agora={agora}
      triagem={triagem}
      hrefCompleto={atual === null ? '/editais' : hrefEdital(atual.id_publico)}
      adiamento={
        atual === null
          ? undefined
          : {ate: adiamentos.de(atual), aoMudar: ate => mudarAdiamento(atual, ate)}
      }
    />
  );
  if (visiveis.length === 0) {
    return <LadoALado fila={<EmptyState isCompact title={vazio} description={oQueFazer} />} previa={previa} />;
  }
  return (
    <VStack gap={3}>
      <LadoALado
        fila={
          <FilaEditais
            editais={visiveis}
            agora={agora}
            comAderencia={!dados.perfil_exemplo}
            selecionado={estreita ? null : (atual?.id_publico ?? null)}
            aoSelecionar={estreita ? undefined : selecionar}
            hrefDe={e => hrefEdital(e.id_publico)}
            triagem={triagem}
            adiadoAte={adiamentos.de}
          />
        }
        previa={previa}
      />
      {total > editais.length && (
        <Link href={hrefLista} isStandalone>
          {rotuloLista}
        </Link>
      )}
    </VStack>
  );
}
type PropsConteudo = {
  dados: DadosPainel;
  triagem: UsoTriagem;
  adiamentos: UsoAdiamentos;
  prioridade: UsoPrioridade;
  /** Recarregando com a ordem nova: a fila atual fica na tela, marcada como ocupada. */
  atualizando: boolean;
};

function Conteudo({dados, triagem, adiamentos, prioridade, atualizando}: PropsConteudo) {
  // A aba da fila vai na URL (`?fila=acompanhando`): voltar do edital cai na mesma aba.
  const [consulta, setConsulta] = useSearchParams();
  const pedida = consulta.get(FILA);
  const aba: Aba = ehAba(pedida) ? pedida : 'decidir';
  const setAba = (nova: Aba) =>
    setConsulta(
      atual => {
        const proxima = new URLSearchParams(atual);
        if (nova === 'decidir') proxima.delete(FILA);
        else proxima.set(FILA, nova);
        return proxima;
      },
      {replace: true},
    );
  // Abaixo de 1024 px não cabe fila e prévia lado a lado. Sem `matchMedia` vale o desktop.
  const estreita = useMediaQuery('(max-width: 1023px)');
  const decidir = hrefDecidir(dados.perfil_exemplo);
  const {contadores} = dados;
  const totalDe = (a: Exclude<Aba, 'talvez'>) => daAba(dados, ABAS[a].chaves).total;
  return (
    <VStack gap={4}>
      <AvisoColeta falhas={dados.coleta} />
      <Grid columns={COLUNAS_CONTADORES} gap={3}>
        <ContadorPainel valor={contadores.decidir} rotulo="para decidir" href={decidir} />
        <ContadorPainel valor={contadores.reta_final} rotulo="na reta final" href={HREF_RETA_FINAL} />
        <ContadorPainel valor={contadores.novos} rotulo="novos" href={HREF_NOVOS} />
        <ContadorPainel valor={contadores.abertos} rotulo="abertos ao todo" href="/editais" />
      </Grid>
      {dados.perfil_exemplo && (
        <Text color="secondary">Aderência indisponível: perfil não carregado.</Text>
      )}
      <HStack gap={3} vAlign="center" wrap="wrap">
        <SegmentedControl
          label="Fila"
          size="lg"
          value={aba}
          onChange={valor => setAba(ehAba(valor) ? valor : 'decidir')}>
          <SegmentedControlItem value="decidir" label={`Decidir · ${totalDe('decidir')}`} />
          <SegmentedControlItem
            value="acompanhando"
            label={`Acompanhando · ${totalDe('acompanhando')}`}
          />
          <SegmentedControlItem value="talvez" label="Talvez" />
        </SegmentedControl>
        <OrdemCriterios ordem={prioridade.ordem} aoPorEmPrimeiro={prioridade.porEmPrimeiro} />
      </HStack>
      {/* Só a fila espera a ordem nova: os controles ficam fora da área ocupada. */}
      <VStack gap={3} aria-busy={atualizando}>
        {aba === 'talvez' ? (
          <TalvezInteresseDaFila agora={new Date()} />
        ) : (
          // A chave zera a marcação ao trocar de aba.
          <FilaComPrevia
            key={aba}
            dados={dados}
            aba={aba}
            triagem={triagem}
            adiamentos={adiamentos}
            estreita={estreita}
          />
        )}
      </VStack>
    </VStack>
  );
}

// Home ("Hoje"): contadores que levam à Lista filtrada, faixa da coleta e a fila de decisão
// com a prévia e a triagem. Link antigo da Lista (#/?linha=...&uf=...) cai aqui e segue para
// /editais com a mesma consulta.
export function Painel() {
  const [consulta] = useSearchParams();
  if (consulta.has('linha') || consulta.has('uf')) {
    return <Navigate to={`/editais?${consulta.toString()}`} replace />;
  }
  return <PainelCarregado />;
}

const HOJE_POR_EXTENSO = new Intl.DateTimeFormat('pt-BR', {
  weekday: 'long',
  day: 'numeric',
  month: 'long',
  timeZone: 'America/Sao_Paulo',
});

function PainelCarregado() {
  const fonte = useFonte();
  const prioridade = usePrioridade();
  // Sem preferência carregada, o servidor usa a ordem padrão. Espera a preferência para não
  // carregar duas vezes.
  const ordem = prioridade.ordem.length > 0 ? prioridade.ordem : undefined;
  // Trocar a ordem recarrega sem tirar a fila da tela (`suave`): nada pisca nem rola.
  const {carga, atualizando, tentarDeNovo} = useCarga(
    () => fonte.painel(ordem),
    'painel',
    prioridade.estado !== 'carregando',
    ordem?.join(',') ?? '',
  );
  // Um só para a página: o "Desfazer" de uma linha que já sumiu ainda passa por aqui.
  // Triar apaga o "ver depois" no servidor: a triagem gravada avisa o adiamento da tela.
  const adiamentos = useAdiamentos();
  const triagem = useTriagem(adiamentos.esquecer);
  return (
    <Layout
      header={
        <CabecalhoPagina titulo="Hoje" subtitulo={HOJE_POR_EXTENSO.format(new Date())} />
      }
      content={
        // Sem rolagem própria: quem rola é a página, e é nela que a prévia fica presa.
        <LayoutContent padding={6} isScrollable={false}>
          {carga.estado === 'carregando' && (
            <Carregando rotulo="Carregando o painel" alturas={[64, 160, 160]} />
          )}
          {carga.estado === 'erro' && (
            <ErroAoCarregar
              titulo="Não foi possível carregar o painel"
              descricao="Verifique a conexão e tente de novo."
              onTentarDeNovo={tentarDeNovo}
            />
          )}
          {carga.estado === 'pronto' && (
            <Conteudo
              dados={carga.dados}
              triagem={triagem}
              adiamentos={adiamentos}
              prioridade={prioridade}
              atualizando={atualizando}
            />
          )}
        </LayoutContent>
      }
    />
  );
}
