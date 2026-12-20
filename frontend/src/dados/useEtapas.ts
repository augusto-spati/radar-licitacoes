import {useCallback} from 'react';
import {useFonte} from './FonteContext';
import type {Acompanhamento, EtapaIn} from './tipos';
import {type ResultadoToque, useToques} from './useToques';

/** A etapa a gravar; `null` desfaz a etapa (o edital volta a "Vamos participar"). */
export type Mudanca = EtapaIn | null;

/**
 * `conflito`: a API recusou (409) porque a triagem do edital não é "Vamos participar".
 * `obsoleto`: um toque mais novo no mesmo edital já mandou outra etapa; quem chamou não avisa.
 */
export type ResultadoEtapa = ResultadoToque<'limite' | 'conflito'>;

export type UsoEtapas = {
  /** A etapa a mostrar: a do último toque neste edital, se houver, senão a que veio da API. */
  de(id: string, original: Acompanhamento | null): Acompanhamento | null;
  /**
   * Mostra a etapa nova na hora e grava; se a gravação falha, a tela fica com o toque mais novo
   * ainda no ar ou, sem nenhum, com a última etapa que o servidor confirmou.
   */
  mudar(id: string, atual: Acompanhamento | null, mudanca: Mudanca): Promise<ResultadoEtapa>;
};

const FALHAS_POR_STATUS = {409: 'conflito', 429: 'limite'} as const;

/** A etapa como entrada da API (para regravar a anterior no "Desfazer"). */
export const comoMudanca = (a: Acompanhamento | null): Mudanca =>
  a === null
    ? null
    : {etapa: a.etapa, resultado: a.resultado, motivo: a.motivo, observacao: a.observacao};

export function useEtapas(): UsoEtapas {
  const fonte = useFonte();
  const {de, tocar} = useToques<Acompanhamento | null>();

  const mudar = useCallback(
    (id: string, atual: Acompanhamento | null, mudanca: Mudanca): Promise<ResultadoEtapa> =>
      tocar(
        id,
        // No primeiro toque, o que está na tela é o que o servidor tem.
        atual,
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
        async () => {
          if (mudanca !== null) return fonte.marcarEtapa(id, mudanca);
          await fonte.limparEtapa(id);
          return null;
        },
        FALHAS_POR_STATUS,
      ),
    [fonte, tocar],
  );

  return {de, mudar};
}
