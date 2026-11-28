import {useCallback, useEffect, useState} from 'react';

export type Carga<T> =
  | {estado: 'carregando'}
  | {estado: 'erro'}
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
 */
export function useCarga<T>(carregar: () => Promise<T>, chave: string, ativo = true) {
  const [carga, setCarga] = useState<Carga<T>>({estado: 'carregando'});
  const [tentativa, setTentativa] = useState(0);

  useEffect(() => {
    let vale = true;
    setCarga({estado: 'carregando'});
    if (ativo) {
      carregar().then(
        dados => vale && setCarga({estado: 'pronto', dados}),
        () => vale && setCarga({estado: 'erro'}),
      );
    }
    return () => {
      vale = false;
    };
    // `carregar` muda a cada render; quem decide recarregar é a chave.
  }, [chave, tentativa, ativo]);

  const tentarDeNovo = useCallback(() => setTentativa(n => n + 1), []);
  return {carga, tentarDeNovo};
}
