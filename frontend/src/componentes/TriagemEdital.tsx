import * as stylex from '@stylexjs/stylex';
import {Button} from '@astryxdesign/core/Button';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {type ToastOptions, useToast} from '@astryxdesign/core/Toast';
import {ToggleButton, ToggleButtonGroup} from '@astryxdesign/core/ToggleButton';
import {borderVars, colorVars, spacingVars} from '@astryxdesign/core/theme/tokens.stylex';
import {ROTULOS_TRIAGEM, quemTriou} from '../dados/formatos';
import type {EstadoTriagem, Triagem} from '../dados/tipos';
import {
  ehFalhaDeTriagem,
  type FalhaDeTriagem,
  type ResultadoTriagem,
  TRIAGEM_COM_ETAPA,
} from '../dados/useTriagem';

type Props = {
  idPublico: string;
  triagem: Triagem | null;
  aoMudar: (estado: EstadoTriagem | null, motivo?: string | null) => Promise<ResultadoTriagem>;
  /**
   * Por que a triagem não pode mudar agora (o edital tem etapa gravada e a API recusaria com
   * 409): com ele os botões ficam desabilitados e a frase aparece abaixo deles.
   */
  bloqueio?: string;
};

/**
 * O `bloqueio` do edital com etapa gravada (proposta enviada ou resultado): a API recusaria
 * mudar a triagem (409). `null` sem etapa. Vale no Edital, na prévia do Hoje e nos atalhos.
 */
export const BLOQUEIO_POR_ETAPA = 'Desfaça a etapa antes de mudar a triagem';
export const bloqueioPorEtapa = (etapa: string | null | undefined): string | undefined =>
  etapa === null || etapa === undefined ? undefined : BLOQUEIO_POR_ETAPA;

