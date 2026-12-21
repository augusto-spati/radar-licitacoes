// @vitest-environment jsdom
import {act} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {edital, pendente, renderizarHook} from '../testes/apoio';
import type {Fonte} from './fonte';
import {ErroFonte} from './fonteApi';
import type {Triagem} from './tipos';
import {useTriagem} from './useTriagem';

const base = edital();
const servidor = (estado: Triagem['estado']): Triagem => ({
  estado,
  motivo: null,
  alterado_por: 'ana',
  alterado_em: '2026-11-28T10:15:00-03:00',
});

const montar = (parcial: Partial<Fonte>) => renderizarHook(() => useTriagem(), parcial);

describe('useTriagem', () => {
  it('mudar aplica na hora e fica com o que o servidor devolveu', async () => {
    const espera = pendente<Triagem>();
    const {result} = montar({triar: () => espera.promessa});
    let fim!: Promise<string>;
    act(() => {
      fim = result.current.mudar(base, 'participar');
    });
    expect(result.current.de(base)).toMatchObject({estado: 'participar', alterado_por: ''});
    await act(async () => {
      espera.resolver(servidor('participar'));
      expect(await fim).toBe('ok');
    });
    expect(result.current.de(base)).toEqual(servidor('participar'));
  });

  it('erro volta ao estado anterior e devolve "erro"', async () => {
    const {result} = montar({triar: () => Promise.reject(new ErroFonte('falhou', 500))});
    let r = '';
    await act(async () => {
      r = await result.current.mudar(base, 'avaliando');
    });
    expect(r).toBe('erro');
    expect(result.current.de(base)).toBeNull();
  });

  it('429 volta e devolve "limite"', async () => {
    const anterior = servidor('avaliando');
    const comTriagem = edital({triagem: anterior});
    const {result} = montar({triar: () => Promise.reject(new ErroFonte('limite', 429))});
    let r = '';
    await act(async () => {
      r = await result.current.mudar(comTriagem, 'nao_vamos');
    });
    expect(r).toBe('limite');
    expect(result.current.de(comTriagem)).toEqual(anterior);
  });

  it('409 (edital com etapa registrada) volta e devolve "etapa"', async () => {
    const anterior = servidor('participar');
    const comTriagem = edital({triagem: anterior});
    const recusar = () => Promise.reject(new ErroFonte('A API respondeu 409', 409));
    const {result} = montar({triar: recusar, limparTriagem: recusar});
    let r = '';
    await act(async () => {
      r = await result.current.mudar(comTriagem, 'nao_vamos');
    });
    expect(r).toBe('etapa');
    expect(result.current.de(comTriagem)).toEqual(anterior);
    await act(async () => {
      r = await result.current.mudar(comTriagem, null);
    });
    expect(r).toBe('etapa');
    expect(result.current.de(comTriagem)).toEqual(anterior);
  });

  // Dois toques seguidos no mesmo edital (Avaliando e logo Vamos participar), com as
  // respostas de triar na ordem dada.
  function tocarDuasVezes(primeira: Promise<Triagem>, segunda: Promise<Triagem>) {
    const triar = vi.fn().mockReturnValueOnce(primeira).mockReturnValueOnce(segunda);
    const {result} = montar({triar});
    let a!: Promise<string>;
    let b!: Promise<string>;
    act(() => {
      a = result.current.mudar(base, 'avaliando');
      b = result.current.mudar(base, 'participar');
    });
    return {result, a, b};
  }

  // O segundo responde antes e o primeiro por último.
  async function doisToques(primeiraResposta: (p: ReturnType<typeof pendente<Triagem>>) => void) {
    const primeira = pendente<Triagem>();
    const segunda = pendente<Triagem>();
    const {result, a, b} = tocarDuasVezes(primeira.promessa, segunda.promessa);
    const resultados: string[] = [];
    await act(async () => {
      segunda.resolver(servidor('participar'));
      resultados.push(await b);
      primeiraResposta(primeira);
      resultados.push(await a);
    });
    // A chamada antiga, já superada, volta 'obsoleto' (quem chama não avisa nada).
    expect(resultados).toEqual(['ok', 'obsoleto']);
    return result.current.de(base)?.estado;
  }

  it('resposta fora de ordem não sobrescreve o último toque', async () => {
    expect(await doisToques(p => p.resolver(servidor('avaliando')))).toBe('participar');
  });

  it('falha da chamada antiga não reverte o último toque', async () => {
    expect(await doisToques(p => p.rejeitar(new ErroFonte('falhou', 500)))).toBe('participar');
  });

  it('o novo falha antes e o antigo dá certo depois: fica o que o servidor gravou', async () => {
    const primeira = pendente<Triagem>();
    const {result, a, b} = tocarDuasVezes(
      primeira.promessa,
      Promise.reject(new ErroFonte('falhou', 500)),
    );
    const resultados: string[] = [];
    await act(async () => {
      resultados.push(await b);
    });
    // A falha do novo volta ao que estava antes dele: o toque antigo, ainda no ar.
    expect(result.current.de(base)?.estado).toBe('avaliando');
    await act(async () => {
      primeira.resolver(servidor('avaliando'));
      resultados.push(await a);
    });
    expect(resultados).toEqual(['erro', 'ok']);
    expect(result.current.de(base)).toEqual(servidor('avaliando'));
  });

  it('o antigo dá certo enquanto o novo está no ar: obsoleto, a tela fica no novo', async () => {
    const {result, a} = tocarDuasVezes(
      Promise.resolve(servidor('avaliando')),
      pendente<Triagem>().promessa,
    );
    await act(async () => {
      expect(await a).toBe('obsoleto');
    });
    expect(result.current.de(base)?.estado).toBe('participar');
  });

  it('falha ao limpar volta à triagem anterior; 429 vira "limite"', async () => {
    const anterior = servidor('participar');
    const comTriagem = edital({triagem: anterior});
    const limparTriagem = vi
      .fn()
      .mockRejectedValueOnce(new ErroFonte('falhou', 500))
      .mockRejectedValueOnce(new ErroFonte('limite', 429));
    const {result} = montar({limparTriagem});
    const resultados: string[] = [];
    for (let i = 0; i < 2; i++) {
      await act(async () => {
        resultados.push(await result.current.mudar(comTriagem, null));
      });
      expect(result.current.de(comTriagem)).toEqual(anterior);
    }
    expect(resultados).toEqual(['erro', 'limite']);
  });

  it('avisa `aoTriar` quando a API grava a triagem; não ao limpar nem quando ela falha', async () => {
    const aoTriar = vi.fn();
    const triar = vi
      .fn<Fonte['triar']>()
      .mockResolvedValueOnce(servidor('avaliando'))
      .mockRejectedValueOnce(new ErroFonte('falhou', 500));
    const {result} = renderizarHook(() => useTriagem(aoTriar), {triar});
    await act(async () => {
      await result.current.mudar(base, 'avaliando');
    });
    expect(aoTriar).toHaveBeenCalledExactlyOnceWith(base.id_publico);
    await act(async () => {
      await result.current.mudar(base, null);
      await result.current.mudar(base, 'participar');
    });
    expect(aoTriar).toHaveBeenCalledTimes(1);
  });

  it('null limpa a triagem com limparTriagem', async () => {
    const limparTriagem = vi.fn().mockResolvedValue(undefined);
    const comTriagem = edital({triagem: servidor('avaliando')});
    const {result} = montar({limparTriagem});
    await act(async () => {
      expect(await result.current.mudar(comTriagem, null)).toBe('ok');
    });
    expect(limparTriagem).toHaveBeenCalledWith(comTriagem.id_publico);
    expect(result.current.de(comTriagem)).toBeNull();
  });
});
