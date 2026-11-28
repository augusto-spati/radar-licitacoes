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

  it('resposta suave atrasada não aparece depois de trocar a chave nem de outra ordem', async () => {
    const respostas: ((v: string) => void)[] = [];
    const carregar = vi.fn(() => new Promise<string>(ok => respostas.push(ok)));
    const {result, rerender} = renderHook(
      ({chave, suave, ativo}) => useCarga(carregar, chave, ativo, suave),
      {initialProps: {chave: 'k', suave: '', ativo: false}},
    );
    // Ativa junto com a ordem: sem dados ainda, é carregando e não atualizando.
    rerender({chave: 'k', suave: 'A', ativo: true});
    expect(result.current).toMatchObject({carga: {estado: 'carregando'}, atualizando: false});
    await act(async () => respostas[0]!('a'));
    rerender({chave: 'k', suave: 'B', ativo: true});
    rerender({chave: 'k', suave: 'C', ativo: true});
    await act(async () => respostas[2]!('c'));
    await act(async () => respostas[1]!('b'));
    expect(result.current).toMatchObject({carga: {estado: 'pronto', dados: 'c'}, atualizando: false});
    rerender({chave: 'k', suave: 'D', ativo: true});
    rerender({chave: 'outra', suave: 'D', ativo: true});
    expect(result.current.carga).toEqual({estado: 'carregando'});
    await act(async () => respostas[3]!('d'));
    expect(result.current.carga).toEqual({estado: 'carregando'});
    await act(async () => respostas[4]!('outra'));
    expect(result.current.carga).toEqual({estado: 'pronto', dados: 'outra'});
  });
});
