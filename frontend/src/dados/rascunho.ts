import {createContext, useContext, useEffect} from 'react';

/**
 * Por onde uma página diz ao App que tem alteração por salvar. Com isso ligado, o App segura
 * qualquer troca de endereço (menu, paleta, link, botão voltar) e pergunta antes de sair. Fora
 * do App (nos testes de uma página solta) não faz nada.
 */
export const RascunhoContext = createContext<(pendente: boolean) => void>(() => undefined);

/** Enquanto `pendente`, sair da página pede confirmação; ao desmontar, a guarda é desligada. */
export function useRascunhoPendente(pendente: boolean): void {
  const avisar = useContext(RascunhoContext);
  useEffect(() => {
    avisar(pendente);
    return () => avisar(false);
  }, [avisar, pendente]);
}
