import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Tab, TabList} from '@astryxdesign/core/TabList';
import {Heading, Text} from '@astryxdesign/core/Text';
import {AvisoDesatualizado} from '../componentes/AvisoDesatualizado';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {FiltrosEditais} from '../componentes/FiltrosEditais';
import {OrdemCriterios} from '../componentes/OrdemCriterios';
import {type Ordenacao, TabelaEditais} from '../componentes/TabelaEditais';
import type {Filtros} from '../dados/fonte';
import {useFonte} from '../dados/FonteContext';
import {DIAS_RETA_FINAL, ROTULOS_TRIAGEM, ehFiltroTriagem, ehFiltroVeredito} from '../dados/formatos';
import type {FiltroTriagem} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';
import {useFiltrosDaUrl} from '../dados/useFiltrosDaUrl';
import {usePrioridade} from '../dados/usePrioridade';
import {useTriagem} from '../dados/useTriagem';

// A ordenação por coluna é só apresentação (no navegador, sobre o carregado): não vai para a
// API nem recarrega a lista. `visao` é da tela antiga (cartões ou tabela) e é ignorado.
const ORDENAR = 'ordenar';
const SENTIDO = 'sentido';
// A página da tabela também: voltar do edital cai na mesma página.
const PAGINA = 'pagina';
const SO_APRESENTACAO = ['visao', ORDENAR, SENTIDO, PAGINA];

// O recorte da lista (o que as abas trocam); linha e UF são filtros à parte e ficam.
const CHAVES_RECORTE = ['encerra_em_dias', 'novos', 'veredito', 'triagem', 'nao_vamos'];

type Visao = {valor: string; rotulo: string; recorte: Record<string, string[]>; soComPerfil?: boolean};

// As abas: cada uma é um recorte pronto. Uma URL com outro recorte (a de um contador do
// "Hoje", por exemplo) não marca aba nenhuma e mostra o recorte em texto.
const VISOES: Visao[] = [
  {valor: 'abertos', rotulo: 'Abertos', recorte: {}},
  {valor: 'novos', rotulo: 'Novos', recorte: {novos: ['true']}},
  {
    valor: 'semana',
    rotulo: `Encerram em ${DIAS_RETA_FINAL} dias`,
    recorte: {encerra_em_dias: [String(DIAS_RETA_FINAL)]},
  },
  {valor: 'aptos', rotulo: 'Aptos', recorte: {veredito: ['apto']}, soComPerfil: true},
  {valor: 'descartados', rotulo: 'Descartados', recorte: {triagem: ['nao_vamos']}},
];
const OUTRO_RECORTE = 'outro';

const mesmosValores = (a: string[], b: string[]) =>
  a.length === b.length && a.every((valor, i) => valor === b[i]);

/** A aba do recorte em vigor (só os valores já validados); nenhuma bate: `OUTRO_RECORTE`. */
function visaoDoRecorte(recorte: Record<string, string[]>): string {
  const atual = VISOES.find(v =>
    CHAVES_RECORTE.every(chave => mesmosValores(recorte[chave] ?? [], v.recorte[chave] ?? [])),
  );
  return atual?.valor ?? OUTRO_RECORTE;
}

const rotuloFiltroTriagem = (t: FiltroTriagem) =>
  t === 'sem' ? 'sem triagem' : ROTULOS_TRIAGEM[t].toLowerCase();

// Inteiro de 0 a 365; qualquer outro valor é ignorado.
function lerDias(valor: string | null): number | null {
  if (valor === null || !/^\d+$/.test(valor)) return null;
  const dias = Number(valor);
  return dias <= 365 ? dias : null;
}

