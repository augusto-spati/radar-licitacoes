import {Selector} from '@astryxdesign/core/Selector';
import {useToast} from '@astryxdesign/core/Toast';
import {ROTULOS_CRITERIO} from '../dados/formatos';
import type {Criterio} from '../dados/tipos';
import type {ResultadoPrioridade} from '../dados/usePrioridade';

type Props = {
  /** Só os critérios disponíveis, na ordem do usuário. */
  ordem: Criterio[];
  aoPorEmPrimeiro: (c: Criterio) => Promise<ResultadoPrioridade>;
};

const FALHAS: Record<'erro' | 'limite', string> = {
  erro: 'Não foi possível salvar a ordem. Ela voltou ao que era.',
  limite: 'Muitas alterações seguidas. Espere alguns segundos e tente de novo.',
};

/** Ordem da fila e da tabela: escolher um critério põe ele em primeiro; só a falha avisa. */
export function OrdemCriterios({ordem, aoPorEmPrimeiro}: Props) {
  const mostrar = useToast();
  if (ordem.length < 2) return null;

  const escolher = (valor: string | null) => {
    const criterio = ordem.find(c => c === valor);
    if (criterio === undefined || criterio === ordem[0]) return;
    void aoPorEmPrimeiro(criterio).then(resultado => {
      // 'obsoleto' e 'nada' não avisam: quem manda é a última escolha.
      if (resultado === 'erro' || resultado === 'limite')
        mostrar({type: 'error', body: FALHAS[resultado], uniqueID: 'prioridade'});
    });
  };

  return (
    <Selector
      label="Ordem"
      isLabelHidden
      variant="ghost"
      size="lg"
      value={ordem[0]}
      onChange={escolher}
      options={ordem.map(c => ({value: c, label: `Ordem: ${ROTULOS_CRITERIO[c]}`}))}
    />
  );
}
