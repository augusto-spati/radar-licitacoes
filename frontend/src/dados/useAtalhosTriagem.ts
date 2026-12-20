import {useHotkeys} from '@astryxdesign/core/hooks';
import type {EstadoTriagem} from './tipos';

type Opcoes = {
  /** Os `id_publico` da fila, na ordem da tela. */
  ids: readonly string[];
  selecionado: string | null;
  aoSelecionar: (id: string) => void;
  /** Sem ela (o edital marcado tem etapa registrada e a triagem não muda), P, A e N não agem. */
  aoTriar?: (estado: EstadoTriagem) => void;
  /** "Ver depois" do edital marcado (tecla D); sem ela (edital já triado), a tecla não faz nada. */
  aoAdiar?: () => void;
};

const TRIAGEM_POR_TECLA: Record<string, EstadoTriagem> = {
  p: 'participar',
  a: 'avaliando',
  n: 'nao_vamos',
};

// Tecla segurada repete o keydown: sem este corte, um N longo descartaria a fila inteira (e um
// D longo adiaria todos).
const umaVez = (acao: () => void) => (evento: KeyboardEvent) => {
  if (!evento.repeat) acao();
};

/**
 * Atalhos da fila: J e K andam, P, A e N triam o edital marcado e D o adia ("ver depois"). O
 * `useHotkeys` do Astryx já ignora a tecla quando o foco está num campo de texto. Com a fila
 * vazia nada acontece.
 */
export function useAtalhosTriagem({ids, selecionado, aoSelecionar, aoTriar, aoAdiar}: Opcoes): void {
  const andar = (passo: 1 | -1) => {
    const atual = selecionado === null ? -1 : ids.indexOf(selecionado);
    const alvo = ids[atual + passo];
    if (alvo !== undefined) aoSelecionar(alvo);
  };
  const semEdital = selecionado === null;
  useHotkeys([
    {keys: 'j', onPress: () => andar(1), isDisabled: ids.length === 0},
    {keys: 'k', onPress: () => andar(-1), isDisabled: ids.length === 0},
    ...Object.entries(TRIAGEM_POR_TECLA).map(([keys, estado]) => ({
      keys,
      onPress: umaVez(() => aoTriar?.(estado)),
      isDisabled: semEdital || aoTriar === undefined,
    })),
    {
      keys: 'd',
      onPress: umaVez(() => aoAdiar?.()),
      isDisabled: semEdital || aoAdiar === undefined,
    },
  ]);
}