// A partir do template `table-filter`: abas de recorte, filtros e a tabela, com os estados de
// carregando, vazio e erro. Tudo vive na consulta da URL (#/editais?linha=redes&uf=SP), para
// o caminho de volta do edital trazer os filtros de volta.
export function Lista() {
  const fonte = useFonte();
  // Só valores do contrato da API: o resto da URL é ignorado (a API daria 422).
  const {consulta, setConsulta, linha, ufs, linhaEUfs} = useFiltrosDaUrl();
  const dias = lerDias(consulta.get('encerra_em_dias'));
  const novos = consulta.get('novos') === 'true';
  const vereditos = consulta.getAll('veredito').filter(ehFiltroVeredito);
  const triagens = consulta.getAll('triagem').filter(ehFiltroTriagem);
  const naoVamos = consulta.get('nao_vamos') === 'true';
  const coluna = consulta.get(ORDENAR);
  const ordenacao: Ordenacao =
    coluna === null ? null : {coluna, sentido: consulta.get(SENTIDO) === 'desc' ? 'desc' : 'asc'};
  const filtros: Filtros = {ufs};
  if (linha !== null) filtros.linha = linha;
  if (dias !== null) filtros.encerraEmDias = dias;
  if (novos) filtros.novos = true;
  if (vereditos.length > 0) filtros.vereditos = vereditos;
  if (triagens.length > 0) filtros.triagens = triagens;
  if (naoVamos) filtros.naoVamos = true;
  // Marcado agora como "Não vamos" some da tela, a menos que o recorte peça os descartados.
  const mostraDescartados = naoVamos || triagens.includes('nao_vamos');
  const triagem = useTriagem();
  // Preferência, não filtro: não vai para a URL. Sem ela, a ordem padrão do servidor.
  const prioridade = usePrioridade();
  if (prioridade.ordem.length > 0) filtros.ordem = prioridade.ordem;
  // Valor inválido na URL não é recorte: a API não o recebe e a aba não deixa de ser marcada.
  const visao = visaoDoRecorte({
    encerra_em_dias: dias === null ? [] : [String(dias)],
    novos: novos ? ['true'] : [],
    veredito: vereditos,
    triagem: triagens,
    nao_vamos: naoVamos ? ['true'] : [],
  });
  const recorte = [
    dias === null ? null : `Só os que encerram em até ${dias} dias`,
    novos ? 'só os novos' : null,
    vereditos.length === 0
      ? null
      : `aderência: ${vereditos.map(v => v.replace('sem_analise', 'sem análise')).join(', ')}`,
    triagens.length === 0 ? null : `triagem: ${triagens.map(rotuloFiltroTriagem).join(', ')}`,
    naoVamos ? 'com os que não vamos' : null,
  ].filter(parte => parte !== null);
  const texto = consulta.toString();
  const semApresentacao = new URLSearchParams(consulta);
  for (const chave of SO_APRESENTACAO) semApresentacao.delete(chave);
  // Trocar a ordem recarrega sem tirar a tabela da tela (`suave`); filtro novo, não.
  const {carga, atualizando, tentarDeNovo} = useCarga(
    () => fonte.listar(filtros),
    semApresentacao.toString(),
    prioridade.estado !== 'carregando',
    prioridade.ordem.join(','),
  );
  const agora = new Date();
  const comAderencia = carga.estado === 'pronto' && !carga.dados.perfil_exemplo;
  const visiveis =
    carga.estado === 'pronto'
      ? carga.dados.editais.filter(e => mostraDescartados || triagem.de(e)?.estado !== 'nao_vamos')
      : [];
  const sufixo = texto === '' ? '' : `?${texto}`;
  const hrefDe = (e: {id_publico: string}) => `/edital/${encodeURIComponent(e.id_publico)}${sufixo}`;

  // Página 1 não vai para a URL; número inválido vale 1 (a tabela ainda limita ao total).
  const paginaLida = Number(consulta.get(PAGINA) ?? '1');
  const pagina = Number.isInteger(paginaLida) && paginaLida >= 1 ? paginaLida : 1;
  const paginar = (nova: number) =>
    setConsulta(atual => {
      const proxima = new URLSearchParams(atual);
      if (nova <= 1) proxima.delete(PAGINA);
      else proxima.set(PAGINA, String(nova));
      return proxima;
    });

  // Ordem nova começa da primeira página.
  const ordenarPor = (o: Ordenacao) =>
    setConsulta(atual => {
      const nova = new URLSearchParams(atual);
      nova.delete(ORDENAR);
      nova.delete(SENTIDO);
      nova.delete(PAGINA);
      if (o !== null) {
        nova.set(ORDENAR, o.coluna);
        nova.set(SENTIDO, o.sentido);
      }
      return nova;
    });

  // Trocar de aba tira o recorte atual e põe o da aba; linha, UF e ordenação ficam.
  const trocarRecorte = (novo: Record<string, string[]>) =>
    setConsulta(atual => {
      const nova = new URLSearchParams(atual);
      for (const chave of CHAVES_RECORTE) nova.delete(chave);
      nova.delete(PAGINA);
      for (const [chave, valores] of Object.entries(novo))
        for (const valor of valores) nova.append(chave, valor);
      return nova;
    });

  // Sem perfil carregado não há veredito: a aba "Aptos" não aparece. Só se sabe disso com a
  // lista pronta; enquanto carrega a aba fica, para as outras não mudarem de lugar.
  const semPerfil = carga.estado === 'pronto' && carga.dados.perfil_exemplo;
  const abas = VISOES.filter(v => !v.soComPerfil || !semPerfil || visao === v.valor);

  return (
    <Layout
      header={
        <LayoutHeader padding={6}>
          <VStack gap={3}>
            <Heading level={1}>Editais</Heading>
            <TabList
              value={visao}
              onChange={valor => trocarRecorte(VISOES.find(v => v.valor === valor)?.recorte ?? {})}
              hasDivider>
              {abas.map(v => (
                <Tab key={v.valor} value={v.valor} label={v.rotulo} />
              ))}
            </TabList>
          </VStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={6}>
          <VStack gap={4}>
            {carga.estado === 'pronto' && (
              <AvisoDesatualizado atualizadoEm={carga.dados.atualizado_em} agora={agora} />
            )}
            {visao === OUTRO_RECORTE && recorte.length > 0 && (
              <HStack gap={3} vAlign="center" wrap="wrap">
                <Text type="supporting" color="secondary">
                  {recorte.join(' · ')}
                </Text>
                <Button label="Mostrar todos" variant="secondary" onClick={() => trocarRecorte({})} />
              </HStack>
            )}
            <HStack gap={3} vAlign="center" wrap="wrap">
              <FiltrosEditais {...linhaEUfs} />
              <OrdemCriterios ordem={prioridade.ordem} aoPorEmPrimeiro={prioridade.porEmPrimeiro} />
            </HStack>
            {carga.estado === 'carregando' && (
              <Carregando rotulo="Carregando editais" alturas={[48, 48, 48, 48]} />
            )}
            {carga.estado === 'erro' && (
              <ErroAoCarregar
                titulo="Não foi possível carregar os editais"
                descricao="Verifique a conexão e tente de novo."
                onTentarDeNovo={tentarDeNovo}
              />
            )}
            {carga.estado === 'pronto' &&
              (visiveis.length === 0 ? (
                <EmptyState
                  title="Nenhum edital com esses filtros"
                  description="Troque a aba, a linha de serviço ou as UFs para ver mais editais."
                />
              ) : (
                <TabelaEditais
                  editais={visiveis}
                  agora={agora}
                  hrefDe={hrefDe}
                  comAderencia={comAderencia}
                  triagem={triagem}
                  ordenacao={ordenacao}
                  aoOrdenar={ordenarPor}
                  atualizando={atualizando}
                  pagina={pagina}
                  aoPaginar={paginar}
                />
              ))}
          </VStack>
        </LayoutContent>
      }
    />
  );
}
