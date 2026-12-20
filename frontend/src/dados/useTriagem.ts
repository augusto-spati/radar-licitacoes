import {useCallback, useEffect, useRef} from 'react';
import {useFonte} from './FonteContext';
import type {EditalResumo, EstadoTriagem, Triagem} from './tipos';
import {type ResultadoToque, useToques} from './useToques';

/**
 * `obsoleto`: a resposta chegou depois que um toque mais novo no mesmo edital já está em
 * andamento ou deu certo; ela não mexe na tela e quem chamou não deve avisar nada.
 * `etapa`: a API recusou (409) porque o edital tem etapa registrada (proposta enviada ou
 * resultado); a triagem só muda depois de desfazer a etapa.
 */
export type ResultadoTriagem = ResultadoToque<'limite' | 'etapa'>;

/** Os resultados que são falha de gravação: a tela voltou ao que era e quem chamou avisa. */
export type FalhaDeTriagem = Extract<ResultadoTriagem, 'erro' | 'limite' | 'etapa'>;
export const ehFalhaDeTriagem = (r: ResultadoTriagem): r is FalhaDeTriagem =>
  r === 'erro' || r === 'limite' || r === 'etapa';

/** O aviso do 409 da triagem de um edital com etapa registrada. */
export const TRIAGEM_COM_ETAPA =
  'Este edital tem etapa registrada: desfaça a etapa no edital antes de mudar a triagem.';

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

const FALHAS_POR_STATUS = {409: 'etapa', 429: 'limite'} as const;

/**
 * `aoTriar`: chamado quando a API grava uma triagem (não quando a limpa). Triar apaga o "ver
 * depois" do edital no servidor: quem mostra o adiamento passa aqui o `esquecer` de
 * `useAdiamentos`, para a tela não voltar a dizer "adiado até" quando a triagem for desfeita.
 */
export function useTriagem(aoTriar?: (id: string) => void): UsoTriagem {
  const fonte = useFonte();
  const {de: valorDe, tocar} = useToques<Triagem | null>();
  const avisarTriado = useRef(aoTriar);
  useEffect(() => {
    avisarTriado.current = aoTriar;
  });

  const de = useCallback(
    (e: EditalResumo): Triagem | null => valorDe(e.id_publico, e.triagem),
    [valorDe],
  );

  const mudar = useCallback(
    (
      e: EditalResumo,
      estado: EstadoTriagem | null,
      motivo?: string | null,
    ): Promise<ResultadoTriagem> => {
      const id = e.id_publico;
      return tocar(
        id,
        e.triagem,
        estado === null
          ? null
          : {
              estado,
              motivo: motivo ?? null,
              alterado_por: '',
              alterado_em: new Date().toISOString(),
            },
        async () => {
          if (estado === null) {
            await fonte.limparTriagem(id);
            return null;
          }
          const gravada = await fonte.triar(id, estado, motivo);
          avisarTriado.current?.(id);
          return gravada;
        },
        FALHAS_POR_STATUS,
      );
    },
    [fonte, tocar],
  );

  return {de, mudar};
}
