import * as stylex from '@stylexjs/stylex';
import {Button} from '@astryxdesign/core/Button';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {useToast} from '@astryxdesign/core/Toast';
import {spacingVars} from '@astryxdesign/core/theme/tokens.stylex';
import {ROTULOS_CRITERIO} from '../dados/formatos';
import type {Criterio} from '../dados/tipos';
import type {ResultadoPrioridade} from '../dados/usePrioridade';

type Props = {
  /** Só os critérios disponíveis, na ordem do usuário. */
  ordem: Criterio[];
  aoPorEmPrimeiro: (c: Criterio) => Promise<ResultadoPrioridade>;
};

const FALHAS: Record<'erro' | 'limite', string> = {
  erro: 'Não foi possível salvar a prioridade. Ela voltou ao que era.',
  limite: 'Muitas alterações seguidas. Espere alguns segundos e tente de novo.',
};

const estilos = stylex.create({
  // Alvo de toque de 44 px, como na triagem: --spacing-11 (2,75rem) sobre o lg de 36 px.
  alvo: {minHeight: spacingVars['--spacing-11']},
  // Os botões numa linha só, em colunas iguais de ponta a ponta; nenhum encolhe abaixo do
  // rótulo ("1 Aderência" fica mais larga e as outras dividem o resto). Padding lateral de
  // 8 px (o lg usa 12 px): é o que deixa os quatro caberem em 360 px.
  coluna: {
    flexGrow: 1,
    flexBasis: 0,
    minWidth: 'fit-content',
    paddingInline: spacingVars['--spacing-2'],
  },
});

/** Prioridade dos critérios: tocar num põe ele em primeiro; só a falha gera aviso. */
export function PrioridadeCriterios({ordem, aoPorEmPrimeiro}: Props) {
  const mostrar = useToast();
  if (ordem.length < 2) return null;

  const tocar = (c: Criterio, i: number) => {
    if (i === 0) return;
    void aoPorEmPrimeiro(c).then(resultado => {
      // 'obsoleto' e 'nada' não avisam: quem manda é o último toque.
      if (resultado === 'erro' || resultado === 'limite')
        mostrar({type: 'error', body: FALHAS[resultado], uniqueID: 'prioridade'});
    });
  };

  return (
    <VStack gap={1}>
      <Text type="supporting" color="secondary">
        Prioridade: toque num critério para pôr em primeiro
      </Text>
      <HStack gap={1} vAlign="center">
        {ordem.map((c, i) => (
          <Button
            key={c}
            label={`Pôr ${ROTULOS_CRITERIO[c]} em primeiro`}
            variant={i === 0 ? 'primary' : 'secondary'}
            size="lg"
            xstyle={[estilos.alvo, estilos.coluna]}
            onClick={() => tocar(c, i)}>
            {`${i + 1} ${ROTULOS_CRITERIO[c]}`}
          </Button>
        ))}
      </HStack>
    </VStack>
  );
}
