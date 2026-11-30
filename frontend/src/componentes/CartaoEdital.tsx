import {ClickableCard} from '@astryxdesign/core/ClickableCard';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {
  ehNovo,
  formatarPrazo,
  localidadeDoEdital,
  rotuloAderencia,
  valorDoEdital,
} from '../dados/formatos';
import type {AderenciaEmpresa, EditalResumo} from '../dados/tipos';
import type {UsoTriagem} from '../dados/useTriagem';
import {SeloAlterado} from './SeloAlterado';
import {SeloFonte} from './SeloFonte';
import {TokensLinhas} from './TokensLinhas';
import {TriagemEdital} from './TriagemEdital';

type Props = {
  edital: EditalResumo;
  href: string;
  agora: Date;
  comAderencia?: boolean;
  /** Com ela, a linha de triagem aparece abaixo do cartão, fora do link. */
  triagem?: UsoTriagem;
};

/** Selo de aderência do resumo: veredito da análise ou, sem ela, "conferir edital". */
type PropsAderencia = {veredito: EditalResumo['veredito']; motivo: string | null};

const CORES_ADERENCIA = {apto: 'green', inapto: 'red', verificar: 'yellow'} as const;

export function SeloAderencia({veredito, motivo}: PropsAderencia) {
  const cor = veredito === null ? 'gray' : CORES_ADERENCIA[veredito];
  return <Token label={rotuloAderencia(veredito, motivo)} size="sm" color={cor} />;
}

/** Valor ou município que a IA leu no edital (a fonte não publica), sem acerto medido. */
export function SeloAConferir({dado}: {dado: 'valor' | 'local'}) {
  return <Token label={`${dado} a conferir`} size="sm" color="gray" />;
}

/** Nota de encaixe com a empresa (0-100); vermelha e "fora" com porta que impede entrar. */
function SeloEncaixe({encaixe}: {encaixe: AderenciaEmpresa}) {
  const fora = encaixe.portas.some(porta => porta.fora);
  const rotulo = `encaixe ${encaixe.pontos}${fora ? ' · fora' : ''}`;
  return <Token label={rotulo} size="sm" color={fora ? 'red' : 'blue'} />;
}

// Cartão do template `library` (LibraryCard), sem a miniatura: prazo em
// destaque, onde e como, o objeto em até 3 linhas, valor e linhas.
export function CartaoEdital({edital, href, agora, comAderencia = false, triagem}: Props) {
  // A do último toque, se houver; senão a que veio do edital. Triado não é mais "novo".
  const atual = triagem ? triagem.de(edital) : edital.triagem;
  const cartao = (
    <ClickableCard label={`Abrir edital: ${edital.objeto}`} href={href} padding={4}>
      <VStack gap={2}>
        <Text type="label" weight="semibold">
          {formatarPrazo(edital.data_encerramento_proposta, agora, edital.prazo_a_confirmar)}
        </Text>
        <HStack gap={2} wrap="wrap">
          <Text type="supporting" color="secondary">
            {localidadeDoEdital(edital)}
          </Text>
          {edital.municipio_do_edital && <SeloAConferir dado="local" />}
          <Text type="supporting" color="secondary">
            {edital.modalidade_nome}
          </Text>
        </HStack>
        <Text type="body" maxLines={3} hasTruncateTooltip={false}>
          {edital.objeto}
        </Text>
        <HStack gap={2} vAlign="center" wrap="wrap">
          <Text type="body" weight="semibold">
            {valorDoEdital(edital)}
          </Text>
          {edital.valor_do_edital && <SeloAConferir dado="valor" />}
          <SeloFonte fonte={edital.fonte} />
          {atual === null && ehNovo(edital.primeiro_visto_em, agora) && (
            <Token label="novo" size="sm" color="blue" />
          )}
          <SeloAlterado mudouEm={edital.mudou_em} agora={agora} />
          {comAderencia && (
            <SeloAderencia veredito={edital.veredito} motivo={edital.motivo_verificar} />
          )}
          {edital.aderencia && <SeloEncaixe encaixe={edital.aderencia} />}
          {edital.linhas.length > 0 && <TokensLinhas linhas={edital.linhas} />}
        </HStack>
      </VStack>
    </ClickableCard>
  );
  if (!triagem) return cartao;
  // Os botões ficam fora do ClickableCard: nada interativo dentro do link. Com 44 px eles já
  // são o alvo inteiro; o gap 3 (12 px) separa a linha de ações do cartão.
  return (
    <VStack gap={3}>
      {cartao}
      <TriagemEdital
        idPublico={edital.id_publico}
        triagem={atual}
        aoMudar={(estado, motivo) => triagem.mudar(edital, estado, motivo)}
      />
    </VStack>
  );
}
