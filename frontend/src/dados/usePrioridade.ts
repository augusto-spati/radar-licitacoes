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
  /**
   * Põe o critério na frente, na hora, e grava; em erro volta à última ordem que o servidor
   * guardou. Os PUTs saem um de cada vez e o servidor termina com a ordem do último toque.
   */
  porEmPrimeiro(c: Criterio): Promise<ResultadoPrioridade>;
};

const STATUS_LIMITE = 429;

type Carregada = {estado: 'carregando' | 'indisponivel'} | ({estado: 'pronto'} & Preferencias);

export function usePrioridade(): UsoPrioridade {
  const fonte = useFonte();
  const [prefs, setPrefs] = useState<Carregada>({estado: 'carregando'});
  // Espelho de `prefs` sempre em dia, para o "anterior" de dois toques no mesmo render.
  const atual = useRef<Preferencias | null>(null);
  // O que o servidor guardou por último (carga ou PUT que deu certo): é para onde a tela volta
  // quando o último PUT falha.
  const guardada = useRef<Preferencias | null>(null);
  // Os PUTs vão um de cada vez: o próximo só sai quando o anterior terminou. Dois PUTs juntos
  // podem chegar fora de ordem no servidor e deixar gravada a ordem MAIS VELHA.
  const fila = useRef<Promise<unknown>>(Promise.resolve());
  const noAr = useRef(0);
  const ultima = useRef(0);

  const gravar = useCallback((p: Preferencias) => {
    atual.current = p;
    setPrefs({estado: 'pronto', ...p});
  }, []);

  useEffect(() => {
    let vale = true;
    fonte.preferencias().then(
      p => {
        if (!vale) return;
        guardada.current = p;
        gravar(p);
      },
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
      const enviar = async (): Promise<ResultadoPrioridade> => {
        // Um toque mais novo chegou enquanto este esperava: ele manda a ordem dele, que já
        // contém esta. Este nem chega a sair.
        if (numero !== ultima.current) return 'obsoleto';
        try {
          const salva = await fonte.salvarPrioridade(nova);
          guardada.current = salva;
          if (numero !== ultima.current) return 'obsoleto';
          gravar(salva);
          return 'ok';
        } catch (erro) {
          if (numero !== ultima.current) return 'obsoleto';
          gravar(guardada.current ?? anterior);
          return erro instanceof ErroFonte && erro.status === STATUS_LIMITE ? 'limite' : 'erro';
        }
      };
      // Fila vazia: sai já, no mesmo toque. `enviar` nunca rejeita, então a fila não trava.
      noAr.current += 1;
      const vez = (noAr.current > 1 ? fila.current.then(enviar) : enviar()).finally(() => {
        noAr.current -= 1;
      });
      fila.current = vez;
      return vez;
    },
    [fonte, gravar],
  );

  return {
    estado: prefs.estado,
    ordem: prefs.estado === 'pronto' ? ordemAplicavel(prefs.prioridade, prefs.disponiveis) : [],
    porEmPrimeiro,
  };
}
