import * as stylex from '@stylexjs/stylex';
import {Button} from '@astryxdesign/core/Button';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {type ToastOptions, useToast} from '@astryxdesign/core/Toast';
import {ToggleButton, ToggleButtonGroup} from '@astryxdesign/core/ToggleButton';
import {borderVars, colorVars, spacingVars} from '@astryxdesign/core/theme/tokens.stylex';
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

const estilos = stylex.create({
  // Alvo de toque de 44 px: --spacing-11 (2,75rem). O maior botão do Astryx (lg) tem 36 px.
  alvo: {minHeight: spacingVars['--spacing-11']},
  // Contorno: sem ele o ToggleButton (sempre ghost) parece texto solto. A cor do texto
  // secundário dá ao contorno contraste acima de 3:1 (o --color-border-emphasized fica em 1,5:1).
  contorno: {
    borderWidth: borderVars['--border-width'],
    borderStyle: 'solid',
    borderColor: colorVars['--color-text-secondary'],
  },
  // O grupo ocupa a linha e as duas opções dividem a largura por igual, sem encolher
  // abaixo do rótulo (num cartão estreito, cada uma fica com a largura do texto).
  grupo: {width: '100%'},
  opcao: {flexGrow: 1, flexBasis: 0, minWidth: 'fit-content'},
  // O fundo marcado repete a regra do ToggleButton para cores forçadas (Highlight e
  // HighlightText): o xstyle troca a propriedade inteira, inclusive a condição.
  opcaoMarcada: {
    backgroundColor: {
      default: colorVars['--color-accent-muted'],
      '@media (forced-colors: active)': 'Highlight',
    },
    borderColor: colorVars['--color-accent'],
  },
  // "Não vamos" fica à direita, no tom de erro, na linha de baixo (16 px abaixo do grupo).
  naoVamos: {
    flexShrink: 0,
    marginInlineStart: 'auto',
    color: colorVars['--color-text-error'],
    borderColor: colorVars['--color-border-error'],
  },
  // Marcado, "Não vamos" fica cheio, na cor de erro: a diferença não é só um tom claro.
  naoVamosMarcado: {
    backgroundColor: {
      default: colorVars['--color-error'],
      '@media (forced-colors: active)': 'Highlight',
    },
    color: {
      default: colorVars['--color-on-error'],
      '@media (forced-colors: active)': 'HighlightText',
    },
  },
});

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

  const opcao = (valor: 'avaliando' | 'participar') => (
    <ToggleButton
      label={ROTULOS_TRIAGEM[valor]}
      value={valor}
      xstyle={[
        estilos.alvo,
        estilos.contorno,
        estilos.opcao,
        estado === valor && estilos.opcaoMarcada,
      ]}
    />
  );

  // Linha 1: o grupo, de ponta a ponta. Linha 2: quem triou à esquerda e "Não vamos" à direita,
  // a 16 px (gap 4) do grupo, para um toque no grupo não cair nele.
  return (
    <VStack gap={4}>
      <ToggleButtonGroup
        type="single"
        label="Triagem"
        size="lg"
        xstyle={estilos.grupo}
        value={ehDoGrupo(estado) ? estado : null}
        onChange={v => mudar(ehDoGrupo(v) ? v : null)}>
        {opcao('avaliando')}
        {opcao('participar')}
      </ToggleButtonGroup>
      <HStack gap={2} vAlign="center">
        {triagem !== null && (
          <Text type="supporting" color="secondary">
            {quemTriou(triagem)}
          </Text>
        )}
        <ToggleButton
          label={ROTULOS_TRIAGEM.nao_vamos}
          size="lg"
          xstyle={[
            estilos.alvo,
            estilos.contorno,
            estilos.naoVamos,
            estado === 'nao_vamos' && estilos.naoVamosMarcado,
          ]}
          isPressed={estado === 'nao_vamos'}
          onPressedChange={marcado => mudar(marcado ? 'nao_vamos' : null)}
        />
      </HStack>
    </VStack>
  );
}
