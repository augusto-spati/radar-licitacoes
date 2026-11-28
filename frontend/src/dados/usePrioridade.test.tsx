// @vitest-environment jsdom
import {act, waitFor} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {pendente, renderizarHook} from '../testes/apoio';
import type {Fonte} from './fonte';
import {ErroFonte} from './fonteApi';
import type {Criterio, Preferencias} from './tipos';
import {usePrioridade} from './usePrioridade';

const TODOS: Criterio[] = ['prazo', 'aderencia', 'valor', 'local'];
const guardada = (prioridade: Criterio[], disponiveis: Criterio[] = TODOS): Preferencias => ({
  prioridade,
  disponiveis,
});

async function montar(parcial: Partial<Fonte>) {
  const tela = renderizarHook(() => usePrioridade(), parcial);
  await waitFor(() => expect(tela.result.current.estado).not.toBe('carregando'));
  return tela;
}

const inicial: Criterio[] = ['local', 'prazo', 'aderencia', 'valor'];
const final: Criterio[] = ['local', 'valor', 'prazo', 'aderencia'];

/** Dois toques seguidos (Valor, depois Local); o PUT do segundo já respondeu, o do primeiro não. */
async function doisToques() {
  const a = pendente<Preferencias>();
  const b = pendente<Preferencias>();
  const tela = await montar({
    preferencias: async () => guardada(TODOS),
    salvarPrioridade: vi.fn().mockReturnValueOnce(a.promessa).mockReturnValueOnce(b.promessa),
  });
  let ra!: Promise<string>;
  let rb!: Promise<string>;
  act(() => {
    ra = tela.result.current.porEmPrimeiro('valor');
    rb = tela.result.current.porEmPrimeiro('local');
  });
  await act(async () => {
    b.resolver(guardada(final));
    await rb;
  });
  return {...tela, a, ra};
}

describe('usePrioridade', () => {
  it('expõe só os disponíveis, na ordem do usuário', async () => {
    const {result} = await montar({
      preferencias: async () =>
        guardada(['local', 'aderencia', 'prazo', 'valor'], ['prazo', 'valor', 'local']),
    });
    expect(result.current.estado).toBe('pronto');
    expect(result.current.ordem).toEqual(['local', 'prazo', 'valor']);
  });

  it('porEmPrimeiro muda a ordem antes de o PUT responder e salva a ordem completa', async () => {
    const espera = pendente<Preferencias>();
    const salvar = vi.fn().mockReturnValue(espera.promessa);
    const {result} = await montar({
      preferencias: async () => guardada(inicial),
      salvarPrioridade: salvar,
    });
    let resultado!: Promise<string>;
    act(() => {
      resultado = result.current.porEmPrimeiro('valor');
    });
    expect(result.current.ordem).toEqual(['valor', 'local', 'prazo', 'aderencia']);
    expect(salvar).toHaveBeenCalledWith(['valor', 'local', 'prazo', 'aderencia']);
    await act(async () => {
      espera.resolver(guardada(['valor', 'local', 'prazo', 'aderencia']));
      await resultado;
    });
    expect(await resultado).toBe('ok');
    expect(result.current.ordem).toEqual(['valor', 'local', 'prazo', 'aderencia']);
  });

  it('erro volta à ordem anterior e devolve "erro"; 429 devolve "limite"', async () => {
    const {result} = await montar({
      preferencias: async () => guardada(inicial),
      salvarPrioridade: vi
        .fn()
        .mockRejectedValueOnce(new ErroFonte('A API respondeu 500', 500))
        .mockRejectedValueOnce(new ErroFonte('A API respondeu 429', 429)),
    });
    let r = '';
    await act(async () => {
      r = await result.current.porEmPrimeiro('valor');
    });
    expect(r).toBe('erro');
    expect(result.current.ordem).toEqual(inicial);
    await act(async () => {
      r = await result.current.porEmPrimeiro('valor');
    });
    expect(r).toBe('limite');
    expect(result.current.ordem).toEqual(inicial);
  });

  it('resposta fora de ordem não sobrescreve o último toque', async () => {
    const {result, a, ra} = await doisToques();
    await act(async () => {
      a.resolver(guardada(['valor', 'prazo', 'aderencia', 'local']));
      await ra;
    });
    expect(await ra).toBe('obsoleto');
    expect(result.current.ordem).toEqual(final);
  });

  it('falha da chamada antiga não reverte o último toque', async () => {
    const {result, a, ra} = await doisToques();
    await act(async () => {
      a.rejeitar(new ErroFonte('A API respondeu 500', 500));
      await ra;
    });
    expect(await ra).toBe('obsoleto');
    expect(result.current.ordem).toEqual(final);
  });

  it('o primeiro devolve "nada" sem chamar salvarPrioridade', async () => {
    const salvar = vi.fn();
    const {result} = await montar({
      preferencias: async () => guardada(inicial),
      salvarPrioridade: salvar,
    });
    let r = '';
    await act(async () => {
      r = await result.current.porEmPrimeiro('local');
    });
    expect(r).toBe('nada');
    expect(salvar).not.toHaveBeenCalled();
  });

  it('falha ao carregar deixa "indisponivel" e ordem vazia', async () => {
    const {result} = await montar({
      preferencias: async () => {
        throw new ErroFonte('A API respondeu 500', 500);
      },
    });
    expect(result.current.estado).toBe('indisponivel');
    expect(result.current.ordem).toEqual([]);
  });
});
