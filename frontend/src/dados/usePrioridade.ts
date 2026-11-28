import {useCallback, useEffect, useRef, useState} from 'react';
import {ErroFonte} from './fonteApi';
import {useFonte} from './FonteContext';
import {ordemAplicavel, porEmPrimeiro as emPrimeiro} from './formatos';
import type {Criterio, Preferencias} from './tipos';

/**
 * `obsoleto`: a resposta não é a da última chamada; ela não mexe na tela e quem chamou
 * não deve avisar nada. `nada`: o critério já era o primeiro, não houve chamada.
 */
export type ResultadoPrioridade = 'ok' | 'erro' | 'limite' | 'obsoleto' | 'nada';

export type UsoPrioridade = {
  estado: 'carregando' | 'pronto' | 'indisponivel';
  /** Só os critérios disponíveis, na ordem do usuário; vazia fora de `pronto`. */
  ordem: Criterio[];
  /** Põe o critério na frente, na hora, e grava; em erro volta à ordem anterior. */
  porEmPrimeiro(c: Criterio): Promise<ResultadoPrioridade>;
};

const STATUS_LIMITE = 429;

type Carregada = {estado: 'carregando' | 'indisponivel'} | ({estado: 'pronto'} & Preferencias);

export function usePrioridade(): UsoPrioridade {
  const fonte = useFonte();
  const [prefs, setPrefs] = useState<Carregada>({estado: 'carregando'});
  // Espelho de `prefs` sempre em dia, para o "anterior" de dois toques no mesmo render.
  const atual = useRef<Preferencias | null>(null);
  const ultima = useRef(0);

  const gravar = useCallback((p: Preferencias) => {
    atual.current = p;
    setPrefs({estado: 'pronto', ...p});
  }, []);

  useEffect(() => {
    let vale = true;
    fonte.preferencias().then(
      p => vale && gravar(p),
      () => vale && setPrefs({estado: 'indisponivel'}),
    );
    return () => {
      vale = false;
    };
  }, [fonte, gravar]);

  const porEmPrimeiro = useCallback(
    async (c: Criterio): Promise<ResultadoPrioridade> => {
      const anterior = atual.current;
      if (anterior === null) return 'nada';
      if (ordemAplicavel(anterior.prioridade, anterior.disponiveis)[0] === c) return 'nada';
      const numero = ++ultima.current;
      const nova = emPrimeiro(anterior.prioridade, c);
      gravar({...anterior, prioridade: nova});
      try {
        const salva = await fonte.salvarPrioridade(nova);
        if (numero !== ultima.current) return 'obsoleto';
        gravar(salva);
        return 'ok';
      } catch (erro) {
        if (numero !== ultima.current) return 'obsoleto';
        gravar(anterior);
        return erro instanceof ErroFonte && erro.status === STATUS_LIMITE ? 'limite' : 'erro';
      }
    },
    [fonte, gravar],
  );

  return {
    estado: prefs.estado,
    ordem: prefs.estado === 'pronto' ? ordemAplicavel(prefs.prioridade, prefs.disponiveis) : [],
    porEmPrimeiro,
  };
}
