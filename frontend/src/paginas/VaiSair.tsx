import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {VStack} from '@astryxdesign/core/Stack';
import {proportional, Table, type TableColumn} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {ToggleButton} from '@astryxdesign/core/ToggleButton';
import {AbasProspeccao} from '../componentes/AbasProspeccao';
import {BarraFiltros, BotaoCsv, FiltroMeses} from '../componentes/BarraFiltros';
import {CabecalhoPagina} from '../componentes/CabecalhoPagina';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {FiltrosEditais} from '../componentes/FiltrosEditais';
import {baixarCsv} from '../dados/csv';
import {ROTULOS_MOTIVO_PCA, csvVaiSair, lugarPca, situacaoPca} from '../dados/csvVaiSair';
import {useFonte} from '../dados/FonteContext';
import {formatarDataHora, formatarMesAno, formatarValor, nomeLinha} from '../dados/formatos';
import type {ItemVaiSair} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';
import {useFiltrosDaUrl} from '../dados/useFiltrosDaUrl';

const PERIODOS = [3, 6, 12, 24] as const;
const PERIODO_PADRAO = 12;

function lerMeses(valor: string | null): number {
  const n = Number(valor);
  return PERIODOS.some(p => p === n) ? n : PERIODO_PADRAO;
}

// Pesos iguais aos pisos (em décimos), com sobra para órgão e objeto: mês, valor e situação
// ficam na largura deles e o texto ganha o resto. A primeira e a última coluna contam com o
// recuo da margem da página (24 px de cada lado).
const COLUNAS: TableColumn<ItemVaiSair>[] = [
  {
    key: 'data_desejada',
    header: 'Mês',
    width: proportional(9.6, {minWidth: 96}),
    renderCell: i => formatarMesAno(i.data_desejada),
  },
  {
    key: 'orgao_nome',
    header: 'Órgão',
    width: proportional(22, {minWidth: 200}),
    renderCell: i => (
      <VStack gap={0}>
        <Text>{i.orgao_nome}</Text>
        <Text type="supporting" color="secondary">
          {lugarPca(i)}
        </Text>
      </VStack>
    ),
  },
  {
    key: 'descricao',
    header: 'O que vai contratar',
    width: proportional(36, {minWidth: 240}),
    renderCell: i => (
      <VStack gap={0}>
        <Text>{i.descricao ?? i.classificacao ?? 'sem descrição no PCA'}</Text>
        <Text type="supporting" color="secondary">
          {[i.linhas.map(nomeLinha).join(', '), ROTULOS_MOTIVO_PCA[i.motivo]]
            .filter(p => p !== '')
            .join(' · ')}
        </Text>
      </VStack>
    ),
  },
  {
    key: 'valor_estimado',
    header: 'Valor',
    align: 'end',
    width: proportional(9.6, {minWidth: 96}),
    renderCell: i => (
      <Text type="inherit" textWrap="nowrap" hasTabularNumbers>
        {formatarValor(i.valor_estimado)}
      </Text>
    ),
  },
  {
    key: 'publicado',
    header: 'Situação',
    width: proportional(12.6, {minWidth: 126}),
    // "Possível edital" (casamento na dúvida) também leva ao edital: quem decide é a pessoa.
    renderCell: i =>
      i.edital_id === null || i.casamento === null ? (
        situacaoPca(i)
      ) : (
        <Link href={`/edital/${encodeURIComponent(i.edital_id)}`}>{situacaoPca(i)}</Link>
      ),
  },
];

// "Vai sair": o Plano de Contratações Anual (PCA) dos órgãos mostra o que eles querem contratar
// meses antes do edital. Tabela compacta por mês desejado; filtros na URL, como na Lista.
export function VaiSair() {
  const fonte = useFonte();
  const {consulta, mudar, linha, ufs, linhaEUfs} = useFiltrosDaUrl();
  const meses = lerMeses(consulta.get('meses'));
  const soPrevistos = consulta.get('previstos') === 'true';
  // Todos os filtros vão para a API (antes do corte): a chave carrega todos eles.
  const {carga, tentarDeNovo} = useCarga(
    () =>
      fonte.vaiSair({
        meses,
        ufs,
        ...(linha === null ? {} : {linha}),
        ...(soPrevistos ? {previstos: true} : {}),
      }),
    `${meses}|${ufs.join(',')}|${linha ?? ''}|${soPrevistos}`,
  );
  const itens = carga.estado === 'pronto' ? carga.dados.itens : [];

  return (
    <Layout
      header={
        <CabecalhoPagina
          titulo="Vai sair"
          subtitulo="O que os órgãos planejam contratar, pelo Plano de Contratações Anual publicado no PNCP."
          abas={<AbasProspeccao atual="/vai-sair" />}
        />
      }
      content={
        <LayoutContent padding={6}>
          <VStack gap={4}>
            <BarraFiltros
              acoes={
                <BotaoCsv
                  isDisabled={itens.length === 0}
                  aoExportar={() => baixarCsv(`vai-sair-${meses}-meses.csv`, csvVaiSair(itens))}
                />
              }>
              <FiltroMeses
                rotulo="Período"
                opcoes={PERIODOS}
                valor={meses}
                aoMudar={v => mudar('meses', v)}
              />
              <FiltrosEditais {...linhaEUfs} />
              <ToggleButton
                label="Só os que ainda não viraram edital"
                size="lg"
                isPressed={soPrevistos}
                onPressedChange={marcado => mudar('previstos', marcado ? ['true'] : [])}
              />
            </BarraFiltros>
            {carga.estado === 'carregando' && (
              <Carregando rotulo="Carregando o que vai sair" alturas={[48, 48, 48]} />
            )}
            {carga.estado === 'erro' && (
              <ErroAoCarregar
                titulo="Não foi possível carregar o que vai sair"
                descricao="Verifique a conexão e tente de novo."
                onTentarDeNovo={tentarDeNovo}
              />
            )}
            {carga.estado === 'pronto' && (
              <VStack gap={2}>
                <Text color="secondary">
                  {`${carga.dados.total} itens · PCA lido em ${formatarDataHora(carga.dados.lido_em)}`}
                </Text>
                {carga.dados.truncado && (
                  <Text>
                    {`Mostrando os ${itens.length} primeiros de ${carga.dados.total}, pela data desejada: ` +
                      'diminua o período ou filtre por linha e UF para ver o resto.'}
                  </Text>
                )}
                <Table
                  aria-label="Itens do PCA"
                  data={itens}
                  columns={COLUNAS}
                  idKey="id"
                  density="compact"
                  verticalAlign="top"
                  hasHover
                  emptyState={
                    <EmptyState
                      title="Nada previsto com esses filtros"
                      description="Aumente o período ou troque a linha e as UFs."
                      isCompact
                    />
                  }
                />
              </VStack>
            )}
          </VStack>
        </LayoutContent>
      }
    />
  );
}
