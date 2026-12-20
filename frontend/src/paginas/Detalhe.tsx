import {useState} from 'react';
import {useLocation, useParams, useSearchParams} from 'react-router';
import {CalendarPlus, ExternalLink} from 'lucide-react';
import {BreadcrumbItem, Breadcrumbs} from '@astryxdesign/core/Breadcrumbs';
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {useMediaQuery} from '@astryxdesign/core/hooks';
import {Icon} from '@astryxdesign/core/Icon';
import {Layout, LayoutContent, LayoutHeader, LayoutPanel} from '@astryxdesign/core/Layout';
import {MetadataList, MetadataListItem} from '@astryxdesign/core/MetadataList';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Tab, TabList} from '@astryxdesign/core/TabList';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextArea} from '@astryxdesign/core/TextArea';
import {useToast} from '@astryxdesign/core/Toast';
import {Aderencia, useContestacoesNovas} from '../componentes/Aderencia';
import {AnotacoesEdital} from '../componentes/AnotacoesEdital';
import {ChecklistEdital} from '../componentes/ChecklistEdital';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {EtapaDoEdital, useMudarEtapa} from '../componentes/EtapaDoEdital';
import {FatosEdital} from '../componentes/FatosEdital';
import {HistoricoOrgao} from '../componentes/HistoricoOrgao';
import {MudancasEdital} from '../componentes/MudancasEdital';
import {PlanilhaEdital} from '../componentes/PlanilhaEdital';
import {PontosContestaveis} from '../componentes/PontosContestaveis';
import {PontuacaoAderencia} from '../componentes/PontuacaoAderencia';
import {PrecosReferencia} from '../componentes/PrecosReferencia';
import {PropostasLicitacao} from '../componentes/PropostasLicitacao';
import {SeloAderencia} from '../componentes/SeloAderencia';
import {SeloFonte} from '../componentes/SeloFonte';
import {SeloMercado} from '../componentes/SeloMercado';
import {TokensLinhas} from '../componentes/TokensLinhas';
import {bloqueioPorEtapa, TriagemEdital} from '../componentes/TriagemEdital';
import {useMudarAdiamento, VerDepois} from '../componentes/VerDepois';
import {baixarArquivo} from '../dados/csv';
import {useFonte} from '../dados/FonteContext';
import {
  corteProvavel,
  formatarCnpj,
  formatarDataHora,
  localidadeComOrigem,
  NOMES_FONTE,
  idNaFonte,
  linkHttp,
  localidadeDoEdital,
  textoDoPrazo,
  valorComOrigem,
} from '../dados/formatos';
import type {Analise, EditalDetalhe, Historico, PrazoProcesso} from '../dados/tipos';
import {useAdiamentos} from '../dados/useAdiamentos';
import {type Carga, useCarga} from '../dados/useCarga';
import {useEtapas} from '../dados/useEtapas';
import {type ResultadoTriagem, type UsoTriagem, useTriagem} from '../dados/useTriagem';

// A lista navega com o id num segmento só (a barra vira %2F); o roteador já
// devolve o parâmetro decodificado, com a barra de volta.
function useIdDoEdital(): string {
  return useParams().id ?? '';
}

// As abas do edital; a escolhida vai na consulta (`?aba=planilha`) para o link ser compartilhável.
const ABAS = [
  {valor: 'analise', rotulo: 'Análise'},
  {valor: 'precos', rotulo: 'Preços e concorrência'},
  {valor: 'planilha', rotulo: 'Planilha'},
  {valor: 'impugnacao', rotulo: 'Impugnação'},
  {valor: 'checklist', rotulo: 'Checklist'},
] as const;
type Aba = (typeof ABAS)[number]['valor'];
const ABA = 'aba';
const ehAba = (valor: string | null): valor is Aba => ABAS.some(a => a.valor === valor);

/** Caminho de volta: a lista com a consulta de onde o edital foi aberto, sem a aba. */
function useHrefDaLista(): string {
  const {search} = useLocation();
  const consulta = new URLSearchParams(search);
  consulta.delete(ABA);
  const texto = consulta.toString();
  return `/editais${texto === '' ? '' : `?${texto}`}`;
}

