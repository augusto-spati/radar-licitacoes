import {useCallback, useRef, useState} from 'react';
import {ErroFonte} from './fonteApi';
import {useFonte} from './FonteContext';
import type {EditalResumo, EstadoTriagem, Triagem} from './tipos';

export type ResultadoTriagem = 'ok' | 'erro' | 'limite';

export type UsoTriagem = {
  /** Triagem a mostrar: a do último toque neste edital, se houver, senão a que veio do edital. */
  de(e: EditalResumo): Triagem | null;
  /** `null` limpa a triagem. Resposta de chamada que não é a última do edital é descartada. */
  mudar(
    e: EditalResumo,
    estado: EstadoTriagem | null,
    motivo?: string | null,
  ): Promise<ResultadoTriagem>;
};

const STATUS_LIMITE = 429;

export function useTriagem(): UsoTriagem {
  const fonte = useFonte();
  // Por id: o que o toque pôs na tela (null = sem triagem) e o número da última chamada.
  const [locais, setLocais] = useState<Record<string, Triagem | null>>({});
  const chamadas = useRef<Record<string, number>>({});
  // Espelho de `locais` sempre em dia, para o "anterior" de dois toques no mesmo render.
  const atuais = useRef<Record<string, Triagem | null>>({});

  const de = useCallback(
    (e: EditalResumo): Triagem | null =>
      Object.hasOwn(locais, e.id_publico) ? locais[e.id_publico] : e.triagem,
    [locais],
  );

  const mudar = useCallback(
    async (
      e: EditalResumo,
      estado: EstadoTriagem | null,
      motivo?: string | null,
    ): Promise<ResultadoTriagem> => {
      const id = e.id_publico;
      const numero = (chamadas.current[id] ?? 0) + 1;
      chamadas.current[id] = numero;
      const ultima = () => chamadas.current[id] === numero;
      // Antes desta chamada: o que estava na tela, para voltar em caso de erro.
      const anterior = Object.hasOwn(atuais.current, id) ? atuais.current[id] : e.triagem;
      const gravar = (t: Triagem | null) => {
        atuais.current[id] = t;
        setLocais(l => ({...l, [id]: t}));
      };
      gravar(
        estado === null
          ? null
          : {
              estado,
              motivo: motivo ?? null,
              alterado_por: '',
              alterado_em: new Date().toISOString(),
            },
      );
      try {
        if (estado === null) {
          await fonte.limparTriagem(id);
          if (ultima()) gravar(null);
        } else {
          const gravada = await fonte.triar(id, estado, motivo);
          if (ultima()) gravar(gravada);
        }
        return 'ok';
      } catch (erro) {
        if (ultima()) gravar(anterior);
        return erro instanceof ErroFonte && erro.status === STATUS_LIMITE ? 'limite' : 'erro';
      }
    },
    [fonte],
  );

  return {de, mudar};
}
