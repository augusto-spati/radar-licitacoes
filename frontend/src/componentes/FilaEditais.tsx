import {List, ListItem} from '@astryxdesign/core/List';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {
  DIAS_RETA_FINAL,
  diasAteEncerrar,
  ehNovo,
  formatarPrazo,
  localidadeDoEdital,
  valorDoEdital,
} from '../dados/formatos';
import type {EditalResumo} from '../dados/tipos';
import type {UsoTriagem} from '../dados/useTriagem';
import {SeloAConferir, SeloAderencia, SeloEncaixe} from './SeloAderencia';
import {SeloAlterado} from './SeloAlterado';
import {TokensLinhas} from './TokensLinhas';
import {SeloAdiado} from './VerDepois';

type Props = {
  editais: EditalResumo[];
  agora: Date;
  comAderencia: boolean;
  /** `id_publico` da linha marcada (a que a prévia mostra). */
  selecionado: string | null;
  /** Com ela a linha seleciona; sem ela (tela estreita, sem prévia) a linha abre o edital. */
  aoSelecionar?: (id: string) => void;
  hrefDe: (e: EditalResumo) => string;
  /** Com ela vale a triagem do último toque: quem acabou de ser triado deixa de ser "novo". */
  triagem?: UsoTriagem;
  /** Com ela vale o "ver depois" do último toque; sem ela, o `adiado_ate` que veio da API. */
  adiadoAte?: (e: EditalResumo) => string | null;
};

// Até 3 dias o prazo fica em vermelho; até o fim da reta final (7 dias), em amarelo.
const DIAS_URGENTE = 3;

/** A cor do selo de prazo: vermelho até 3 dias, amarelo na reta final, cinza no resto. */
export function corDoPrazo(
  e: Pick<EditalResumo, 'data_encerramento_proposta'>,
  agora: Date,
): 'red' | 'yellow' | 'gray' {
  if (e.data_encerramento_proposta === null) return 'gray';
  const dias = diasAteEncerrar(e.data_encerramento_proposta, agora);
  if (dias <= DIAS_URGENTE) return 'red';
  return dias <= DIAS_RETA_FINAL ? 'yellow' : 'gray';
}

type PropsSelos = {
  edital: EditalResumo;
  agora: Date;
  comAderencia: boolean;
  triado: boolean;
  adiadoAte: string | null;
};

function Selos({edital, agora, comAderencia, triado, adiadoAte}: PropsSelos) {
  return (
    <HStack gap={1} vAlign="center" wrap="wrap">
      <Token
        label={formatarPrazo(edital.data_encerramento_proposta, agora, edital.prazo_a_confirmar)}
        size="sm"
        color={corDoPrazo(edital, agora)}
      />
      {comAderencia && <SeloAderencia veredito={edital.veredito} motivo={edital.motivo_verificar} />}
      {edital.aderencia && <SeloEncaixe encaixe={edital.aderencia} />}
      {edital.linhas.length > 0 && <TokensLinhas linhas={edital.linhas} />}
      <Token label={valorDoEdital(edital)} size="sm" color="gray" />
      {edital.valor_do_edital && <SeloAConferir dado="valor" />}
      {edital.municipio_do_edital && <SeloAConferir dado="local" />}
      {!triado && ehNovo(edital.primeiro_visto_em, agora) && (
        <Token label="novo" size="sm" color="blue" />
      )}
      <SeloAlterado mudouEm={edital.mudou_em} agora={agora} />
      {/* Adiado que continua na fila: voltou pela regra dos 7 dias. Triar apaga o adiamento. */}
      {!triado && <SeloAdiado ate={adiadoAte} />}
    </HStack>
  );
}

/** Fila de editais em linhas: objeto, órgão e local, e os selos (prazo, aderência, valor). */
export function FilaEditais(props: Props) {
  const {editais, agora, comAderencia, selecionado, aoSelecionar, hrefDe, triagem} = props;
  const adiadoAte = props.adiadoAte ?? ((e: EditalResumo) => e.adiado_ate ?? null);
  const triado = (e: EditalResumo) => (triagem ? triagem.de(e) : e.triagem) !== null;
  return (
    <List hasDividers density="compact">
      {editais.map(e => (
        <ListItem
          key={e.id_publico}
          itemKey={e.id_publico}
          align="start"
          isSelected={e.id_publico === selecionado}
          {...(aoSelecionar ? {onClick: () => aoSelecionar(e.id_publico)} : {href: hrefDe(e)})}
          label={
            <Text type="body" weight="semibold" maxLines={2} hasTruncateTooltip={false}>
              {e.objeto}
            </Text>
          }
          description={
            <VStack gap={1}>
              <Text type="supporting" color="secondary" maxLines={1}>
                {`${e.orgao_nome} · ${localidadeDoEdital(e)}`}
              </Text>
              <Selos
                edital={e}
                agora={agora}
                comAderencia={comAderencia}
                triado={triado(e)}
                adiadoAte={adiadoAte(e)}
              />
            </VStack>
          }
        />
      ))}
    </List>
  );
}
