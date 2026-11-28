import * as stylex from '@stylexjs/stylex';
import {Button} from '@astryxdesign/core/Button';
import {HStack} from '@astryxdesign/core/Stack';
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

// Alvo de toque de 44 px, como na triagem: --spacing-11 (2,75rem) sobre o lg de 36 px.
const estilos = stylex.create({alvo: {minHeight: spacingVars['--spacing-11']}});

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
    <HStack gap={2} vAlign="center" wrap="wrap">
      <Text>Prioridade:</Text>
      {ordem.map((c, i) => (
        <Button
          key={c}
          label={`Pôr ${ROTULOS_CRITERIO[c]} em primeiro`}
          variant={i === 0 ? 'primary' : 'secondary'}
          size="lg"
          xstyle={estilos.alvo}
          onClick={() => tocar(c, i)}>
          {`${i + 1} ${ROTULOS_CRITERIO[c]}`}
        </Button>
      ))}
      <Text type="supporting" color="secondary">
        toque para pôr em primeiro
      </Text>
    </HStack>
  );
}
