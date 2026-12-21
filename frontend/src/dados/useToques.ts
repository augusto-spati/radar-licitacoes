import {useCallback, useRef, useState} from 'react';
import {statusDoErro} from './fonteApi';

/**
 * Por chave (o edital): o número do último toque, o que cada toque ainda no ar pôs na tela e o
 * valor que o servidor confirmou por último (antes do primeiro toque, o que veio da API).
 */
type Controle<T> = {ultimo: number; noAr: Map<number, T>; firme: {numero: number; valor: T}};

/**
 * `obsoleto`: a resposta chegou com um toque mais novo na mesma chave ainda no ar ou já
 * confirmado; quem chamou não avisa nada. `erro`: a gravação falhou (ou a falha que `falhas`
 * dá para o status da API).
 */
export type ResultadoToque<F extends string> = 'ok' | 'obsoleto' | 'erro' | F;

/**
 * Valor que a tela mostra na hora do toque e grava em seguida, com vários toques na mesma chave
 * podendo estar no ar ao mesmo tempo. A cada resposta a tela fica com o toque mais novo ainda
 * no ar ou, sem nenhum, com o último valor que o servidor confirmou: a falha do toque novo não
 * esconde o que o antigo gravou, e a resposta atrasada do antigo não passa por cima do novo.
 */
export function useToques<T>() {
  // Por chave: o que os toques puseram na tela.
  const [locais, setLocais] = useState<Record<string, T>>({});
  const controles = useRef<Record<string, Controle<T>>>({});

  /** O valor a mostrar: o dos toques, se houve algum nessa chave, senão o `original`. */
  const de = useCallback(
    (id: string, original: T): T => (Object.hasOwn(locais, id) ? locais[id] : original),
    [locais],
  );

  /**
   * Mostra `naHora`, chama `gravar` e fica com o que ele devolver. `original` é o que a API
   * mandou para a chave (vale no primeiro toque); `falhas`, o resultado por status da recusa.
   */
  const tocar = useCallback(
    async <F extends string>(
      id: string,
      original: T,
      naHora: T,
      gravar: () => Promise<T>,
      falhas: Record<number, F>,
    ): Promise<ResultadoToque<F>> => {
      const c = (controles.current[id] ??= {
        ultimo: 0,
        noAr: new Map(),
        firme: {numero: 0, valor: original},
      });
      const numero = ++c.ultimo;
      const mostrar = (valor: T) => setLocais(l => ({...l, [id]: valor}));
      // Sem toque no ar vale o que o servidor confirmou; com algum, o mais novo deles.
      // (O valor de um toque pode ser `null`: quem decide é haver toque no ar, não o valor.)
      const acertarTela = () =>
        mostrar(c.noAr.size > 0 ? ([...c.noAr.values()].at(-1) as T) : c.firme.valor);
      const superado = () => c.firme.numero > numero || [...c.noAr.keys()].some(n => n > numero);
      c.noAr.set(numero, naHora);
      mostrar(naHora);
      let falha: unknown;
      try {
        const gravado = await gravar();
        if (numero > c.firme.numero) c.firme = {numero, valor: gravado};
      } catch (erro) {
        falha = erro ?? new Error('falhou');
      }
      c.noAr.delete(numero);
      // A chave foi esquecida com este toque no ar: ele não põe mais nada na tela.
      if (controles.current[id] !== c) return 'obsoleto';
      acertarTela();
      if (superado()) return 'obsoleto';
      if (falha === undefined) return 'ok';
      return falhas[statusDoErro(falha) ?? 0] ?? 'erro';
    },
    [],
  );

  /** Esquece os toques da chave: volta a valer o `original` de quem chama `de` e `tocar`. */
  const esquecer = useCallback((id: string) => {
    delete controles.current[id];
    setLocais(l => Object.fromEntries(Object.entries(l).filter(([chave]) => chave !== id)));
  }, []);

  return {de, tocar, esquecer};
}
