import * as stylex from '@stylexjs/stylex';
import {useSearchParams} from 'react-router';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Grid} from '@astryxdesign/core/Grid';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {Button} from '@astryxdesign/core/Button';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {spacingVars} from '@astryxdesign/core/theme/tokens.stylex';
import {ToggleButton} from '@astryxdesign/core/ToggleButton';
import {AvisoDesatualizado} from '../componentes/AvisoDesatualizado';
import {CartaoEdital} from '../componentes/CartaoEdital';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {FiltrosEditais} from '../componentes/FiltrosEditais';
import {PrioridadeCriterios} from '../componentes/PrioridadeCriterios';
import {type Ordenacao, TabelaEditais} from '../componentes/TabelaEditais';
import type {Filtros} from '../dados/fonte';
import {useFonte} from '../dados/FonteContext';
import {ROTULOS_TRIAGEM, ehFiltroTriagem, ehFiltroVeredito, ehLinha, ehUF} from '../dados/formatos';
import type {FiltroTriagem} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';
import {usePrioridade} from '../dados/usePrioridade';
import {useTriagem} from '../dados/useTriagem';

// Uma coluna no celular (390 px), mais colunas conforme a tela abre.
const COLUNAS = {minWidth: 280, max: 3} as const;

// Alvo de toque de 44 px no botão da tabela: --spacing-11 (2,75rem).
const estilos = stylex.create({alvo: {minHeight: spacingVars['--spacing-11']}});

// `?visao=tabela` mostra a tabela compacta; sem ela (o padrão), os cartões. É só apresentação:
// não vai para a API nem recarrega a lista.
const VISAO = 'visao';
// A ordenação por coluna da tabela também é só apresentação (no navegador, sobre o carregado).
const ORDENAR = 'ordenar';
const SENTIDO = 'sentido';
const SO_APRESENTACAO = [VISAO, ORDENAR, SENTIDO];

// "Mostrar todos" tira o recorte; o `nao_vamos` tem o próprio botão e fica.
const CHAVES_RECORTE = ['encerra_em_dias', 'novos', 'veredito', 'triagem'];

const rotuloFiltroTriagem = (t: FiltroTriagem) =>
  t === 'sem' ? 'sem triagem' : ROTULOS_TRIAGEM[t].toLowerCase();

// Inteiro de 0 a 365; qualquer outro valor é ignorado.
function lerDias(valor: string | null): number | null {
  if (valor === null || !/^\d+$/.test(valor)) return null;
  const dias = Number(valor);
  return dias <= 365 ? dias : null;
}

