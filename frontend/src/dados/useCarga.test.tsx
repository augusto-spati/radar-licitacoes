// @vitest-environment jsdom
import {act, renderHook, waitFor} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {useCarga} from './useCarga';

describe('useCarga', () => {
  it('inativo fica carregando e não chama carregar; ativo carrega', async () => {
    const carregar = vi.fn().mockResolvedValue('dados');
    const {result, rerender} = renderHook(({ativo}) => useCarga(carregar, 'k', ativo), {
      initialProps: {ativo: false},
    });
    expect(result.current.carga).toEqual({estado: 'carregando'});
    expect(carregar).not.toHaveBeenCalled();
    rerender({ativo: true});
    await waitFor(() => expect(result.current.carga).toEqual({estado: 'pronto', dados: 'dados'}));
    expect(carregar).toHaveBeenCalledTimes(1);
  });

  it('mudar só o suave mantém os dados com atualizando; mudar a chave volta a carregando', async () => {
    const carregar = vi.fn<() => Promise<string>>();
    carregar.mockResolvedValueOnce('a');
    const {result, rerender} = renderHook(({chave, suave}) => useCarga(carregar, chave, true, suave), {
      initialProps: {chave: 'k', suave: '1'},
    });
    await waitFor(() => expect(result.current.carga).toEqual({estado: 'pronto', dados: 'a'}));
    expect(result.current.atualizando).toBe(false);
    let liberar!: (v: string) => void;
    carregar.mockReturnValueOnce(new Promise(ok => (liberar = ok)));
    rerender({chave: 'k', suave: '2'});
    expect(result.current.carga).toEqual({estado: 'pronto', dados: 'a'});
    expect(result.current.atualizando).toBe(true);
    await act(async () => liberar('b'));
    expect(result.current.carga).toEqual({estado: 'pronto', dados: 'b'});
    expect(result.current.atualizando).toBe(false);
    carregar.mockReturnValueOnce(new Promise(() => {}));
    rerender({chave: 'outra', suave: '2'});
    expect(result.current.carga).toEqual({estado: 'carregando'});
  });
});
