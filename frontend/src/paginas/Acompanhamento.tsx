import {useState} from 'react';
import {useSearchParams} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {useMediaQuery} from '@astryxdesign/core/hooks';
import {Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {CabecalhoPagina} from '../componentes/CabecalhoPagina';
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

// "Não vamos" não é etapa: fica só o caminho para a lista. Sem número: a lista só conta os
// abertos e até o limite da API, e a frase prometeria um total que não é esse.
function Descartados() {
  return (
    <Text type="body" color="secondary">
      {'Os descartados ficam na '}
      <Link href={HREF_DESCARTADOS}>aba Descartados da lista de editais</Link>.
    </Text>
  );
}

type PropsConteudo = {
  quadro: Quadro;
  emLista: boolean;
  /** Um edital saiu de "Resultado" e o servidor confirmou: os prazos dele voltam a valer. */
  aoSairDoResultado: () => void;
};

function Conteudo({quadro, emLista, aoSairDoResultado}: PropsConteudo) {
  const agora = new Date();
  // Abaixo de 1024 px quatro colunas não cabem lado a lado. Sem `matchMedia` vale o desktop.
  const estreita = useMediaQuery('(max-width: 1023px)');
  const etapas = useEtapas();
  // A API só manda os prazos de quem ainda não tem resultado. Quem sai de "Resultado" (o
  // "Desfazer" ou a volta pelo menu) precisa dos prazos de novo: recarrega em silêncio.
  const mudar = useMudarEtapa({
    de: etapas.de,
    mudar: async (id, atual, mudanca) => {
      // A etapa que está na tela (a do último toque): o "Desfazer" passa a de antes dele.
      const saiDoResultado =
        etapas.de(id, atual)?.etapa === 'resultado' && mudanca?.etapa !== 'resultado';
      const resultado = await etapas.mudar(id, atual, mudanca);
      if (saiDoResultado && resultado === 'ok') aoSairDoResultado();
      return resultado;
    },
  });
  const atuais = etapasAtuais(quadro, etapas);
  // Resultado registrado nesta tela tira os prazos do edital da faixa na hora, sem esperar a
  // próxima carga; desfeito, eles voltam.
  const comResultado = new Set(
    atuais.find(etapa => etapa.chave === 'resultado')?.editais.map(cartao => cartao.id_publico),
  );
  const semana = quadro.semana.filter(prazo => !comResultado.has(prazo.id_publico));
  const aoMudar: Parameters<typeof QuadroEtapas>[0]['aoMudar'] = (cartao, mudanca) =>
    mudar(cartao.id_publico, cartao.acompanhamento, mudanca);

  if (atuais.every(etapa => etapa.editais.length === 0)) {
    return (
      // Com o quadro vazio, a frase dos descartados não aparece: ficaria solta sob o aviso.
      <EmptyState
        title="Nenhum edital em acompanhamento"
        description="Marque um edital como Avaliando ou Vamos participar para ele aparecer aqui."
        actions={<Button label="Ir para o Hoje" variant="primary" href="/" />}
      />
    );
  }
  return (
    <VStack gap={6}>
      <SemanaDePrazos prazos={semana} agora={agora} estreita={estreita} />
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
  // `recarga` muda quando um edital sai de "Resultado": recarrega com o quadro na tela.
  const [recarga, setRecarga] = useState(0);
  const {carga, tentarDeNovo} = useCarga(
    () => fonte.acompanhamento(),
    'acompanhamento',
    true,
    String(recarga),
  );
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
        <CabecalhoPagina
          titulo="Acompanhamento"
          subtitulo="Os editais que você marcou, da avaliação ao resultado."
          acoes={
            <SegmentedControl
              label="Visão"
              size="lg"
              value={emLista ? LISTA : QUADRO}
              onChange={trocarVisao}>
              <SegmentedControlItem value={QUADRO} label="Quadro" />
              <SegmentedControlItem value={LISTA} label="Lista" />
            </SegmentedControl>
          }
        />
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
          {carga.estado === 'pronto' && (
            <Conteudo
              quadro={carga.dados}
              emLista={emLista}
              aoSairDoResultado={() => setRecarga(n => n + 1)}
            />
          )}
        </LayoutContent>
      }
    />
  );
}
