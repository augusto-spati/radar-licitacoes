import {useCallback, useRef, useState} from 'react';
import {ErroFonte} from './fonteApi';
import {useFonte} from './FonteContext';
import type {EditalResumo, EstadoTriagem, Triagem} from './tipos';

/**
 * `obsoleto`: a resposta chegou depois que um toque mais novo no mesmo edital já está em
 * andamento ou deu certo; ela não mexe na tela e quem chamou não deve avisar nada.
 */
export type ResultadoTriagem = 'ok' | 'erro' | 'limite' | 'obsoleto';

export type UsoTriagem = {
  /** Triagem a mostrar: a do último toque neste edital, se houver, senão a que veio do edital. */
  de(e: EditalResumo): Triagem | null;
  /** `null` limpa a triagem. Resposta superada por um toque mais novo volta `obsoleto`. */
  mudar(
    e: EditalResumo,
    estado: EstadoTriagem | null,
    motivo?: string | null,
  ): Promise<ResultadoTriagem>;
};

const STATUS_LIMITE = 429;

/** Por edital: o número da última chamada, as que estão no ar e a mais nova que deu certo. */
type Controle = {ultima: number; abertas: Set<number>; firme: number};

export function useTriagem(): UsoTriagem {
  const fonte = useFonte();
  // Por id: o que o toque pôs na tela (null = sem triagem).
  const [locais, setLocais] = useState<Record<string, Triagem | null>>({});
  const controles = useRef<Record<string, Controle>>({});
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
      const c = (controles.current[id] ??= {ultima: 0, abertas: new Set(), firme: 0});
      const numero = ++c.ultima;
      c.abertas.add(numero);
      // Esta resposta manda na tela se nenhum toque mais novo está no ar nem deu certo.
      // Assim a falha do toque novo volta ao anterior, e a resposta do antigo, que chega
      // depois, ainda acerta a tela com o que o servidor tem.
      const manda = () => c.firme < numero && ![...c.abertas].some(n => n > numero);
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
        const gravada = estado === null ? null : await fonte.triar(id, estado, motivo);
        if (estado === null) await fonte.limparTriagem(id);
        c.abertas.delete(numero);
        if (!manda()) return 'obsoleto';
        c.firme = numero;
        gravar(gravada);
        return 'ok';
      } catch (erro) {
        c.abertas.delete(numero);
        if (!manda()) return 'obsoleto';
        gravar(anterior);
        return erro instanceof ErroFonte && erro.status === STATUS_LIMITE ? 'limite' : 'erro';
      }
    },
    [fonte],
  );

  return {de, mudar};
}
