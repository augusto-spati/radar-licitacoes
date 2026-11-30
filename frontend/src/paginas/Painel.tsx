import {useState} from 'react';
import {Navigate, useSearchParams} from 'react-router';
import {Collapsible} from '@astryxdesign/core/Collapsible';
import {Grid} from '@astryxdesign/core/Grid';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {VStack} from '@astryxdesign/core/Stack';
import {Table, type TableColumn} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {AvisoColeta} from '../componentes/AvisoColeta';
import {ContadorPainel} from '../componentes/ContadorPainel';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {PrioridadeCriterios} from '../componentes/PrioridadeCriterios';
import {SecaoPainel} from '../componentes/SecaoPainel';
import {useFonte} from '../dados/FonteContext';
import {
  DIAS_DECIDIR,
  DIAS_RETA_FINAL,
  ROTULOS_TRIAGEM,
  formatarDataHora,
  formatarPrazo,
  idNaFonte,
  localidade,
} from '../dados/formatos';
import type {
  Painel as DadosPainel,
  ItemTalvez,
  SecaoDoPainel,
  TalvezInteresse,
} from '../dados/tipos';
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
type DefinicaoSecao = {
  chave: Chave;
  titulo: string;
  descricao: string;
  vazio: string;
  hrefLista: string;
  rotuloLista?: string;
  recolhida?: boolean;
  ocultarNaoVamos?: boolean;
};

// As cinco seções, na ordem da tela. Um cartão triado fica onde estava até a próxima carga;
// só o "Não vamos" some na hora (fora da seção Não vamos).
const definicoes = (decidir: string): DefinicaoSecao[] => [
  {
    chave: 'reta_final',
    titulo: 'Reta final',
    descricao: `Vamos participar ou avaliando, encerra em até ${DIAS_RETA_FINAL} dias`,
    vazio: 'Nada na reta final.',
    hrefLista: HREF_RETA_FINAL,
  },
  {
    chave: 'decidir',
    titulo: 'Decidir',
    descricao: `Sem triagem, encerra em até ${DIAS_DECIDIR} dias`,
    vazio: 'Nada para decidir agora.',
    hrefLista: decidir,
  },
  {
    chave: 'acompanhando',
    titulo: 'Acompanhando',
    descricao: `Vamos participar ou avaliando, encerra em mais de ${DIAS_RETA_FINAL} dias`,
    vazio: 'Nada em acompanhamento.',
    hrefLista: `/editais?${TRIADOS}`,
    rotuloLista: 'Ver os triados na lista',
  },
  {
    chave: 'mais_adiante',
    titulo: 'Mais adiante',
    descricao: `Sem triagem, encerra em mais de ${DIAS_DECIDIR} dias`,
    vazio: 'Nada mais adiante.',
    hrefLista: '/editais',
    rotuloLista: 'Ver todos os abertos na lista',
    recolhida: true,
  },
  {
    chave: 'nao_vamos',
    titulo: 'Não vamos',
    descricao: 'Os últimos 5 descartados, com quem e quando',
    vazio: 'Nenhum descartado.',
    hrefLista: '/editais?triagem=nao_vamos',
    recolhida: true,
    ocultarNaoVamos: false,
  },
];

function Conteudo({
  dados,
  triagem,
  prioridade,
  atualizando,
}: {
  dados: DadosPainel;
  triagem: UsoTriagem;
  prioridade: UsoPrioridade;
  /** Recarregando com a ordem nova: as seções atuais ficam na tela, marcadas como ocupadas. */
  atualizando: boolean;
}) {
  const agora = new Date();
  const comAderencia = !dados.perfil_exemplo;
  const decidir = hrefDecidir(dados.perfil_exemplo);
  const secao = (chave: Chave) =>
    dados.secoes.find(s => s.chave === chave) ?? {chave, total: 0, editais: []};
  const {contadores} = dados;
  return (
    <VStack gap={6}>
      <AvisoColeta falhas={dados.coleta} />
      <Grid columns={COLUNAS_CONTADORES} gap={4}>
        <ContadorPainel
          valor={contadores.reta_final}
          rotulo="na reta final"
          href={HREF_RETA_FINAL}
        />
        <ContadorPainel valor={contadores.decidir} rotulo="para decidir" href={decidir} />
        <ContadorPainel valor={contadores.novos} rotulo="novos" href={HREF_NOVOS} />
        <ContadorPainel valor={contadores.abertos} rotulo="abertos ao todo" href="/editais" />
      </Grid>
      {dados.perfil_exemplo && (
        <Text type="supporting" color="secondary">
          Aderência indisponível: perfil não carregado.
        </Text>
      )}
      <PrioridadeCriterios ordem={prioridade.ordem} aoPorEmPrimeiro={prioridade.porEmPrimeiro} />
      {/* Só as seções esperam a ordem nova: o controle de prioridade fica fora da área ocupada. */}
      <VStack gap={6} aria-busy={atualizando}>
        {definicoes(decidir).map(d => (
          <SecaoPainel
            key={d.chave}
            {...d}
            secao={secao(d.chave)}
            agora={agora}
            comAderencia={comAderencia}
            triagem={triagem}
          />
        ))}
      </VStack>
      <SecaoTalvez agora={agora} />
      {/* Avisos dos diários oficiais (Querido Diário): página própria, fora do menu. */}
      <Link href="/diarios" isStandalone>
        Avisos dos diários oficiais
      </Link>
    </VStack>
  );
}