const DESFAZER_MS = 10_000;
const FALHAS: Record<FalhaDeTriagem, string> = {
  erro: 'Não foi possível salvar a triagem. Ela voltou ao que era.',
  limite: 'Muitas alterações seguidas. Espere alguns segundos e tente de novo.',
  etapa: TRIAGEM_COM_ETAPA,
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
  // Uma linha só, em três colunas iguais: o grupo cresce o dobro do "Não vamos". A base do
  // grupo (40 px = --spacing-10) é a parte fixa das duas opções, 2 x (8 + 8 de padding + 2 de
  // borda) + 4 de vão; a do "Não vamos" (18 px) o navegador já conta. Nada encolhe abaixo do
  // rótulo; só num cartão mais estreito que a soma deles (grade de 280 px no desktop) o
  // "Não vamos" desce de linha.
  grupo: {
    flexGrow: 2,
    flexBasis: spacingVars['--spacing-10'],
    minWidth: 'fit-content',
    flexWrap: 'nowrap',
  },
  opcao: {flexGrow: 1, flexBasis: 0, minWidth: 'fit-content'},
  // Padding lateral de 8 px (o lg usa 12 px): é o que deixa as três caberem em 360 px. O
  // `calc` é de propósito: o StyleX dá a mesma classe a toda regra igual, e a nossa sai fora
  // das camadas do Astryx. Escrita como `paddingInline: --spacing-2`, ela era a mesma classe
  // da célula compacta do Table e passava por cima do recuo da primeira coluna, que deixava de
  // alinhar com a margem da página em todas as tabelas.
  compacto: {paddingInline: `calc(1 * ${spacingVars['--spacing-2']})`},
  // Marcada, a opção fica cheia na cor de destaque, com o texto na cor feita para ela (como o
  // botão primário da prioridade). O --color-accent-muted de antes, no modo escuro, era um
  // cinza quase igual ao da opção desmarcada. Cores forçadas repetem a regra do ToggleButton
  // (Highlight e HighlightText): o xstyle troca a propriedade inteira, inclusive a condição.
  opcaoMarcada: {
    backgroundColor: {
      default: colorVars['--color-accent'],
      '@media (forced-colors: active)': 'Highlight',
    },
    color: {
      default: colorVars['--color-on-accent'],
      '@media (forced-colors: active)': 'HighlightText',
    },
    borderColor: colorVars['--color-accent'],
  },
  // "Não vamos" fica na ponta, no tom de erro, a 12 px do grupo (as opções do grupo ficam a 4 px).
  naoVamos: {
    flexGrow: 1,
    flexBasis: 0,
    minWidth: 'fit-content',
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

// Rótulo visível curto onde o nome inteiro não cabe na linha de 360 px; o nome acessível
// (`label`) continua o de ROTULOS_TRIAGEM e contém o visível.
const VISIVEL: Partial<Record<EstadoTriagem, string>> = {participar: 'Participar'};

// Os dois estados de "seguir olhando" ficam no grupo; "Não vamos" fica à parte.
const ehDoGrupo = (v: unknown): v is 'avaliando' | 'participar' =>
  v === 'avaliando' || v === 'participar';

/**
 * O aviso de uma mudança gravada, com "Desfazer" por 10 s, e o aviso de falha. Um aviso por
 * `chave`: o novo (inclusive o de falha) troca o anterior no lugar.
 */
export function useAvisoDesfazer() {
  const mostrar = useToast();
  const avisar = (chave: string, opcoes: ToastOptions) => mostrar({...opcoes, uniqueID: chave});
  return {
    feito(chave: string, texto: string, aoDesfazer: () => void) {
      const fechar = avisar(chave, {
        body: texto,
        autoHideDuration: DESFAZER_MS,
        endContent: (
          <Button
            label="Desfazer"
            variant="ghost"
            size="md"
            onClick={() => {
              fechar();
              aoDesfazer();
            }}
          />
        ),
      });
    },
    falhou: (chave: string, texto: string) => void avisar(chave, {type: 'error', body: texto}),
  };
}

/**
 * Muda a triagem e mostra o aviso com "Desfazer" (ou a falha). Serve aos botões e aos
 * atalhos de teclado, para os dois avisarem igual.
 */
export function useMudarTriagem({idPublico, triagem, aoMudar}: Props) {
  const aviso = useAvisoDesfazer();
  const chave = `triagem-${idPublico}`;
  const conferir = (resultado: ResultadoTriagem) => {
    // 'obsoleto' (resposta superada por um toque mais novo) não avisa: quem manda é o último.
    if (ehFalhaDeTriagem(resultado)) aviso.falhou(chave, FALHAS[resultado]);
  };

  const mudar = (novo: EstadoTriagem | null) => {
    const anterior = triagem;
    aviso.feito(
      chave,
      novo === null ? 'Triagem removida.' : `Marcado como ${ROTULOS_TRIAGEM[novo]}.`,
      () => void aoMudar(anterior?.estado ?? null, anterior?.motivo ?? null).then(conferir),
    );
    void aoMudar(novo).then(conferir);
  };
  return mudar;
}

/** Triagem do edital: Avaliando / Vamos participar, "Não vamos" à parte, e o aviso com Desfazer. */
export function TriagemEdital(props: Props) {
  const {triagem, bloqueio} = props;
  const bloqueada = bloqueio !== undefined;
  const estado = triagem?.estado ?? null;
  const mudar = useMudarTriagem(props);

  const opcao = (valor: 'avaliando' | 'participar') => (
    <ToggleButton
      label={ROTULOS_TRIAGEM[valor]}
      value={valor}
      isDisabled={bloqueada}
      xstyle={[
        estilos.alvo,
        estilos.contorno,
        estilos.compacto,
        estilos.opcao,
        estado === valor && estilos.opcaoMarcada,
      ]}>
      {VISIVEL[valor]}
    </ToggleButton>
  );

  // Linha 1: Avaliando, Participar e "Não vamos". Linha 2: quem triou.
  return (
    <VStack gap={2}>
      <HStack gap={3} vAlign="center" wrap="wrap">
        <ToggleButtonGroup
          type="single"
          label="Triagem"
          size="lg"
          isDisabled={bloqueada}
          xstyle={estilos.grupo}
          value={ehDoGrupo(estado) ? estado : null}
          onChange={v => mudar(ehDoGrupo(v) ? v : null)}>
          {opcao('avaliando')}
          {opcao('participar')}
        </ToggleButtonGroup>
        <ToggleButton
          label={ROTULOS_TRIAGEM.nao_vamos}
          size="lg"
          isDisabled={bloqueada}
          xstyle={[
            estilos.alvo,
            estilos.contorno,
            estilos.compacto,
            estilos.naoVamos,
            estado === 'nao_vamos' && estilos.naoVamosMarcado,
          ]}
          isPressed={estado === 'nao_vamos'}
          onPressedChange={marcado => mudar(marcado ? 'nao_vamos' : null)}
        />
      </HStack>
      {triagem !== null && (
        <Text type="supporting" color="secondary">
          {quemTriou(triagem)}
        </Text>
      )}
      {bloqueada && (
        <Text type="supporting" color="secondary">
          {bloqueio}
        </Text>
      )}
    </VStack>
  );
}
