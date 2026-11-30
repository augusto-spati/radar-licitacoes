import {Navigate, useSearchParams} from 'react-router';
import {Grid} from '@astryxdesign/core/Grid';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {AvisoColeta} from '../componentes/AvisoColeta';
import {ContadorPainel} from '../componentes/ContadorPainel';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {PrioridadeCriterios} from '../componentes/PrioridadeCriterios';
import {SecaoPainel} from '../componentes/SecaoPainel';
import {useFonte} from '../dados/FonteContext';
import {DIAS_DECIDIR, DIAS_RETA_FINAL} from '../dados/formatos';
import type {Painel as DadosPainel, SecaoDoPainel} from '../dados/tipos';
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
      {/* Avisos dos diários oficiais (Querido Diário): página própria, fora do menu. */}
      <Link href="/diarios" isStandalone>
        Avisos dos diários oficiais
      </Link>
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
