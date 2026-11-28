// @vitest-environment jsdom
import {renderHook, waitFor} from '@testing-library/react';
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
});
