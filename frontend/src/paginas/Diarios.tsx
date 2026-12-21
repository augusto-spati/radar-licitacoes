import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {VStack} from '@astryxdesign/core/Stack';
import {proportional, Table} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {AbasProspeccao} from '../componentes/AbasProspeccao';
import {CabecalhoPagina} from '../componentes/CabecalhoPagina';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {useFonte} from '../dados/FonteContext';
import {LINHAS, ehLinha} from '../dados/formatos';
import type {AvisoDiario, AvisosDiario, TipoAvisoDiario} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';

/** Janela da página: avisos com diário dos últimos 30 dias. */
export const DIAS_DIARIOS = 30;
const SITE_QUERIDO_DIARIO = 'https://queridodiario.ok.org.br';

const TIPOS: Record<TipoAvisoDiario, string> = {
  aviso_licitacao: 'Aviso de licitação',
  extrato_contrato: 'Extrato de contrato ou ata',
  homologacao: 'Homologação ou adjudicação',
  dispensa: 'Dispensa ou inexigibilidade',
  ratificacao: 'Ratificação',
};

// Data sem hora da API ("2026-11-19") lida como texto: como instante ela cairia no dia anterior
// no fuso de Brasília.
const dataCurta = (iso: string | null): string =>
  iso === null ? '—' : iso.split('-').reverse().join('/');

function Ato({aviso}: {aviso: AvisoDiario}) {
  const modalidade = [aviso.modalidade, aviso.numero_modalidade].filter(Boolean).join(' ');
  const detalhes = [modalidade, aviso.processo && `processo ${aviso.processo}`]
    .filter(Boolean)
    .join(' · ');
  return (
    <VStack gap={1}>
      <Text type="body">{TIPOS[aviso.tipo]}</Text>
      {detalhes !== '' && (
        <Text type="supporting" color="secondary">
          {detalhes}
        </Text>
      )}
    </VStack>
  );
}

function Objeto({aviso}: {aviso: AvisoDiario}) {
  const linha = ehLinha(aviso.linha) ? LINHAS[aviso.linha] : aviso.linha;
  return (
    <VStack gap={1}>
      {/* Do diário não sai texto: o objeto é o do edital casado (PNCP ou portal da fonte). */}
      <Text type="body" color={aviso.edital_objeto === null ? 'secondary' : undefined}>
        {aviso.edital_objeto ?? 'Objeto: ver no diário'}
      </Text>
      <Text type="supporting" color="secondary">
        {`${linha}: “${aviso.termo}”`}
      </Text>
    </VStack>
  );
}

function Links({aviso}: {aviso: AvisoDiario}) {
  return (
    <VStack gap={1}>
      {aviso.url_diario !== null && (
        <Link href={aviso.url_diario} isExternalLink newTabLabel="(abre em nova aba)">
          Diário
        </Link>
      )}
      {aviso.edital_id_publico !== null && (
        <Link href={`/edital/${encodeURIComponent(aviso.edital_id_publico)}`}>Edital</Link>
      )}
    </VStack>
  );
}

// Pesos iguais aos pisos (em décimos), com sobra para o texto; datas e links na largura deles.
// A primeira e a última coluna contam com o recuo da margem da página (24 px de cada lado).
const COLUNAS = [
  {
    key: 'data',
    header: 'Diário',
    width: proportional(10.6, {minWidth: 106}),
    renderCell: (a: AvisoDiario) => dataCurta(a.data_diario),
  },
  {
    key: 'local',
    header: 'Município e órgão',
    width: proportional(20, {minWidth: 180}),
    renderCell: (a: AvisoDiario) => `${a.municipio}/${a.uf} · ${a.orgao}`,
  },
  {
    key: 'ato',
    header: 'Ato',
    width: proportional(20, {minWidth: 180}),
    renderCell: (a: AvisoDiario) => <Ato aviso={a} />,
  },
  {
    key: 'trecho',
    header: 'Objeto',
    width: proportional(30, {minWidth: 240}),
    renderCell: (a: AvisoDiario) => <Objeto aviso={a} />,
  },
  {
    key: 'sessao',
    header: 'Sessão',
    width: proportional(9, {minWidth: 90}),
    renderCell: (a: AvisoDiario) => dataCurta(a.data_sessao),
  },
  {
    key: 'links',
    header: 'Links',
    width: proportional(8.6, {minWidth: 86}),
    renderCell: (a: AvisoDiario) => <Links aviso={a} />,
  },
];

function Conteudo({dados}: {dados: AvisosDiario}) {
  return (
    <VStack gap={4}>
      <Text color="secondary">
        Não são editais: confira no diário (o texto dele não é reproduzido aqui). Quando o mesmo
        ato já está no radar, o link leva ao edital.
      </Text>
      <Table
        aria-label="Avisos dos diários"
        data={dados.avisos}
        columns={COLUNAS}
        idKey="id"
        density="compact"
        verticalAlign="top"
        emptyState={
          <EmptyState
            title="Nenhum aviso nos diários"
            description={`Nada encontrado nos últimos ${dados.dias} dias.`}
            isCompact
          />
        }
      />
      {dados.cortada && (
        <Text color="secondary">
          {`Mostrando os ${dados.avisos.length} mais recentes: há mais avisos no período.`}
        </Text>
      )}
      <Text color="secondary">
        {`${dados.atribuicao} (`}
        <Link href={dados.licenca_url} isExternalLink newTabLabel="(abre em nova aba)">
          termos da licença
        </Link>
        {'), '}
        <Link href={SITE_QUERIDO_DIARIO} isExternalLink newTabLabel="(abre em nova aba)">
          queridodiario.ok.org.br
        </Link>
        {`. ${dados.nota}`}
      </Text>
    </VStack>
  );
}

// Avisos dos diários oficiais (Querido Diário): tabela compacta, link para o diário e, quando
// casou, para o edital do mesmo ato.
export function Diarios() {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(
    () => fonte.avisosDiario(DIAS_DIARIOS),
    `diarios-${DIAS_DIARIOS}`,
  );
  return (
    <Layout
      header={
        <CabecalhoPagina
          titulo="Diários oficiais"
          subtitulo={`Avisos de contratação publicados nos diários oficiais municipais nos últimos ${DIAS_DIARIOS} dias.`}
          abas={<AbasProspeccao atual="/diarios" />}
        />
      }
      content={
        <LayoutContent padding={6}>
          {carga.estado === 'carregando' && (
            <Carregando rotulo="Carregando os avisos dos diários" alturas={[48, 160]} />
          )}
          {carga.estado === 'erro' && (
            <ErroAoCarregar
              titulo="Não foi possível carregar os avisos"
              descricao="Verifique a conexão e tente de novo."
              onTentarDeNovo={tentarDeNovo}
            />
          )}
          {carga.estado === 'pronto' && <Conteudo dados={carga.dados} />}
        </LayoutContent>
      }
    />
  );
}