// Nível da semelhança com o "parecido com" (faixas do back, sem calibração): nunca "%".
const NIVEIS: Record<ItemTalvez['nivel'], string> = {alta: 'alta', media: 'média', baixa: 'baixa'};
const semelhanca = ({nivel, similaridade}: ItemTalvez) =>
  `${NIVEIS[nivel]} (${similaridade.toFixed(2).replace('.', ',')})`;
const hrefEdital = (id: string) => `/edital/${encodeURIComponent(id)}`;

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
  {
    key: 'similaridade',
    header: 'Semelhança',
    renderCell: semelhanca,
  },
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

function ConteudoTalvez({dados, agora}: {dados: TalvezInteresse; agora: Date}) {
  if (dados.calculado_em === null) {
    return (
      <Text type="body" color="secondary">
        A lista ainda não foi calculada.
      </Text>
    );
  }
  return (
    <VStack gap={3}>
      <Text type="supporting" color="secondary">
        {origemTalvez(dados)}
      </Text>
      <Table
        data={dados.itens}
        columns={colunasTalvez(agora)}
        idKey={item => item.edital.id_publico}
        density="compact"
        verticalAlign="top"
        emptyState={
          <Text type="body" color="secondary">
            Nada parecido fora do filtro agora.
          </Text>
        }
      />
    </VStack>
  );
}

// Editais que as palavras do filtro não pegaram, mas que lembram os triados. É só sugestão:
// nada some da Lista por causa dela. A triagem fica no detalhe do edital (link da linha).
function SecaoTalvez({agora}: {agora: Date}) {
  const fonte = useFonte();
  // `aberta` abre e fecha; `jaAbriu` só liga (na 1ª abertura) e decide a busca: recolher não
  // descarta os dados nem busca de novo ao reabrir.
  const [aberta, setAberta] = useState(false);
  const [jaAbriu, setJaAbriu] = useState(false);
  const {carga, tentarDeNovo} = useCarga(() => fonte.talvezInteresse(), 'talvez', jaAbriu);
  const mudar = (abrir: boolean) => {
    setAberta(abrir);
    if (abrir) setJaAbriu(true);
  };
  return (
    <VStack gap={3}>
      <VStack gap={1}>
        <Heading level={2}>Talvez interesse</Heading>
        <Text type="supporting" color="secondary">
          Fora das palavras do filtro, parecidos com o que já foi triado
        </Text>
      </VStack>
      <Collapsible
        trigger="Mostrar talvez interesse"
        isOpen={aberta}
        onOpenChange={mudar}>
        {jaAbriu && carga.estado === 'carregando' && (
          <Carregando rotulo="Carregando" alturas={[96]} />
        )}
        {carga.estado === 'erro' && (
          <ErroAoCarregar
            titulo="Não foi possível carregar o talvez interesse"
            descricao="Verifique a conexão e tente de novo."
            onTentarDeNovo={tentarDeNovo}
          />
        )}
        {carga.estado === 'pronto' && <ConteudoTalvez dados={carga.dados} agora={agora} />}
      </Collapsible>
    </VStack>
  );
}

// Home: contadores que levam à Lista filtrada, faixa da coleta e as cinco seções, com a
// triagem em cada cartão. Link antigo da Lista (#/?linha=...&uf=...) cai aqui e segue para
// /editais com a mesma consulta.
export function Painel() {
  const [consulta] = useSearchParams();
  if (consulta.has('linha') || consulta.has('uf')) {
    return <Navigate to={`/editais?${consulta.toString()}`} replace />;
  }
  return <PainelCarregado />;
}

function PainelCarregado() {
  const fonte = useFonte();
  const prioridade = usePrioridade();
  // Sem preferência carregada, o servidor usa a ordem padrão. Espera a preferência para não
  // carregar duas vezes.
  const ordem = prioridade.ordem.length > 0 ? prioridade.ordem : undefined;
  // Trocar a prioridade recarrega sem tirar o painel da tela (`suave`): nada pisca nem rola.
  const {carga, atualizando, tentarDeNovo} = useCarga(
    () => fonte.painel(ordem),
    'painel',
    prioridade.estado !== 'carregando',
    ordem?.join(',') ?? '',
  );
  // Um só para a página: o "Desfazer" de um cartão que já sumiu ainda passa por aqui.
  const triagem = useTriagem();
  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={6}>
          <Heading level={1}>Painel</Heading>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={6}>
          {carga.estado === 'carregando' && (
            <Carregando rotulo="Carregando o painel" alturas={[96, 160, 160]} />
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
              prioridade={prioridade}
              atualizando={atualizando}
            />
          )}
        </LayoutContent>
      }
    />
  );
}
