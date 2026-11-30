import {useState} from 'react';
import {useLocation, useParams} from 'react-router';
import {ArrowLeft, ExternalLink} from 'lucide-react';
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {Link} from '@astryxdesign/core/Link';
import {MetadataList, MetadataListItem} from '@astryxdesign/core/MetadataList';
import {Section} from '@astryxdesign/core/Section';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextArea} from '@astryxdesign/core/TextArea';
import {rtlStyles} from '@astryxdesign/core/utils';
import {Aderencia} from '../componentes/Aderencia';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {HistoricoOrgao} from '../componentes/HistoricoOrgao';
import {MudancasEdital} from '../componentes/MudancasEdital';
import {PlanilhaEdital} from '../componentes/PlanilhaEdital';
import {PontosContestaveis} from '../componentes/PontosContestaveis';
import {PontuacaoAderencia} from '../componentes/PontuacaoAderencia';
import {PrecosReferencia} from '../componentes/PrecosReferencia';
import {PropostasLicitacao} from '../componentes/PropostasLicitacao';
import {SeloMercado} from '../componentes/SeloMercado';
import {TokensLinhas} from '../componentes/TokensLinhas';
import {TriagemEdital} from '../componentes/TriagemEdital';
import {useFonte} from '../dados/FonteContext';
import {
  formatarCnpj,
  formatarDataHora,
  formatarPrazo,
  localidadeComOrigem,
  NOMES_FONTE,
  idNaFonte,
  linkHttp,
  localidade,
  valorComOrigem,
} from '../dados/formatos';
import type {EditalDetalhe} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';
import {type ResultadoTriagem, useTriagem} from '../dados/useTriagem';

// A lista navega com o id num segmento só (a barra vira %2F); o roteador já
// devolve o parâmetro decodificado, com a barra de volta.
function useIdDoEdital(): string {
  return useParams().id ?? '';
}

function Voltar() {
  // A consulta (?linha=&uf=) veio da lista e volta com ela.
  const {search} = useLocation();
  return (
    <Link href={`/editais${search}`} color="secondary">
      <HStack gap={1} vAlign="center">
        <Icon icon={ArrowLeft} size="sm" color="inherit" xstyle={rtlStyles.mirror} />
        Voltar
      </HStack>
    </Link>
  );
}

function Cabecalho({edital}: {edital?: EditalDetalhe}) {
  // A API já manda nulo no lugar de "" ou link sem http(s); o front confere de novo.
  // O link de reserva por fonte já vem da API em `link_origem`.
  const destino = linkHttp(edital?.link_origem);
  return (
    <LayoutHeader hasDivider padding={4}>
      <VStack gap={3}>
        <VStack gap={0}>
          <Voltar />
          {edital && (
            <VStack gap={0}>
              <Heading level={1} maxLines={2}>
                {edital.orgao_nome}
              </Heading>
              <HStack gap={2} vAlign="center" wrap="wrap">
                <Text type="body">{formatarPrazo(
                    edital.data_encerramento_proposta,
                    new Date(),
                    edital.prazo_a_confirmar,
                  )}</Text>
                <Text type="body" color="secondary">
                  {localidade(edital.municipio, edital.uf)}
                </Text>
              </HStack>
            </VStack>
          )}
        </VStack>
        {destino !== null && (
          <HStack gap={2}>
            <Button
              label="Abrir no sistema de origem"
              variant="primary"
              href={destino}
              target="_blank"
              rel="noopener noreferrer"
              endContent={<Icon icon={ExternalLink} size="sm" />}
            />
          </HStack>
        )}
      </VStack>
    </LayoutHeader>
  );
}

// A análise carrega à parte: se ela falhar, os dados do edital continuam na tela.
function AderenciaDoEdital({id}: {id: string}) {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(() => fonte.analise(id), id);
  return <Aderencia carga={carga} onTentarDeNovo={tentarDeNovo} />;
}

