import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Tab, TabList} from '@astryxdesign/core/TabList';
import {Text} from '@astryxdesign/core/Text';
import {AvisoDesatualizado} from '../componentes/AvisoDesatualizado';
import {BarraFiltros, BotaoCsv} from '../componentes/BarraFiltros';
import {CabecalhoPagina} from '../componentes/CabecalhoPagina';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {FiltrosEditais} from '../componentes/FiltrosEditais';
import {OrdemCriterios} from '../componentes/OrdemCriterios';
import {type Ordenacao, exportarEditais, TabelaEditais} from '../componentes/TabelaEditais';
import {
  AcoesDeVisao,
  AvisoFiltroRecusado,
  CHAVES_DE_FILTRO,
  consultaDosFiltros,
  mesmoNome,
  mesmosFiltros,
  useVisoesSalvas,
} from '../componentes/VisoesSalvas';
import {trocarNaConsulta} from '../dados/consulta';
import type {Filtros} from '../dados/fonte';
import {useFonte} from '../dados/FonteContext';
import {DIAS_RETA_FINAL, ROTULOS_TRIAGEM, ehFiltroTriagem, ehFiltroVeredito} from '../dados/formatos';
import type {FiltroTriagem} from '../dados/tipos';
import {useAdiamentos} from '../dados/useAdiamentos';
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
// O nome da visão salva que foi aberta: só marca a aba dela (duas visões podem ter os mesmos
// filtros, e uma visão pode ter os de uma aba fixa). Não vai para a API nem para a consulta
// que uma visão guarda.
const VISAO_SALVA = 'visao_salva';
const SO_APRESENTACAO = ['visao', ORDENAR, SENTIDO, PAGINA, VISAO_SALVA];
// Mexer na linha ou na UF sai da visão aberta: o nome dela não fica para trás na URL.
const AO_FILTRAR_SAI = [VISAO_SALVA];

// O recorte da lista (o que as abas trocam); linha e UF são filtros à parte e ficam.
const CHAVES_RECORTE = ['encerra_em_dias', 'novos', 'veredito', 'triagem', 'nao_vamos', 'adiados'];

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
  // Os que têm "ver depois" valendo, estejam ou não fora da fila do Hoje.
  {valor: 'adiados', rotulo: 'Adiados', recorte: {adiados: ['true']}},
];
const OUTRO_RECORTE = 'outro';
// As abas das visões salvas vêm depois das fixas; o valor leva o prefixo para não colidir.
const SALVA = 'salva:';
const STATUS_FILTRO_RECUSADO = 422;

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