// A partir do template `library`: cabeçalho, filtros e grade de cartões, com
// os estados de carregando, vazio e erro. Os filtros vivem na consulta da URL
// (#/editais?linha=redes&uf=SP&uf=PR), para o "Voltar" do detalhe trazê-los de volta.
export function Lista() {
  const fonte = useFonte();
  const [consulta, setConsulta] = useSearchParams();
  // Só valores do contrato da API: o resto da URL é ignorado (a API daria 422).
  const pedida = consulta.get('linha');
  const linha = pedida !== null && ehLinha(pedida) ? pedida : null;
  const ufs = consulta.getAll('uf').filter(ehUF);
  const dias = lerDias(consulta.get('encerra_em_dias'));
  const novos = consulta.get('novos') === 'true';
  const vereditos = consulta.getAll('veredito').filter(ehFiltroVeredito);
  const triagens = consulta.getAll('triagem').filter(ehFiltroTriagem);
  const naoVamos = consulta.get('nao_vamos') === 'true';
  const emTabela = consulta.get(VISAO) === 'tabela';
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
  const recorte = [
    dias === null ? null : `Só os que encerram em até ${dias} dias`,
    novos ? 'só os novos' : null,
    vereditos.length === 0
      ? null
      : `aderência: ${vereditos.map(v => v.replace('sem_analise', 'sem análise')).join(', ')}`,
    triagens.length === 0 ? null : `triagem: ${triagens.map(rotuloFiltroTriagem).join(', ')}`,
  ].filter(parte => parte !== null);
  const texto = consulta.toString();
  const semVisao = new URLSearchParams(consulta);
  for (const chave of SO_APRESENTACAO) semVisao.delete(chave);
  // Trocar a prioridade recarrega sem tirar os cartões da tela (`suave`); filtro novo, não.
  const {carga, atualizando, tentarDeNovo} = useCarga(
    () => fonte.listar(filtros),
    semVisao.toString(),
    prioridade.estado !== 'carregando',
    prioridade.ordem.join(','),
  );
  const agora = new Date();
  const visiveis =
    carga.estado === 'pronto'
      ? carga.dados.editais.filter(e => mostraDescartados || triagem.de(e)?.estado !== 'nao_vamos')
      : [];
  const sufixo = texto === '' ? '' : `?${texto}`;
  const hrefDe = (e: {id_publico: string}) => `/edital/${encodeURIComponent(e.id_publico)}${sufixo}`;

  const mudar = (chave: string, valores: string[]) =>
    setConsulta(atual => {
      const nova = new URLSearchParams(atual);
      nova.delete(chave);
      for (const v of valores) nova.append(chave, v);
      return nova;
    });

  const ordenarPor = (o: Ordenacao) =>
    setConsulta(atual => {
      const nova = new URLSearchParams(atual);
      nova.delete(ORDENAR);
      nova.delete(SENTIDO);
      if (o !== null) {
        nova.set(ORDENAR, o.coluna);
        nova.set(SENTIDO, o.sentido);
      }
      return nova;
    });

  const mostrarTodos = () =>
    setConsulta(atual => {
      const nova = new URLSearchParams(atual);
      for (const chave of CHAVES_RECORTE) nova.delete(chave);
      return nova;
    });

  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={6}>
          <Heading level={1}>Editais abertos</Heading>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={6}>
          <VStack gap={6}>
            {carga.estado === 'pronto' && (
              <AvisoDesatualizado atualizadoEm={carga.dados.atualizado_em} agora={agora} />
            )}
            {recorte.length > 0 && (
              <HStack gap={3} align="center">
                <Text type="supporting" color="secondary">
                  {recorte.join(' · ')}
                </Text>
                <Button label="Mostrar todos" variant="secondary" onClick={mostrarTodos} />
              </HStack>
            )}
            <FiltrosEditais
              linha={linha}
              ufs={ufs}
              onLinha={l => mudar('linha', l === null ? [] : [l])}
              onUfs={u => mudar('uf', u)}
            />
            <HStack gap={2} wrap="wrap">
              <ToggleButton
                label="Ver em tabela"
                size="lg"
                xstyle={estilos.alvo}
                isPressed={emTabela}
                onPressedChange={marcado => mudar(VISAO, marcado ? ['tabela'] : [])}
              />
              <ToggleButton
                label="Mostrar os que não vamos"
                size="lg"
                isPressed={naoVamos}
                onPressedChange={marcado => mudar('nao_vamos', marcado ? ['true'] : [])}
              />
            </HStack>
            <PrioridadeCriterios
              ordem={prioridade.ordem}
              aoPorEmPrimeiro={prioridade.porEmPrimeiro}
            />
            {carga.estado === 'carregando' && (
              <Carregando rotulo="Carregando editais" alturas={[160, 160, 160]} />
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
                  title="Nenhum edital aberto com esses filtros"
                  description="Troque a linha de serviço ou as UFs para ver mais editais."
                />
              ) : emTabela ? (
                <TabelaEditais
                  editais={visiveis}
                  agora={agora}
                  hrefDe={hrefDe}
                  comAderencia={!carga.dados.perfil_exemplo}
                  triagem={triagem}
                  ordenacao={ordenacao}
                  aoOrdenar={ordenarPor}
                  atualizando={atualizando}
                />
              ) : (
                <Grid columns={COLUNAS} gap={4} aria-busy={atualizando}>
                  {visiveis.map(e => (
                    <CartaoEdital
                      key={e.id_publico}
                      edital={e}
                      agora={agora}
                      comAderencia={!carga.dados.perfil_exemplo}
                      triagem={triagem}
                      href={hrefDe(e)}
                    />
                  ))}
                </Grid>
              ))}
          </VStack>
        </LayoutContent>
      }
    />
  );
}