// O histórico do órgão e os preços de referência também carregam à parte, pelo mesmo motivo.
// O histórico vai também para os preços: a régua de desconto dá o corte provável.
function HistoricoEPrecos({edital}: {edital: EditalDetalhe}) {
  const fonte = useFonte();
  const id = edital.id_publico;
  const historico = useCarga(() => fonte.historico(id), id);
  const precos = useCarga(() => fonte.precos(id), id);
  return (
    <>
      <Section>
        <HistoricoOrgao carga={historico.carga} onTentarDeNovo={historico.tentarDeNovo} />
      </Section>
      <Section>
        <PrecosReferencia
          carga={precos.carga}
          onTentarDeNovo={precos.tentarDeNovo}
          edital={edital}
          historico={historico.carga}
        />
      </Section>
    </>
  );
}

// E os pontos contestáveis (prazo de impugnação, teses do catálogo e minuta), idem.
function ContestaveisDoEdital({id}: {id: string}) {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(() => fonte.contestaveis(id), id);
  return <PontosContestaveis carga={carga} onTentarDeNovo={tentarDeNovo} />;
}

// Indicadores do município (SINISA): uma linha nos dados do edital, só quando há dado.
// Carregando, com erro ou sem indicador, a linha não aparece (não é informação do edital).
function MercadoDoEdital({id}: {id: string}) {
  const fonte = useFonte();
  const {carga} = useCarga(() => fonte.mercadoDoEdital(id), id);
  const dados = carga.estado === 'pronto' ? carga.dados : null;
  const municipio = dados?.municipio ?? null;
  if (municipio === null) return null;
  // O do órgão pode ser só a sede (companhia estadual): o valor diz de onde veio. O rótulo fica
  // curto porque a coluna dos rótulos acompanha o maior deles e, no celular, um rótulo longo
  // espreme os valores de todas as linhas.
  const origem = dados?.origem === 'edital' ? 'município do edital' : 'município do órgão';
  return (
    <MetadataListItem label="Mercado">
      <VStack gap={1}>
        <Text type="body">{`${municipio.municipio} (${origem})`}</Text>
        <SeloMercado municipio={municipio} />
      </VStack>
    </MetadataListItem>
  );
}

// O mesmo limite do back (o `htmlMaxLength` conta em UTF-16, então nunca passa dele).
const MAX_MOTIVO = 200;
const FALHA_MOTIVO: Partial<Record<ResultadoTriagem, string>> = {
  erro: 'Não foi possível salvar o motivo. Tente de novo.',
  limite: 'Muitas alterações seguidas. Espere alguns segundos e tente de novo.',
};

// Triagem do edital e, só em "Não vamos", o motivo opcional.
function TriagemDoDetalhe({edital}: {edital: EditalDetalhe}) {
  const triagem = useTriagem();
  const atual = triagem.de(edital);
  return (
    <VStack gap={3}>
      <Heading level={2}>Triagem</Heading>
      <TriagemEdital
        idPublico={edital.id_publico}
        triagem={atual}
        aoMudar={(estado, m) => triagem.mudar(edital, estado, m)}
      />
      {atual?.estado === 'nao_vamos' && (
        <MotivoNaoVamos
          motivoAtual={atual.motivo}
          salvar={texto => triagem.mudar(edital, 'nao_vamos', texto)}
        />
      )}
    </VStack>
  );
}

type PropsMotivo = {
  motivoAtual: string | null;
  salvar: (texto: string | null) => Promise<ResultadoTriagem>;
};

// Desmonta quando o estado sai de "Não vamos": ao voltar, o campo começa do motivo
// gravado, sem o texto de antes. Uma falha ao salvar mantém o estado e o texto digitado.
function MotivoNaoVamos({motivoAtual, salvar}: PropsMotivo) {
  const [motivo, setMotivo] = useState(motivoAtual ?? '');
  const [falha, setFalha] = useState<string | null>(null);
  const aoSalvar = async () => {
    const texto = motivo.trim();
    const resultado = await salvar(texto === '' ? null : texto);
    setFalha(FALHA_MOTIVO[resultado] ?? null);
  };
  return (
    <VStack gap={2}>
      {motivoAtual !== null && <Text type="body">{`Motivo: ${motivoAtual}`}</Text>}
      <TextArea
        label="Motivo (opcional)"
        value={motivo}
        onChange={setMotivo}
        maxLength={MAX_MOTIVO}
        htmlMaxLength={MAX_MOTIVO}
        rows={2}
        width="100%"
        status={falha === null ? undefined : {type: 'error', message: falha}}
      />
      <HStack gap={2}>
        <Button
          label="Salvar motivo"
          variant="secondary"
          size="lg"
          onClick={() => void aoSalvar()}
        />
      </HStack>
    </VStack>
  );
}

