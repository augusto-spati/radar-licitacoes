import {useSearchParams} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {useMediaQuery} from '@astryxdesign/core/hooks';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {useMudarEtapa} from '../componentes/EtapaDoEdital';
import {ListaEtapas, QuadroEtapas} from '../componentes/QuadroEtapas';
import {SemanaDePrazos} from '../componentes/SemanaDePrazos';
import {useFonte} from '../dados/FonteContext';
import {ROTULOS_ETAPA} from '../dados/formatos';
import type {CartaoAcompanhamento, EtapaDoQuadro, Quadro} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';
import {type UsoEtapas, useEtapas} from '../dados/useEtapas';

// Quadro ou lista: a escolha vai na URL (`?visao=lista`) para o link e o "voltar" a manterem.
const VISAO = 'visao';
const LISTA = 'lista';
const QUADRO = 'quadro';
const HREF_DESCARTADOS = '/editais?triagem=nao_vamos';
const CHAVES = Object.keys(ROTULOS_ETAPA) as EtapaDoQuadro['chave'][];

/**
 * As quatro etapas com cada cartão onde ele está agora: quem mudou de etapa nesta tela (o
 * último toque, antes mesmo de a API responder) vai para o fim da coluna nova.
 */
function etapasAtuais(quadro: Quadro, etapas: UsoEtapas): EtapaDoQuadro[] {
  const colunas = new Map(CHAVES.map(chave => [chave, [] as CartaoAcompanhamento[]]));
  const movidos: [EtapaDoQuadro['chave'], CartaoAcompanhamento][] = [];
  for (const {chave, editais} of quadro.etapas) {
    for (const cartao of editais) {
      const acompanhamento = etapas.de(cartao.id_publico, cartao.acompanhamento);
      // Sem etapa gravada o cartão fica na coluna da triagem; o que acabou de perder a etapa
      // volta a "Vamos participar".
      const agora = acompanhamento?.etapa ?? (chave === 'avaliando' ? chave : 'participar');
      if (agora === chave) colunas.get(chave)?.push({...cartao, acompanhamento});
      else movidos.push([agora, {...cartao, acompanhamento}]);
    }
  }
  for (const [chave, cartao] of movidos) colunas.get(chave)?.push(cartao);
  return CHAVES.map(chave => ({chave, editais: colunas.get(chave) ?? []}));
}

// "Não vamos" não é etapa: fica só a contagem, com o caminho para a lista.
function Descartados() {
  const fonte = useFonte();
  const {carga} = useCarga(() => fonte.listar({triagens: ['nao_vamos']}), 'descartados');
  const total = carga.estado === 'pronto' ? carga.dados.editais.length : 0;
  if (total === 0) return null;
  return (
    <Text type="body" color="secondary">
      {`Não vamos: ${total} ${total === 1 ? 'descartado' : 'descartados'}. `}
      <Link href={HREF_DESCARTADOS}>Ver na lista de editais</Link>
    </Text>
  );
}

function Conteudo({quadro, emLista}: {quadro: Quadro; emLista: boolean}) {
  const agora = new Date();
  // Abaixo de 1024 px quatro colunas não cabem lado a lado. Sem `matchMedia` vale o desktop.
  const estreita = useMediaQuery('(max-width: 1023px)');
  const etapas = useEtapas();
  const mudar = useMudarEtapa(etapas);
  const atuais = etapasAtuais(quadro, etapas);
  const aoMudar: Parameters<typeof QuadroEtapas>[0]['aoMudar'] = (cartao, mudanca) =>
    mudar(cartao.id_publico, cartao.acompanhamento, mudanca);

  if (atuais.every(etapa => etapa.editais.length === 0)) {
    return (
      <VStack gap={4}>
        <EmptyState
          title="Nenhum edital em acompanhamento"
          description="Marque um edital como Avaliando ou Vamos participar para ele aparecer aqui."
          actions={<Button label="Ir para o Hoje" variant="primary" href="/" />}
        />
        <Descartados />
      </VStack>
    );
  }
  return (
    <VStack gap={6}>
      <SemanaDePrazos prazos={quadro.semana} agora={agora} estreita={estreita} />
      {emLista ? (
        <ListaEtapas etapas={atuais} agora={agora} estreita={estreita} aoMudar={aoMudar} />
      ) : (
        <QuadroEtapas etapas={atuais} agora={agora} estreita={estreita} aoMudar={aoMudar} />
      )}
      <Descartados />
    </VStack>
  );
}

// Acompanhamento, a partir do template `kanban-board`: cabeçalho com a troca Quadro/Lista, a
// faixa dos prazos da semana e uma coluna por etapa. Do template saiu o arrastar: a etapa muda
// pelo menu do cartão, com aviso e "Desfazer".
export function Acompanhamento() {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(() => fonte.acompanhamento(), 'acompanhamento');
  const [consulta, setConsulta] = useSearchParams();
  const emLista = consulta.get(VISAO) === LISTA;
  const trocarVisao = (valor: string) =>
    setConsulta(
      atual => {
        const nova = new URLSearchParams(atual);
        if (valor === LISTA) nova.set(VISAO, LISTA);
        else nova.delete(VISAO);
        return nova;
      },
      {replace: true},
    );
  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={6}>
          <HStack gap={4} vAlign="center" hAlign="between" wrap="wrap">
            <VStack gap={0}>
              <Heading level={1}>Acompanhamento</Heading>
              <Text type="body" color="secondary">
                Os editais que você marcou, da avaliação ao resultado
              </Text>
            </VStack>
            <SegmentedControl
              label="Visão"
              size="lg"
              value={emLista ? LISTA : QUADRO}
              onChange={trocarVisao}>
              <SegmentedControlItem value={QUADRO} label="Quadro" />
              <SegmentedControlItem value={LISTA} label="Lista" />
            </SegmentedControl>
          </HStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={6}>
          {carga.estado === 'carregando' && (
            <Carregando rotulo="Carregando o acompanhamento" alturas={[96, 320]} />
          )}
          {carga.estado === 'erro' && (
            <ErroAoCarregar
              titulo="Não foi possível carregar o acompanhamento"
              descricao="Verifique a conexão e tente de novo."
              onTentarDeNovo={tentarDeNovo}
            />
          )}
          {carga.estado === 'pronto' && <Conteudo quadro={carga.dados} emLista={emLista} />}
        </LayoutContent>
      }
    />
  );
}
