import {type ReactNode, useState} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Layout, LayoutContent, LayoutFooter} from '@astryxdesign/core/Layout';
import {RadioList, RadioListItem} from '@astryxdesign/core/RadioList';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextArea} from '@astryxdesign/core/TextArea';
import {formatarDataHora, MOTIVOS_PERDA, ROTULOS_ETAPA, textoDaEtapa} from '../dados/formatos';
import type {Acompanhamento} from '../dados/tipos';
import {
  comoMudanca,
  type Mudanca,
  type ResultadoEtapa,
  type UsoEtapas,
} from '../dados/useEtapas';
import {useAvisoDesfazer} from './TriagemEdital';

type Motivo = NonNullable<Acompanhamento['motivo']>;
const MOTIVOS = Object.keys(MOTIVOS_PERDA) as Motivo[];
const ehMotivo = (v: string): v is Motivo => Object.hasOwn(MOTIVOS_PERDA, v);
// O mesmo limite do back (o `htmlMaxLength` conta em UTF-16, então nunca passa dele).
const MAX_OBSERVACAO = 200;

const FALHAS: Partial<Record<ResultadoEtapa, string>> = {
  erro: 'Não foi possível salvar a etapa. Ela voltou ao que era.',
  limite: 'Muitas alterações seguidas. Espere alguns segundos e tente de novo.',
  conflito: 'A etapa só pode ser registrada num edital marcado como Vamos participar.',
};

function textoDoAviso(mudanca: Mudanca): string {
  if (mudanca === null) return `Voltou para ${ROTULOS_ETAPA.participar}.`;
  return mudanca.etapa === 'resultado'
    ? `Resultado registrado: ${mudanca.resultado ?? ''}.`
    : `Movido para ${ROTULOS_ETAPA[mudanca.etapa]}.`;
}

/**
 * Muda a etapa de um edital e mostra o aviso com "Desfazer" (ou a falha), como a triagem. Serve
 * ao menu do cartão do Acompanhamento e aos botões do edital.
 */
export function useMudarEtapa(etapas: UsoEtapas) {
  const aviso = useAvisoDesfazer();
  return (id: string, atual: Acompanhamento | null, mudanca: Mudanca) => {
    const chave = `etapa-${id}`;
    const conferir = (resultado: ResultadoEtapa) => {
      const falha = FALHAS[resultado];
      if (falha !== undefined) aviso.falhou(chave, falha);
    };
    aviso.feito(chave, textoDoAviso(mudanca), () => {
      void etapas.mudar(id, atual, comoMudanca(atual)).then(conferir);
    });
    void etapas.mudar(id, atual, mudanca).then(conferir);
  };
}

type PropsDialogo = {aoRegistrar: (mudanca: Mudanca) => void; aoFechar: () => void};

// "Perdemos" pede o motivo (lista fechada) e aceita uma observação curta. Sem motivo não envia.
function DialogoPerdemos({aoRegistrar, aoFechar}: PropsDialogo) {
  const [motivo, setMotivo] = useState('');
  const [observacao, setObservacao] = useState('');
  const [faltou, setFaltou] = useState(false);
  const registrar = () => {
    if (!ehMotivo(motivo)) {
      setFaltou(true);
      return;
    }
    aoRegistrar({
      etapa: 'resultado',
      resultado: 'perdemos',
      motivo,
      observacao: observacao.trim() || null,
    });
    aoFechar();
  };
  const campos = (
    <VStack gap={4}>
      <RadioList
        label="Motivo"
        value={motivo}
        isRequired
        onChange={valor => {
          setMotivo(valor);
          setFaltou(false);
        }}
        status={faltou ? {type: 'error', message: 'Escolha o motivo.'} : undefined}>
        {MOTIVOS.map(m => (
          <RadioListItem key={m} value={m} label={MOTIVOS_PERDA[m]} />
        ))}
      </RadioList>
      <TextArea
        label="Observação"
        isOptional
        value={observacao}
        onChange={setObservacao}
        maxLength={MAX_OBSERVACAO}
        htmlMaxLength={MAX_OBSERVACAO}
        rows={2}
        width="100%"
      />
    </VStack>
  );
  // A moldura do diálogo de formulário do Astryx (`DialogFormDialog`): título, campos e rodapé.
  return (
    <Dialog isOpen onOpenChange={aberto => !aberto && aoFechar()} purpose="form">
      <Layout
        header={
          <DialogHeader title="Resultado: perdemos" subtitle="Por que perdemos este edital?" />
        }
        content={<LayoutContent>{campos}</LayoutContent>}
        footer={
          <LayoutFooter>
            <HStack gap={2} hAlign="end">
              <Button label="Cancelar" variant="secondary" onClick={aoFechar} />
              <Button label="Registrar resultado" variant="primary" onClick={registrar} />
            </HStack>
          </LayoutFooter>
        }
      />
    </Dialog>
  );
}

