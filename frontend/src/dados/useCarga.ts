import {useCallback, useEffect, useRef, useState} from 'react';
import {statusDoErro} from './fonteApi';

export type Carga<T> =
  | {estado: 'carregando'}
  // `status`: o da resposta, quando a falha foi uma recusa da API (422 num filtro, por exemplo).
  | {estado: 'erro'; status?: number}
  | {estado: 'pronto'; dados: T};

/**
 * Roda `carregar` quando `chave` muda e de novo a cada `tentarDeNovo`.
 * Resposta de uma chamada antiga (filtro trocado no meio) é descartada.
 *
 * `chave` precisa codificar TODA entrada de `carregar` (filtros, id...): o efeito
 * só repete a chamada quando a chave muda, então uma entrada fora dela deixa
 * a tela mostrando dados velhos.
 *
 * Com `ativo` falso fica em `carregando` e não chama `carregar`; ao virar verdadeiro, carrega.
 *
 * `suave` é uma entrada de `carregar` (a ordem da prioridade) cuja mudança recarrega SEM
 * voltar a `carregando`: os dados atuais ficam na tela, com `atualizando` verdadeiro, até a
 * resposta nova chegar. Assim a página não pisca, não perde a rolagem e não desmonta o
 * que está nela (avisos e "Desfazer" da triagem).
 */
export function useCarga<T>(
  carregar: () => Promise<T>,
  chave: string,
  ativo = true,
  suave = '',
) {
  const [carga, setCarga] = useState<Carga<T>>({estado: 'carregando'});
  const [atualizando, setAtualizando] = useState(false);
  const [tentativa, setTentativa] = useState(0);
  // As chaves da última carga: só `suave` mudando, com a mesma `chave`, mantém os dados.
  const anterior = useRef<{chave: string; suave: string} | null>(null);
  // Há dados na tela (a última carga deu certo): sem eles não há o que manter.
  const comDados = useRef(false);

  useEffect(() => {
    let vale = true;
    const manter =
      comDados.current && anterior.current?.chave === chave && anterior.current.suave !== suave;
    anterior.current = {chave, suave};
    // Sem dados na tela (carregando ou erro), mostra o carregando como sempre.
    if (!manter) {
      comDados.current = false;
      setCarga({estado: 'carregando'});
    }
    setAtualizando(manter);
    if (ativo) {
      carregar().then(
        dados => {
          if (!vale) return;
          comDados.current = true;
          setCarga({estado: 'pronto', dados});
          setAtualizando(false);
        },
        (erro: unknown) => {
          if (!vale) return;
          comDados.current = false;
          const status = statusDoErro(erro);
          setCarga(status === undefined ? {estado: 'erro'} : {estado: 'erro', status});
          setAtualizando(false);
        },
      );
    }
    return () => {
      vale = false;
    };
    // `carregar` muda a cada render; quem decide recarregar são as chaves.
  }, [chave, suave, tentativa, ativo]);

  const tentarDeNovo = useCallback(() => setTentativa(n => n + 1), []);
  return {carga, atualizando, tentarDeNovo};
}
