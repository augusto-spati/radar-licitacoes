import {Button} from '@astryxdesign/core/Button';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {type ToastOptions, useToast} from '@astryxdesign/core/Toast';
import {ToggleButton, ToggleButtonGroup} from '@astryxdesign/core/ToggleButton';
import {ROTULOS_TRIAGEM, quemTriou} from '../dados/formatos';
import type {EstadoTriagem, Triagem} from '../dados/tipos';
import type {ResultadoTriagem} from '../dados/useTriagem';

type Props = {
  idPublico: string;
  triagem: Triagem | null;
  aoMudar: (estado: EstadoTriagem | null, motivo?: string | null) => Promise<ResultadoTriagem>;
};

const DESFAZER_MS = 10_000;
const FALHAS: Record<'erro' | 'limite', string> = {
  erro: 'Não foi possível salvar a triagem. Ela voltou ao que era.',
  limite: 'Muitas alterações seguidas. Espere alguns segundos e tente de novo.',
};

// Os dois estados de "seguir olhando" ficam no grupo; "Não vamos" fica à parte.
const ehDoGrupo = (v: unknown): v is 'avaliando' | 'participar' =>
  v === 'avaliando' || v === 'participar';

/** Triagem do edital: Avaliando / Vamos participar, "Não vamos" à parte, e o aviso com Desfazer. */
export function TriagemEdital({idPublico, triagem, aoMudar}: Props) {
  const mostrar = useToast();
  const estado = triagem?.estado ?? null;
  // Um aviso por edital: o novo (inclusive o de falha) troca o anterior no lugar.
  const avisar = (opcoes: ToastOptions) => mostrar({...opcoes, uniqueID: `triagem-${idPublico}`});
  const conferir = (resultado: ResultadoTriagem) => {
    // 'obsoleto' (resposta superada por um toque mais novo) não avisa: quem manda é o último.
    if (resultado === 'erro' || resultado === 'limite')
      avisar({type: 'error', body: FALHAS[resultado]});
  };

  const mudar = (novo: EstadoTriagem | null) => {
    const anterior = triagem;
    const fechar = avisar({
      body: novo === null ? 'Triagem removida.' : `Marcado como ${ROTULOS_TRIAGEM[novo]}.`,
      autoHideDuration: DESFAZER_MS,
      endContent: (
        <Button
          label="Desfazer"
          variant="ghost"
          size="md"
          onClick={() => {
            fechar();
            void aoMudar(anterior?.estado ?? null, anterior?.motivo ?? null).then(conferir);
          }}
        />
      ),
    });
    void aoMudar(novo).then(conferir);
  };

  return (
    <VStack gap={1}>
      <HStack gap={2} justify="between" vAlign="center" wrap="wrap">
        <ToggleButtonGroup
          type="single"
          label="Triagem"
          size="md"
          value={ehDoGrupo(estado) ? estado : null}
          onChange={v => mudar(ehDoGrupo(v) ? v : null)}>
          <HStack gap={1} wrap="wrap">
            <ToggleButton label={ROTULOS_TRIAGEM.avaliando} value="avaliando" size="md" />
            <ToggleButton label={ROTULOS_TRIAGEM.participar} value="participar" size="md" />
          </HStack>
        </ToggleButtonGroup>
        <ToggleButton
          label={ROTULOS_TRIAGEM.nao_vamos}
          size="md"
          isPressed={estado === 'nao_vamos'}
          onPressedChange={marcado => mudar(marcado ? 'nao_vamos' : null)}
        />
      </HStack>
      {triagem !== null && (
        <Text type="supporting" color="secondary">
          {quemTriou(triagem)}
        </Text>
      )}
    </VStack>
  );
}