export type AcaoDeEtapa = {label: string; onClick: () => void};

/**
 * O que dá para fazer a partir da etapa atual (`null` = "Vamos participar", sem etapa gravada):
 * as ações, prontas para um menu ou para botões, e o diálogo do "perdemos" (só enquanto aberto).
 */
export function useAcoesDaEtapa(
  atual: Acompanhamento | null,
  aoMudar: (mudanca: Mudanca) => void,
): {acoes: AcaoDeEtapa[]; dialogo: ReactNode} {
  const [perdendo, setPerdendo] = useState(false);
  const mover = (label: string, mudanca: Mudanca) => ({label, onClick: () => aoMudar(mudanca)});
  const paraProposta: Mudanca = {etapa: 'proposta_enviada'};
  let acoes: AcaoDeEtapa[];
  if (atual === null) {
    acoes = [mover(ROTULOS_ETAPA.proposta_enviada, paraProposta)];
  } else if (atual.etapa === 'proposta_enviada') {
    acoes = [
      mover('Resultado: vencemos', {etapa: 'resultado', resultado: 'vencemos'}),
      {label: 'Resultado: perdemos…', onClick: () => setPerdendo(true)},
      mover(`Voltar para ${ROTULOS_ETAPA.participar}`, null),
    ];
  } else {
    acoes = [mover('Desfazer o resultado', paraProposta)];
  }
  const dialogo = perdendo ? (
    <DialogoPerdemos aoRegistrar={aoMudar} aoFechar={() => setPerdendo(false)} />
  ) : null;
  return {acoes, dialogo};
}

type Props = {
  /** A etapa gravada; `null` enquanto o edital está só em "Vamos participar". */
  atual: Acompanhamento | null;
  aoMudar: (mudanca: Mudanca) => void;
};

/** Etapa do edital depois de "Vamos participar": onde está, quem registrou e os próximos passos. */
export function EtapaDoEdital({atual, aoMudar}: Props) {
  const {acoes, dialogo} = useAcoesDaEtapa(atual, aoMudar);
  return (
    <VStack gap={3}>
      <Heading level={2}>Etapa</Heading>
      <VStack gap={1}>
        <Text type="body" weight="semibold">
          {textoDaEtapa(atual)}
        </Text>
        {atual?.motivo != null && (
          <Text type="body">{`Motivo: ${MOTIVOS_PERDA[atual.motivo]}`}</Text>
        )}
        {atual?.observacao != null && <Text type="body">{atual.observacao}</Text>}
        {atual !== null && atual.alterado_por !== '' && (
          <Text type="supporting" color="secondary">
            {`Registrado por ${atual.alterado_por} em ${formatarDataHora(atual.alterado_em)}`}
          </Text>
        )}
      </VStack>
      <HStack gap={2} wrap="wrap">
        {acoes.map(acao => (
          <Button
            key={acao.label}
            label={acao.label}
            variant="secondary"
            size="lg"
            onClick={acao.onClick}
          />
        ))}
      </HStack>
      {dialogo}
    </VStack>
  );
}
