import {createContext, useCallback, useContext, useState} from 'react';
import {useMediaQuery} from '@astryxdesign/core/hooks';

/** O tema escolhido: claro, escuro ou o do sistema (automático). */
export type Tema = 'system' | 'light' | 'dark';

export const ROTULOS_TEMA: Record<Tema, string> = {
  system: 'Tema: automático',
  light: 'Tema: claro',
  dark: 'Tema: escuro',
};

const TEMAS = Object.keys(ROTULOS_TEMA) as Tema[];
export const ehTema = (valor: unknown): valor is Tema => TEMAS.some(tema => tema === valor);

// A escolha é do navegador, não da conta: fica no armazenamento local.
const CHAVE = 'radar.tema';

function lerTema(): Tema {
  try {
    const guardado = globalThis.localStorage?.getItem(CHAVE);
    return ehTema(guardado) ? guardado : 'system';
  } catch {
    // Armazenamento bloqueado (navegação privada, política do navegador): vale o do sistema.
    return 'system';
  }
}

export type UsoTema = {tema: Tema; mudar: (tema: Tema) => void};

/** O tema guardado neste navegador e como trocá-lo. Chamado uma vez, no App. */
export function useTemaGuardado(): UsoTema {
  const [tema, setTema] = useState<Tema>(lerTema);
  const mudar = useCallback((novo: Tema) => {
    setTema(novo);
    try {
      globalThis.localStorage?.setItem(CHAVE, novo);
    } catch {
      // Sem onde guardar, a escolha vale só até fechar a aba.
    }
  }, []);
  return {tema, mudar};
}

// Costura para os testes, como o FonteContext: sem provedor vale o tema do sistema.
export const TemaContext = createContext<UsoTema>({tema: 'system', mudar: () => undefined});

export const useTema = (): UsoTema => useContext(TemaContext);

/** Se a tela está escura agora: pela escolha ou, no automático, pelo sistema. */
export function useEscuro(): boolean {
  const {tema} = useTema();
  const sistemaEscuro = useMediaQuery('(prefers-color-scheme: dark)');
  return tema === 'dark' || (tema === 'system' && sistemaEscuro);
}
