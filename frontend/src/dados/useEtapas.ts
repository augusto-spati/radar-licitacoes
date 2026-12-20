import {useCallback, useRef, useState} from 'react';
import {ErroFonte} from './fonteApi';
import {useFonte} from './FonteContext';
import type {Acompanhamento, EtapaIn} from './tipos';

/** A etapa a gravar; `null` desfaz a etapa (o edital volta a "Vamos participar"). */
export type Mudanca = EtapaIn | null;

/**
 * `conflito`: a API recusou (409) porque a triagem do edital não é "Vamos participar".
 * `obsoleto`: um toque mais novo no mesmo edital já mandou outra etapa; quem chamou não avisa.
 */
export type ResultadoEtapa = 'ok' | 'erro' | 'limite' | 'conflito' | 'obsoleto';

export type UsoEtapas = {
  /** A etapa a mostrar: a do último toque neste edital, se houver, senão a que veio da API. */
  de(id: string, original: Acompanhamento | null): Acompanhamento | null;
  /** Mostra a etapa nova na hora e grava; se a gravação falha, volta à última que valeu. */
  mudar(id: string, atual: Acompanhamento | null, mudanca: Mudanca): Promise<ResultadoEtapa>;
};

const FALHAS_POR_STATUS: Record<number, ResultadoEtapa> = {409: 'conflito', 429: 'limite'};

/** Por edital: o número do último toque e a última etapa que o servidor confirmou. */
type Controle = {ultima: number; firme: Acompanhamento | null; numeroFirme: number};

/** A etapa como entrada da API (para regravar a anterior no "Desfazer"). */
export const comoMudanca = (a: Acompanhamento | null): Mudanca =>
  a === null
    ? null
    : {etapa: a.etapa, resultado: a.resultado, motivo: a.motivo, observacao: a.observacao};

export function useEtapas(): UsoEtapas {
  const fonte = useFonte();
  // Por id: o que o toque pôs na tela (null = sem etapa).
  const [locais, setLocais] = useState<Record<string, Acompanhamento | null>>({});
  const controles = useRef<Record<string, Controle>>({});

  const de = useCallback(
    (id: string, original: Acompanhamento | null) =>
      Object.hasOwn(locais, id) ? locais[id] : original,
    [locais],
  );

  const mudar = useCallback(
    async (id: string, atual: Acompanhamento | null, mudanca: Mudanca): Promise<ResultadoEtapa> => {
      // No primeiro toque, o que está na tela é o que o servidor tem.
      const c = (controles.current[id] ??= {ultima: 0, firme: atual, numeroFirme: 0});
      const numero = ++c.ultima;
      const mostrar = (a: Acompanhamento | null) => setLocais(l => ({...l, [id]: a}));
      mostrar(
        mudanca === null
          ? null
          : {
              etapa: mudanca.etapa,
              resultado: mudanca.resultado ?? null,
              motivo: mudanca.motivo ?? null,
              observacao: mudanca.observacao ?? null,
              alterado_por: '',
              alterado_em: new Date().toISOString(),
            },
      );
      try {
        const gravada = mudanca === null ? null : await fonte.marcarEtapa(id, mudanca);
        if (mudanca === null) await fonte.limparEtapa(id);
        if (numero > c.numeroFirme) {
          c.firme = gravada;
          c.numeroFirme = numero;
        }
        if (numero !== c.ultima) return 'obsoleto';
        mostrar(gravada);
        return 'ok';
      } catch (erro) {
        if (numero !== c.ultima) return 'obsoleto';
        mostrar(c.firme);
        return (erro instanceof ErroFonte && FALHAS_POR_STATUS[erro.status ?? 0]) || 'erro';
      }
    },
    [fonte],
  );

  return {de, mudar};
}