// A partir do template `table-filter`: abas de recorte (as fixas e as visões salvas), filtros e a tabela, com os estados de
// carregando, vazio e erro. Tudo vive na consulta da URL (#/editais?linha=redes&uf=SP), para
// o caminho de volta do edital trazer os filtros de volta.
export function Lista() {
  const fonte = useFonte();
  // Só valores do contrato da API: o resto da URL é ignorado (a API daria 422).
  const {consulta, setConsulta, linha, ufs, linhaEUfs} = useFiltrosDaUrl(AO_FILTRAR_SAI);
  const dias = lerDias(consulta.get('encerra_em_dias'));
  const novos = consulta.get('novos') === 'true';
  const vereditos = consulta.getAll('veredito').filter(ehFiltroVeredito);
  const triagens = consulta.getAll('triagem').filter(ehFiltroTriagem);
  const naoVamos = consulta.get('nao_vamos') === 'true';
  const adiados = consulta.get('adiados') === 'true';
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
  if (adiados) filtros.adiados = true;
  // Marcado agora como "Não vamos" some da tela, a menos que o recorte peça os descartados.
  const mostraDescartados = naoVamos || triagens.includes('nao_vamos');
  // Triar apaga o "ver depois" no servidor: a triagem gravada tira o selo "adiado até" daqui.
  const adiamentos = useAdiamentos();
  const triagem = useTriagem(adiamentos.esquecer);
  // Preferência, não filtro: não vai para a URL. Sem ela, a ordem padrão do servidor.
  const prioridade = usePrioridade();
  if (prioridade.ordem.length > 0) filtros.ordem = prioridade.ordem;
  // Valor inválido na URL não é recorte: a API não o recebe e a aba não deixa de ser marcada.
  const validados: Record<string, string[]> = {
    linha: linha === null ? [] : [linha],
    uf: ufs,
    encerra_em_dias: dias === null ? [] : [String(dias)],
    novos: novos ? ['true'] : [],
    veredito: vereditos,
    triagem: triagens,
    nao_vamos: naoVamos ? ['true'] : [],
    adiados: adiados ? ['true'] : [],
  };
  // Qual aba fica marcada, nesta ordem: a visão salva que foi aberta (o nome dela está na URL e
  // os filtros ainda são os dela); a aba fixa, quando a URL é exatamente o recorte dela, sem
  // linha nem UF; uma visão salva com exatamente os filtros da URL; a aba fixa do recorte. A
  // comparação com a visão é com a URL como veio: um filtro que saiu do contrato (e que a tela
  // ignora) ainda marca a visão, e o aviso abaixo diz que ela não vale mais.
  const visoes = useVisoesSalvas();
  const pedidos = consultaDosFiltros(consulta);
  const comOsFiltros = visoes.visoes.filter(v => mesmosFiltros(v.consulta, pedidos));
  const nomeAberto = consulta.get(VISAO_SALVA);
  const aberta =
    nomeAberto === null ? undefined : comOsFiltros.find(v => mesmoNome(v.nome, nomeAberto));
  const fixa = visaoDoRecorte(validados);
  const soRecorte = fixa !== OUTRO_RECORTE && linha === null && ufs.length === 0;
  const salvaAtiva = aberta ?? (soRecorte ? null : (comOsFiltros[0] ?? null));
  const visao = salvaAtiva === null ? fixa : `${SALVA}${salvaAtiva.nome}`;
  const aceitos = new URLSearchParams();
  for (const chave of CHAVES_DE_FILTRO)
    for (const valor of validados[chave] ?? []) aceitos.append(chave, valor);
  const temFiltroIgnorado = salvaAtiva !== null && !mesmosFiltros(pedidos, aceitos.toString());
  const recorte = [
    dias === null ? null : `Só os que encerram em até ${dias} dias`,
    novos ? 'só os novos' : null,
    vereditos.length === 0
      ? null
      : `aderência: ${vereditos.map(v => v.replace('sem_analise', 'sem análise')).join(', ')}`,
    triagens.length === 0 ? null : `triagem: ${triagens.map(rotuloFiltroTriagem).join(', ')}`,
    naoVamos ? 'com os que não vamos' : null,
    adiados ? 'só os adiados' : null,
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

  // Trocar de aba tira o recorte atual e põe o da aba; linha, UF e ordenação ficam. Com uma
  // visão salva aberta, a aba fixa sai da visão: linha e UF (que eram dela) saem também.
  const trocarRecorte = (novo: Record<string, string[]>, sairDaVisao = false) =>
    setConsulta(atual => {
      const nova = new URLSearchParams(atual);
      for (const chave of CHAVES_RECORTE) nova.delete(chave);
      for (const chave of sairDaVisao ? ['linha', 'uf'] : []) nova.delete(chave);
      nova.delete(PAGINA);
      nova.delete(VISAO_SALVA);
      for (const [chave, valores] of Object.entries(novo))
        for (const valor of valores) nova.append(chave, valor);
      return nova;
    });

  // Abrir uma visão salva põe os filtros dela no lugar dos atuais (linha e UF inclusive) e o
  // nome dela, para marcar a aba; a ordenação por coluna fica e a página volta à primeira.
  const abrirVisao = (guardada: string, nome?: string) =>
    setConsulta(atual => {
      const nova = new URLSearchParams(guardada);
      if (nome !== undefined) nova.set(VISAO_SALVA, nome);
      for (const chave of [ORDENAR, SENTIDO])
        for (const valor of atual.getAll(chave)) nova.append(chave, valor);
      return nova;
    });
  const trocarAba = (valor: string) => {
    const salva = visoes.visoes.find(v => `${SALVA}${v.nome}` === valor);
    if (salva !== undefined) abrirVisao(salva.consulta, salva.nome);
    else trocarRecorte(VISOES.find(v => v.valor === valor)?.recorte ?? {}, salvaAtiva !== null);
  };
  // A visão recém-salva fica aberta (marcada), mesmo com os filtros de uma aba fixa.
  const salvarEAbrir: typeof visoes.salvar = async (nome, guardada) => {
    const falha = await visoes.salvar(nome, guardada);
    if (falha === null) setConsulta(atual => trocarNaConsulta(atual, VISAO_SALVA, [nome]));
    return falha;
  };
  // "Mostrar todos" de um filtro recusado tira todos os filtros, não só o recorte.
  const semFiltros = () => abrirVisao('');
  const filtroRecusado =
    temFiltroIgnorado || (carga.estado === 'erro' && carga.status === STATUS_FILTRO_RECUSADO);

  // Sem perfil carregado não há veredito: a aba "Aptos" não aparece. Só se sabe disso com a
  // lista pronta; enquanto carrega a aba fica, para as outras não mudarem de lugar.
  const semPerfil = carga.estado === 'pronto' && carga.dados.perfil_exemplo;
  const abas = VISOES.filter(v => !v.soComPerfil || !semPerfil || visao === v.valor);

  return (
    <Layout
      header={
        <CabecalhoPagina
          titulo="Editais"
          subtitulo="As licitações abertas que o radar encontrou, para filtrar, triar e exportar."
          abas={
            <TabList value={visao} onChange={trocarAba}>
              {abas.map(v => (
                <Tab key={v.valor} value={v.valor} label={v.rotulo} />
              ))}
              {visoes.visoes.map(v => (
                <Tab key={`${SALVA}${v.nome}`} value={`${SALVA}${v.nome}`} label={v.nome} />
              ))}
            </TabList>
          }
        />
      }
      content={
        <LayoutContent padding={6}>
          <VStack gap={4}>
            {carga.estado === 'pronto' && (
              <AvisoDesatualizado atualizadoEm={carga.dados.atualizado_em} agora={agora} />
            )}
            {filtroRecusado && (
              <AvisoFiltroRecusado daVisao={salvaAtiva !== null} aoMostrarTodos={semFiltros} />
            )}
            {visao === OUTRO_RECORTE && recorte.length > 0 && (
              <HStack gap={3} vAlign="center" wrap="wrap">
                <Text color="secondary">{recorte.join(' · ')}</Text>
                <Button label="Mostrar todos" variant="secondary" onClick={() => trocarRecorte({})} />
              </HStack>
            )}
            <BarraFiltros
              acoes={
                <>
                  <AcoesDeVisao
                    uso={{...visoes, salvar: salvarEAbrir}}
                    consulta={aceitos.toString()}
                    ativa={salvaAtiva}
                  />
                  <BotaoCsv
                    isDisabled={visiveis.length === 0}
                    aoExportar={() =>
                      exportarEditais({editais: visiveis, triagem, ordenacao, agora, comAderencia})
                    }
                  />
                </>
              }>
              <FiltrosEditais {...linhaEUfs} />
              <OrdemCriterios ordem={prioridade.ordem} aoPorEmPrimeiro={prioridade.porEmPrimeiro} />
            </BarraFiltros>
            {carga.estado === 'carregando' && (
              <Carregando rotulo="Carregando editais" alturas={[48, 48, 48, 48]} />
            )}
            {carga.estado === 'erro' && !filtroRecusado && (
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
                  adiadoAte={adiamentos.de}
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