function Cabecalho({edital}: {edital?: EditalDetalhe}) {
  const hrefLista = useHrefDaLista();
  // A API já manda nulo no lugar de "" ou link sem http(s); o front confere de novo.
  // O link de reserva por fonte já vem da API em `link_origem`.
  const destino = linkHttp(edital?.link_origem);
  return (
    <LayoutHeader padding={6}>
      <VStack gap={3}>
        <Breadcrumbs label="Caminho" variant="supporting">
          <BreadcrumbItem href={hrefLista}>Editais</BreadcrumbItem>
          <BreadcrumbItem isCurrent>{edital?.orgao_nome ?? 'Edital'}</BreadcrumbItem>
        </Breadcrumbs>
        {edital && (
          <HStack gap={4} vAlign="start" wrap="wrap">
            <VStack gap={2}>
              <Heading level={1} maxLines={2}>
                {edital.objeto}
              </Heading>
              <HStack gap={2} vAlign="center" wrap="wrap">
                <Text type="body" color="secondary">
                  {`${localidadeDoEdital(edital)} · ${edital.modalidade_nome}`}
                </Text>
                <SeloFonte fonte={edital.fonte} />
                {edital.veredito !== null && (
                  <SeloAderencia veredito={edital.veredito} motivo={edital.motivo_verificar} />
                )}
                {edital.linhas.length > 0 && <TokensLinhas linhas={edital.linhas} />}
              </HStack>
            </VStack>
            {destino !== null && (
              <Button
                label="Abrir no sistema de origem"
                variant="secondary"
                href={destino}
                target="_blank"
                rel="noopener noreferrer"
                endContent={<Icon icon={ExternalLink} size="sm" />}
              />
            )}
          </HStack>
        )}
      </VStack>
    </LayoutHeader>
  );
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

type PropsTriagem = {
  edital: EditalDetalhe;
  triagem: UsoTriagem;
  /** A etapa gravada (com ela a API recusa mudar a triagem); `null` sem etapa. */
  etapa: string | null;
};

// Triagem do edital e, só em "Não vamos", o motivo opcional.
function TriagemDoDetalhe({edital, triagem, etapa}: PropsTriagem) {
  const atual = triagem.de(edital);
  return (
    <VStack gap={3}>
      <Heading level={2}>Triagem</Heading>
      <TriagemEdital
        idPublico={edital.id_publico}
        triagem={atual}
        aoMudar={(estado, m) => triagem.mudar(edital, estado, m)}
        bloqueio={bloqueioPorEtapa(etapa)}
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

const TIPOS_DE_PRAZO: Record<PrazoProcesso['tipo'], string> = {
  esclarecimento: 'Pedidos de esclarecimento',
  impugnacao: 'Impugnação',
  visita_tecnica: 'Visita técnica',
  sessao: 'Sessão pública',
};

// "Pôr na agenda": o `.ics` com os prazos do edital, buscado com a sessão e baixado aqui.
function PorNaAgenda({id}: {id: string}) {
  const fonte = useFonte();
  const mostrar = useToast();
  const baixar = () =>
    fonte.agendaDoEdital(id).then(
      arquivo => baixarArquivo(`prazos-${idNaFonte(id).replace(/[^\w-]+/g, '-')}.ics`, arquivo),
      () =>
        void mostrar({
          type: 'error',
          body: 'Não foi possível baixar a agenda. Tente de novo.',
          uniqueID: `agenda-${id}`,
        }),
    );
  return (
    <HStack gap={2}>
      <Button
        label="Pôr na agenda"
        variant="secondary"
        size="lg"
        icon={<Icon icon={CalendarPlus} />}
        tooltip="Baixa os prazos deste edital num arquivo de calendário (.ics)"
        clickAction={baixar}
      />
    </HStack>
  );
}

// Prazos do processo lidos pela IA e o encerramento das propostas, que vem da fonte.
function Prazos({edital, analise}: {edital: EditalDetalhe; analise: Carga<Analise | null>}) {
  const lidos = analise.estado === 'pronto' && analise.dados !== null ? analise.dados.prazos_processo : [];
  return (
    <VStack gap={2}>
      <Heading level={2}>Prazos</Heading>
      <MetadataList>
        <MetadataListItem label="Publicação">{formatarDataHora(edital.data_publicacao)}</MetadataListItem>
        {lidos.map((prazo, i) => (
          <MetadataListItem key={i} label={TIPOS_DE_PRAZO[prazo.tipo]}>
            {textoDoPrazo(prazo)}
          </MetadataListItem>
        ))}
        <MetadataListItem label="Abertura das propostas">
          {formatarDataHora(edital.data_abertura_proposta)}
        </MetadataListItem>
        <MetadataListItem label="Encerramento das propostas">
          {formatarDataHora(edital.data_encerramento_proposta)}
        </MetadataListItem>
      </MetadataList>
      <PorNaAgenda id={edital.id_publico} />
    </VStack>
  );
}

function DadosDoEdital({edital}: {edital: EditalDetalhe}) {
  return (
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
        <MetadataListItem label="Fonte">{NOMES_FONTE[edital.fonte]}</MetadataListItem>
        <MetadataListItem label="Identificador na fonte">
          {idNaFonte(edital.id_publico)}
        </MetadataListItem>
      </MetadataList>
    </VStack>
  );
}

// Preços de referência e pontos contestáveis carregam à parte, só quando a aba é aberta:
// se um falhar, o resto do edital continua na tela.
function PrecosDoEdital({edital, historico}: {edital: EditalDetalhe; historico: ReturnType<typeof useCarga<Historico | null>>}) {
  const fonte = useFonte();
  const id = edital.id_publico;
  const precos = useCarga(() => fonte.precos(id), id);
  return (
    <VStack gap={6}>
      <HistoricoOrgao carga={historico.carga} onTentarDeNovo={historico.tentarDeNovo} />
      <PrecosReferencia
        carga={precos.carga}
        onTentarDeNovo={precos.tentarDeNovo}
        edital={edital}
        historico={historico.carga}
      />
      <PropostasLicitacao propostas={edital.proponentes} />
    </VStack>
  );
}

function ContestaveisDoEdital({id}: {id: string}) {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(() => fonte.contestaveis(id), id);
  return <PontosContestaveis carga={carga} onTentarDeNovo={tentarDeNovo} />;
}

function Conteudo({edital}: {edital: EditalDetalhe}) {
  const fonte = useFonte();
  const id = edital.id_publico;
  const [consulta, setConsulta] = useSearchParams();
  const pedida = consulta.get(ABA);
  const aba: Aba = ehAba(pedida) ? pedida : 'analise';
  const trocarAba = (valor: string) =>
    setConsulta(
      atual => {
        const nova = new URLSearchParams(atual);
        if (valor === 'analise') nova.delete(ABA);
        else nova.set(ABA, valor);
        return nova;
      },
      {replace: true},
    );
  // A análise e o histórico servem ao topo (prazos e corte provável) e às abas: carregam
  // uma vez aqui. Se falharem, os dados do edital continuam na tela.
  const analise = useCarga(() => fonte.analise(id), id);
  const historico = useCarga(() => fonte.historico(id), id);
  // "Está errado" feito agora: junto da análise, para não sumir ao trocar de aba e voltar.
  const contestacoesNovas = useContestacoesNovas();
  const reguas = historico.carga.estado === 'pronto' ? (historico.carga.dados?.reguas ?? []) : [];
  // Abaixo de 1024 px não há coluna lateral: a triagem sobe para antes das abas (decidir não
  // pode exigir rolar a análise inteira) e os prazos e os dados descem para o fim. O estado
  // da triagem mora aqui, para não se perder quando a tela cruza esse limite.
  const estreita = useMediaQuery('(max-width: 1023px)');
  // "Ver depois" é só para quem ainda não foi triado (a API recusa com 409 e triar o apaga:
  // a triagem gravada avisa aqui, para o "Adiado até" não voltar se ela for desfeita).
  const adiamentos = useAdiamentos();
  const triagem = useTriagem(adiamentos.esquecer);
  // A etapa vem depois de "Vamos participar"; enquanto houver uma gravada, a triagem não muda.
  const etapas = useEtapas();
  const mudarEtapa = useMudarEtapa(etapas);
  const etapa = etapas.de(id, edital.acompanhamento ?? null);
  // Sem aviso de sucesso: o controle fica na tela, com "Adiado até" e "Desfazer".
  const mudarAdiamento = useMudarAdiamento(adiamentos, false);
  const triagemAtual = triagem.de(edital);
  const decisao = (
    <VStack gap={6}>
      <VStack gap={3}>
        <TriagemDoDetalhe edital={edital} triagem={triagem} etapa={etapa?.etapa ?? null} />
        {triagemAtual === null && (
          <VerDepois
            edital={edital}
            adiadoAte={adiamentos.de(edital)}
            agora={new Date()}
            aoMudar={ate => mudarAdiamento(edital, ate)}
          />
        )}
      </VStack>
      {triagemAtual?.estado === 'participar' && (
        <EtapaDoEdital atual={etapa} aoMudar={mudanca => mudarEtapa(id, etapa, mudanca)} />
      )}
    </VStack>
  );
  // As anotações ficam na coluna lateral; na tela estreita descem para depois das abas, para
  // não empurrar a análise para longe.
  const anotacoes = <AnotacoesEdital id={id} />;
  const prazosEDados = (
    <VStack gap={6}>
      <Prazos edital={edital} analise={analise.carga} />
      <DadosDoEdital edital={edital} />
    </VStack>
  );
  const principal = (
    <VStack gap={4}>
      <FatosEdital
        edital={edital}
        agora={new Date()}
        corte={corteProvavel(edital.valor_estimado, edital.linhas, reguas)}
      />
      {estreita && decisao}
      {edital.mudancas.length > 0 && <MudancasEdital mudancas={edital.mudancas} />}
      <TabList value={aba} onChange={trocarAba} hasDivider>
        {ABAS.map(a => (
          <Tab key={a.valor} value={a.valor} label={a.rotulo} />
        ))}
      </TabList>
      {aba === 'analise' && (
        <VStack gap={6}>
          <Aderencia
            id={id}
            carga={analise.carga}
            onTentarDeNovo={analise.tentarDeNovo}
            novas={contestacoesNovas}
          />
          {edital.aderencia && <PontuacaoAderencia aderencia={edital.aderencia} />}
          <VStack gap={2}>
            <Heading level={2}>Objeto</Heading>
            <Text type="body">{edital.objeto}</Text>
          </VStack>
        </VStack>
      )}
      {aba === 'precos' && <PrecosDoEdital edital={edital} historico={historico} />}
      {aba === 'planilha' && <PlanilhaEdital id={id} />}
      {aba === 'impugnacao' && <ContestaveisDoEdital id={id} />}
      {aba === 'checklist' && <ChecklistEdital id={id} />}
      {estreita && anotacoes}
      {estreita && prazosEDados}
    </VStack>
  );
  return (
    <Layout
      height="auto"
      content={<LayoutContent padding={6}>{principal}</LayoutContent>}
      end={
        estreita ? undefined : (
          <LayoutPanel label="Decisão, prazos e dados" width={380} hasDivider padding={6}>
            <VStack gap={6}>
              {decisao}
              {anotacoes}
              {prazosEDados}
            </VStack>
          </LayoutPanel>
        )
      }
    />
  );
}

// A partir do template `work-item-detail`: trilha de volta, o objeto como título, a faixa de
// fatos, as abas (análise, preços e concorrência, planilha, impugnação, checklist) e, ao lado,
// a decisão (triagem, "ver depois" e etapa), as anotações, os prazos (com "pôr na agenda") e os
// dados do edital.
export function Detalhe() {
  const fonte = useFonte();
  const id = useIdDoEdital();
  const {carga, tentarDeNovo} = useCarga(() => fonte.obter(id), id);
  const edital = carga.estado === 'pronto' ? (carga.dados ?? undefined) : undefined;

  return (
    <Layout
      defaultHasDividers
      header={<Cabecalho edital={edital} />}
      content={
        edital ? (
          <Conteudo edital={edital} />
        ) : (
          <LayoutContent padding={6}>
            {carga.estado === 'carregando' && (
              <Carregando rotulo="Carregando edital" alturas={[120, 320]} />
            )}
            {carga.estado === 'erro' && (
              <ErroAoCarregar
                titulo="Não foi possível carregar o edital"
                onTentarDeNovo={tentarDeNovo}
              />
            )}
            {carga.estado === 'pronto' && (
              <EmptyState
                title="Edital não encontrado"
                description="Ele pode ter saído do PNCP ou o endereço está incompleto."
              />
            )}
          </LayoutContent>
        )
      }
    />
  );
}
