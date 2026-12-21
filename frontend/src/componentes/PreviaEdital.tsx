import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Link} from '@astryxdesign/core/Link';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {useFonte} from '../dados/FonteContext';
import {
  corteProvavel,
  formatarPercentual,
  localidadeDoEdital,
  NOMES_FONTE,
  reguaDoEdital,
} from '../dados/formatos';
import type {Analise, EditalResumo, Historico, ItemAnalise} from '../dados/tipos';
import {type Carga, useCarga} from '../dados/useCarga';
import type {UsoTriagem} from '../dados/useTriagem';
import {Carregando} from './EstadoCarga';
import {FatosEdital} from './FatosEdital';
import {bloqueioPorEtapa, TriagemEdital} from './TriagemEdital';
import {VerDepois} from './VerDepois';

type Props = {
  /** O edital marcado na fila; null com a fila vazia. */
  edital: EditalResumo | null;
  agora: Date;
  triagem: UsoTriagem;
  hrefCompleto: string;
  /** "Ver depois" do edital marcado: até quando está adiado e como mudar. Sem ele, não aparece. */
  adiamento?: {ate: string | null; aoMudar: (ate: string | null) => void};
};

// O que precisa de atenção vem primeiro; o informativo não entra no resumo.
const ORDEM: Partial<Record<ItemAnalise['situacao'], number>> = {
  verificar: 0,
  nao_atende: 1,
  atende: 2,
};
const SELOS = {
  verificar: {label: 'Conferir', color: 'yellow'},
  nao_atende: {label: 'Não atende', color: 'red'},
  atende: {label: 'Atende', color: 'green'},
  informativo: {label: 'Informativa', color: 'gray'},
} as const;
const MAX_ITENS = 4;
const VEREDITOS: Record<Analise['veredito'], string> = {
  apto: 'Apto',
  inapto: 'Fora do perfil',
  verificar: 'A verificar',
};

function principais(itens: ItemAnalise[]): ItemAnalise[] {
  return itens
    .filter(item => ORDEM[item.situacao] !== undefined)
    .sort((a, b) => (ORDEM[a.situacao] ?? 0) - (ORDEM[b.situacao] ?? 0))
    .slice(0, MAX_ITENS);
}

function onde({documento, pagina}: ItemAnalise): string | null {
  if (documento === null) return null;
  return pagina === null ? documento : `${documento}, pág. ${pagina}`;
}

function ResumoDaAnalise({carga}: {carga: Carga<Analise | null>}) {
  if (carga.estado === 'carregando') return <Carregando rotulo="Carregando a análise" alturas={[96]} />;
  if (carga.estado === 'erro' || carga.dados === null) {
    return (
      <Text type="body" color="secondary">
        {carga.estado === 'erro'
          ? 'Não foi possível carregar a análise.'
          : 'Este edital ainda não foi analisado.'}
      </Text>
    );
  }
  const analise = carga.dados;
  return (
    <VStack gap={2}>
      <Heading level={4}>{`Análise: ${VEREDITOS[analise.veredito]}`}</Heading>
      {principais(analise.itens).map((item, i) => (
        <HStack key={i} gap={2} vAlign="start">
          <Token {...SELOS[item.situacao]} size="sm" />
          <VStack gap={0}>
            <Text type="body">{item.exigido}</Text>
            {onde(item) !== null && (
              <Text type="supporting" color="secondary">
                {onde(item)}
              </Text>
            )}
          </VStack>
        </HStack>
      ))}
    </VStack>
  );
}

// A frase cita a mesma régua do "Corte provável": a da linha do edital.
function fraseDoOrgao(historico: Historico, linhas: readonly string[]): string | null {
  if (historico.total === 0) return null;
  const regua = reguaDoEdital(linhas, historico.reguas);
  const contratou = `O órgão tem ${historico.total} contratações parecidas no histórico.`;
  if (regua === undefined) return contratou;
  return `${contratou} Desconto mediano de quem venceu: ${formatarPercentual(regua.mediana)}.`;
}

function Conteudo(props: Props & {edital: EditalResumo}) {
  const {edital, agora, triagem, hrefCompleto, adiamento} = props;
  const fonte = useFonte();
  const id = edital.id_publico;
  const analise = useCarga(() => fonte.analise(id), id);
  const historico = useCarga(() => fonte.historico(id), id);
  const dadosDoOrgao = historico.carga.estado === 'pronto' ? historico.carga.dados : null;
  const corte = corteProvavel(edital.valor_estimado, edital.linhas, dadosDoOrgao?.reguas ?? []);
  const frase = dadosDoOrgao === null ? null : fraseDoOrgao(dadosDoOrgao, edital.linhas);
  return (
    <VStack gap={4}>
      <VStack gap={1}>
        <HStack gap={3} vAlign="start">
          <Text type="supporting" color="secondary">
            {`${edital.orgao_nome} · ${localidadeDoEdital(edital)} · ${edital.modalidade_nome} · ${NOMES_FONTE[edital.fonte]}`}
          </Text>
        </HStack>
        <Heading level={3} maxLines={3}>
          {edital.objeto}
        </Heading>
        <Link href={hrefCompleto} isStandalone>
          Abrir edital completo
        </Link>
      </VStack>
      <FatosEdital edital={edital} agora={agora} corte={corte} />
      {/* A decisão vem antes do resumo da análise: numa janela baixa ela aparece sem rolar. */}
      <TriagemEdital
        idPublico={id}
        triagem={triagem.de(edital)}
        aoMudar={(estado, motivo) => triagem.mudar(edital, estado, motivo)}
        bloqueio={bloqueioPorEtapa(edital.etapa)}
      />
      {/* Só para quem ainda não foi triado: a API recusa adiar edital com triagem. */}
      {adiamento !== undefined && triagem.de(edital) === null && (
        <VerDepois
          edital={edital}
          adiadoAte={adiamento.ate}
          agora={agora}
          aoMudar={adiamento.aoMudar}
        />
      )}
      <ResumoDaAnalise carga={analise.carga} />
      {frase !== null && (
        <Text type="body" color="secondary">
          {frase}
        </Text>
      )}
    </VStack>
  );
}

/** Prévia do edital marcado na fila: fatos, a decisão e o resumo da análise, sem sair da página. */
export function PreviaEdital(props: Props) {
  const {edital} = props;
  if (edital === null) {
    return (
      <EmptyState
        isCompact
        title="Nada selecionado"
        description="Escolha um edital da fila para ver o resumo e decidir."
      />
    );
  }
  // A chave reinicia as cargas ao trocar de edital: a análise do anterior não pisca no novo.
  return <Conteudo key={edital.id_publico} {...props} edital={edital} />;
}
