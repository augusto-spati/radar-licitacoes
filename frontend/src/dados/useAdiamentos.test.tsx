// @vitest-environment jsdom
import {act} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {edital, pendente, renderizarHook} from '../testes/apoio';
import type {Fonte} from './fonte';
import {ErroFonte} from './fonteApi';
import type {Adiamento} from './tipos';
import {useAdiamentos} from './useAdiamentos';

const livre = edital();
const jaAdiado = edital({adiado_ate: '2026-12-10'});
const montar = (parcial: Partial<Fonte> = {}) => renderizarHook(() => useAdiamentos(), parcial);
const recusar = (status: number) => () => Promise.reject(new ErroFonte('recusou', status));

describe('useAdiamentos', () => {
  it('sem toque vale o que veio da API e nada foi adiado aqui', () => {
    const {result} = montar();
    expect(result.current.de(livre)).toBeNull();
    expect(result.current.de(jaAdiado)).toBe('2026-12-10');
    expect(result.current.aqui(jaAdiado)).toBeNull();
  });

  it('adiar mostra na hora, grava e fica; desfazer limpa', async () => {
    const espera = pendente<Adiamento>();
    const adiar = vi.fn<Fonte['adiar']>(() => espera.promessa);
    const desfazerAdiar = vi.fn<Fonte['desfazerAdiar']>(async () => undefined);
    const {result} = montar({adiar, desfazerAdiar});
    let fim!: Promise<string>;
    act(() => {
      fim = result.current.mudar(livre, '2026-12-03');
    });
    expect(result.current.de(livre)).toBe('2026-12-03');
    expect(result.current.aqui(livre)).toBe('2026-12-03');
    await act(async () => {
      espera.resolver({ate: '2026-12-03', por: 'ana', em: '2026-11-26T12:00:00-03:00'});
      expect(await fim).toBe('ok');
    });
    expect(adiar).toHaveBeenCalledExactlyOnceWith(livre.id_publico, '2026-12-03');

    await act(async () => {
      expect(await result.current.mudar(livre, null)).toBe('ok');
    });
    expect(desfazerAdiar).toHaveBeenCalledExactlyOnceWith(livre.id_publico);
    expect(result.current.de(livre)).toBeNull();
    expect(result.current.aqui(livre)).toBeNull();
  });

  it.each([
    [500, 'erro'],
    [422, 'erro'],
    [429, 'limite'],
    [409, 'triado'],
  ])('falha %i volta ao que era e devolve "%s"', async (status, esperado) => {
    const {result} = montar({adiar: recusar(status)});
    let r = '';
    await act(async () => {
      r = await result.current.mudar(jaAdiado, '2026-12-20');
    });
    expect(r).toBe(esperado);
    expect(result.current.de(jaAdiado)).toBe('2026-12-10');
  });

  it('esquecer tira o adiamento da tela, mesmo o que veio da API e o que ainda está no ar', async () => {
    const espera = pendente<Adiamento>();
    const {result} = montar({adiar: () => espera.promessa});
    act(() => result.current.esquecer(jaAdiado.id_publico));
    expect(result.current.de(jaAdiado)).toBeNull();
    expect(result.current.aqui(jaAdiado)).toBeNull();

    // Um "ver depois" no ar quando o servidor apagou o adiamento: a falha dele não repõe nada.
    let noAr!: Promise<string>;
    act(() => {
      noAr = result.current.mudar(livre, '2026-12-03');
    });
    act(() => result.current.esquecer(livre.id_publico));
    await act(async () => {
      espera.rejeitar(new ErroFonte('falhou', 500));
      expect(await noAr).toBe('obsoleto');
    });
    expect(result.current.de(livre)).toBeNull();
  });

  it('a resposta de um toque antigo não mexe na tela', async () => {
    const primeira = pendente<Adiamento>();
    const adiar = vi
      .fn<Fonte['adiar']>()
      .mockReturnValueOnce(primeira.promessa)
      .mockResolvedValueOnce({ate: '2026-12-10', por: 'ana', em: '2026-11-26T12:00:00-03:00'});
    const {result} = montar({adiar});
    let antigo!: Promise<string>;
    act(() => {
      antigo = result.current.mudar(livre, '2026-12-03');
    });
    await act(async () => {
      expect(await result.current.mudar(livre, '2026-12-10')).toBe('ok');
    });
    await act(async () => {
      primeira.rejeitar(new ErroFonte('falhou', 500));
      expect(await antigo).toBe('obsoleto');
    });
    expect(result.current.de(livre)).toBe('2026-12-10');
  });
});