function Conteudo({edital}: {edital: EditalDetalhe}) {
  return (
    <VStack gap={4}>
      <Section>
        <TriagemDoDetalhe edital={edital} />
      </Section>
      <Section>
        <VStack gap={2}>
          <Heading level={2}>Objeto</Heading>
          <Text type="body">{edital.objeto}</Text>
        </VStack>
      </Section>
      <Section>
        <VStack gap={2}>
          <Heading level={2}>Dados do edital</Heading>
          <MetadataList>
            <MetadataListItem label="Órgão">{edital.orgao_nome}</MetadataListItem>
            <MetadataListItem label="CNPJ do órgão">{formatarCnpj(edital.orgao_cnpj)}</MetadataListItem>
            <MetadataListItem label="Município/UF">{localidadeComOrigem(edital)}</MetadataListItem>
            <MercadoDoEdital id={edital.id_publico} />
            <MetadataListItem label="Modalidade">{edital.modalidade_nome}</MetadataListItem>
            <MetadataListItem label="Situação">{edital.situacao_nome}</MetadataListItem>
            <MetadataListItem label="Valor estimado">{valorComOrigem(edital)}</MetadataListItem>
            <MetadataListItem label="Publicação">{formatarDataHora(edital.data_publicacao)}</MetadataListItem>
            <MetadataListItem label="Abertura das propostas">
              {formatarDataHora(edital.data_abertura_proposta)}
            </MetadataListItem>
            <MetadataListItem label="Encerramento das propostas">
              {formatarDataHora(edital.data_encerramento_proposta)}
            </MetadataListItem>
            <MetadataListItem label="Linhas de serviço">
              <TokensLinhas linhas={edital.linhas} />
            </MetadataListItem>
            <MetadataListItem label="Fonte">{NOMES_FONTE[edital.fonte]}</MetadataListItem>
            <MetadataListItem label="Identificador na fonte">
              {idNaFonte(edital.id_publico)}
            </MetadataListItem>
          </MetadataList>
        </VStack>
      </Section>
      {edital.aderencia && (
        <Section>
          <PontuacaoAderencia aderencia={edital.aderencia} />
        </Section>
      )}
      <Section>
        <MudancasEdital mudancas={edital.mudancas} />
      </Section>
      <Section>
        <AderenciaDoEdital id={edital.id_publico} />
      </Section>
      <Section>
        <ContestaveisDoEdital id={edital.id_publico} />
      </Section>
      <HistoricoEPrecos edital={edital} />
      <Section>
        <PlanilhaEdital id={edital.id_publico} />
      </Section>
      <PropostasLicitacao propostas={edital.proponentes} />
    </VStack>
  );
}

// A partir do template `detail-page`: cabeçalho com "Voltar", título,
// metadados e a ação principal; seções empilhadas numa coluna (a coluna
// lateral do template ficou de fora: o detalhe cabe numa coluna só).
export function Detalhe() {
  const fonte = useFonte();
  const id = useIdDoEdital();
  const {carga, tentarDeNovo} = useCarga(() => fonte.obter(id), id);
  const edital = carga.estado === 'pronto' ? (carga.dados ?? undefined) : undefined;

  return (
    <Layout
      contentWidth={1000}
      defaultHasDividers
      header={<Cabecalho edital={edital} />}
      content={
        <LayoutContent padding={4}>
          {carga.estado === 'carregando' && (
            <Carregando rotulo="Carregando edital" alturas={[120, 320]} />
          )}
          {carga.estado === 'erro' && (
            <ErroAoCarregar titulo="Não foi possível carregar o edital" onTentarDeNovo={tentarDeNovo} />
          )}
          {carga.estado === 'pronto' &&
            (edital ? (
              <Conteudo edital={edital} />
            ) : (
              <EmptyState
                title="Edital não encontrado"
                description="Ele pode ter saído do PNCP ou o endereço está incompleto."
              />
            ))}
        </LayoutContent>
      }
    />
  );
}
