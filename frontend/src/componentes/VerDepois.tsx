import {useState} from 'react';
import {Clock} from 'lucide-react';
import {Button} from '@astryxdesign/core/Button';
import type {ISODateString} from '@astryxdesign/core/Calendar';
import {DateInput} from '@astryxdesign/core/DateInput';
import {Icon} from '@astryxdesign/core/Icon';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {
  DIAS_RETA_FINAL,
  diasAteEncerrar,
  formatarDiaMes,
  hojeEmBrasilia,
  somarDias,
} from '../dados/formatos';
import type {EditalResumo} from '../dados/tipos';
import type {ResultadoAdiar, UsoAdiamentos} from '../dados/useAdiamentos';
import {useAvisoDesfazer} from './TriagemEdital';

/** Os atalhos do "ver depois", em dias; a tecla D do Hoje usa o do meio. */
export const DIAS_VER_DEPOIS = [3, 7, 14] as const;
export const DIAS_DA_TECLA = 7;
// O mesmo limite do back (radar.editais.acoes): de amanhã a 60 dias à frente.
const DIAS_MAX = 60;

const FALHAS: Partial<Record<ResultadoAdiar, string>> = {
  erro: 'Não foi possível salvar o "ver depois". Ele voltou ao que era.',
  limite: 'Muitas alterações seguidas. Espere alguns segundos e tente de novo.',
  triado: 'Este edital já foi triado: "ver depois" é só para edital sem triagem.',
};

type Adiavel = Pick<EditalResumo, 'id_publico' | 'adiado_ate' | 'data_encerramento_proposta'>;

/**
 * Adiado, o edital sai da fila até a data de volta, a menos que encerre em até 7 dias (a regra
 * da API): esse continua na fila, com o selo.
 */
export const ficaNaFila = (e: Adiavel, agora: Date): boolean =>
  e.data_encerramento_proposta !== null &&
  diasAteEncerrar(e.data_encerramento_proposta, agora) <= DIAS_RETA_FINAL;

/** Selo "adiado até dd/mm" da fila e da tabela; sem adiamento, nada. */
export function SeloAdiado({ate}: {ate: string | null | undefined}) {
  if (ate === null || ate === undefined) return null;
  return <Token label={`adiado até ${formatarDiaMes(ate)}`} size="sm" color="purple" />;
}

/**
 * Adia um edital (ou desfaz, com `null`) e avisa a falha. Com `avisarSucesso` (o Hoje, onde a
 * linha some da fila na hora) o sucesso também avisa, com "Desfazer"; no edital, o próprio
 * controle já mostra "Adiado até" e "Desfazer". Serve aos botões e à tecla D.
 */
export function useMudarAdiamento(adiamentos: UsoAdiamentos, avisarSucesso = true) {
  const aviso = useAvisoDesfazer();
  return (edital: Adiavel, ate: string | null) => {
    const chave = `adiar-${edital.id_publico}`;
    const anterior = adiamentos.de(edital);
    const gravar = (valor: string | null) =>
      void adiamentos.mudar(edital, valor).then(resultado => {
        const falha = FALHAS[resultado];
        if (falha !== undefined) aviso.falhou(chave, falha);
      });
    const texto = ate === null ? 'Voltou para a fila.' : `Adiado até ${formatarDiaMes(ate)}.`;
    if (avisarSucesso) aviso.feito(chave, texto, () => gravar(anterior));
    gravar(ate);
  };
}

type Props = {
  edital: Adiavel;
  /** Até quando está adiado agora (o do último toque ou o da API); `null` sem adiamento. */
  adiadoAte: string | null;
  agora: Date;
  /** "aaaa-mm-dd" adia até esse dia; `null` desfaz. */
  aoMudar: (ate: string | null) => void;
};

/**
 * "Ver depois" de um edital sem triagem: o botão abre os atalhos (3, 7 e 14 dias) e a data à
 * escolha; adiado, mostra até quando e "Desfazer". Quem usa não o mostra em edital triado.
 */
export function VerDepois({edital, adiadoAte, agora, aoMudar}: Props) {
  const [aberto, setAberto] = useState(false);
  const hoje = hojeEmBrasilia(agora);
  if (adiadoAte !== null) {
    return (
      <VStack gap={1}>
        <HStack gap={3} vAlign="center" wrap="wrap">
          <Text type="body" weight="semibold">{`Adiado até ${formatarDiaMes(adiadoAte)}`}</Text>
          <Button label="Desfazer" variant="secondary" onClick={() => aoMudar(null)} />
        </HStack>
        {ficaNaFila(edital, agora) && (
          <Text type="supporting" color="secondary">
            {`Como encerra em até ${DIAS_RETA_FINAL} dias, continua na fila do Hoje.`}
          </Text>
        )}
      </VStack>
    );
  }
  const escolher = (ate: string) => {
    setAberto(false);
    aoMudar(ate);
  };
  return (
    <VStack gap={2}>
      <HStack gap={2}>
        <Button
          label="Ver depois"
          variant="secondary"
          size="lg"
          icon={<Icon icon={Clock} />}
          aria-expanded={aberto}
          onClick={() => setAberto(v => !v)}
        />
      </HStack>
      {aberto && (
        <VStack gap={2}>
          <Text type="supporting" color="secondary">
            Sai da fila do Hoje e volta sozinho na data escolhida.
          </Text>
          <HStack gap={2} wrap="wrap">
            {DIAS_VER_DEPOIS.map(dias => (
              <Button
                key={dias}
                label={`${dias} dias`}
                variant="secondary"
                onClick={() => escolher(somarDias(hoje, dias))}
              />
            ))}
          </HStack>
          <DateInput
            label="Escolher data"
            min={somarDias(hoje, 1) as ISODateString}
            max={somarDias(hoje, DIAS_MAX) as ISODateString}
            onChange={dia => dia !== undefined && escolher(dia)}
            width="100%"
          />
        </VStack>
      )}
    </VStack>
  );
}
