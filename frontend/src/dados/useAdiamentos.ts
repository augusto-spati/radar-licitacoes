import {useCallback, useRef, useState} from 'react';
import {statusDoErro} from './fonteApi';
import {useFonte} from './FonteContext';
import type {EditalResumo} from './tipos';

/**
 * `triado`: a API recusou (409) porque o edital já tem triagem ("ver depois" é só para quem
 * ainda não foi triado). `obsoleto`: um toque mais novo no mesmo edital já mandou outra coisa;
 * quem chamou não avisa.
 */
export type ResultadoAdiar = 'ok' | 'erro' | 'limite' | 'triado' | 'obsoleto';

type Adiavel = Pick<EditalResumo, 'id_publico' | 'adiado_ate'>;

export type UsoAdiamentos = {
  /** Até quando o edital está adiado ("aaaa-mm-dd"): o do último toque, senão o que veio da API. */
  de(e: Adiavel): string | null;
  /** O adiamento feito nesta tela (o que tira a linha da fila na hora); `null` se não houve. */
  aqui(e: Adiavel): string | null;
  /** Mostra na hora e grava; `null` desfaz o "ver depois". Se a gravação falha, volta ao que era. */
  mudar(e: Adiavel, ate: string | null): Promise<ResultadoAdiar>;
  /**
   * O servidor apagou o adiamento deste edital (é o que triar faz): a tela deixa de mostrá-lo,
   * mesmo o que veio da API. É o `aoTriar` de `useTriagem`.
   */
  esquecer(id: string): void;
};

const FALHAS_POR_STATUS: Record<number, ResultadoAdiar> = {409: 'triado', 429: 'limite'};

/** O "ver depois" dos editais da tela: o que o toque mudou fica por cima do que a API mandou. */
export function useAdiamentos(): UsoAdiamentos {
  const fonte = useFonte();
  const [locais, setLocais] = useState<Record<string, string | null>>({});
  // Por edital, o número do último toque: resposta de toque antigo não mexe na tela.
  const toques = useRef<Record<string, number>>({});

  const aqui = (e: Adiavel) => locais[e.id_publico] ?? null;
  const de = (e: Adiavel) =>
    Object.hasOwn(locais, e.id_publico) ? locais[e.id_publico] : (e.adiado_ate ?? null);

  const mudar = async (e: Adiavel, ate: string | null): Promise<ResultadoAdiar> => {
    const id = e.id_publico;
    const anterior = de(e);
    const numero = (toques.current[id] ?? 0) + 1;
    toques.current[id] = numero;
    const superado = () => toques.current[id] !== numero;
    const mostrar = (valor: string | null) => setLocais(atuais => ({...atuais, [id]: valor}));
    mostrar(ate);
    try {
      await (ate === null ? fonte.desfazerAdiar(id) : fonte.adiar(id, ate));
      return superado() ? 'obsoleto' : 'ok';
    } catch (erro) {
      if (superado()) return 'obsoleto';
      mostrar(anterior);
      return FALHAS_POR_STATUS[statusDoErro(erro) ?? 0] ?? 'erro';
    }
  };

  const esquecer = useCallback((id: string) => {
    // Conta como toque: a resposta de um "ver depois" ainda no ar não repõe o que foi apagado.
    toques.current[id] = (toques.current[id] ?? 0) + 1;
    setLocais(atuais => ({...atuais, [id]: null}));
  }, []);

  return {de, aqui, mudar, esquecer};
}
