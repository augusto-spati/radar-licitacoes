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

/**
 * Dois toques seguidos (Valor, depois Local) com o PUT do primeiro ainda no ar. O servidor
 * falso guarda o que cada PUT mandou, na ordem em que ele RESPONDE.
 */
async function doisToques() {
  const respostas = [pendente<void>(), pendente<void>()];
  const noServidor: Criterio[][] = [];
  const salvar = vi.fn(async (prioridade: Criterio[]) => {
    await respostas[salvar.mock.calls.length - 1]!.promessa;
    noServidor.push(prioridade);
    return guardada(prioridade);
  });
  const tela = await montar({preferencias: async () => guardada(TODOS), salvarPrioridade: salvar});
  let ra!: Promise<string>;
  let rb!: Promise<string>;
  act(() => {
    ra = tela.result.current.porEmPrimeiro('valor');
    rb = tela.result.current.porEmPrimeiro('local');
  });
  return {...tela, respostas, noServidor, salvar, ra, rb};
}

/** Libera (ou derruba) uma resposta do servidor falso e devolve o resultado do toque. */
async function responder(acao: () => void, toque: Promise<string>) {
  await act(async () => {
    acao();
    await toque;
  });
  return toque;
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

  it('dois toques: o segundo PUT só sai depois do primeiro e manda a última ordem', async () => {
    const {result, respostas, noServidor, salvar, ra, rb} = await doisToques();
    expect(result.current.ordem).toEqual(final);
    await act(async () => {
      await Promise.resolve();
    });
    expect(salvar).toHaveBeenCalledTimes(1);
    expect(salvar).toHaveBeenLastCalledWith(['valor', 'prazo', 'aderencia', 'local']);
    await responder(() => respostas[0]!.resolver(), ra);
    expect(await ra).toBe('obsoleto');
    expect(result.current.ordem).toEqual(final);
    expect(salvar).toHaveBeenCalledTimes(2);
    expect(salvar).toHaveBeenLastCalledWith(final);
    await responder(() => respostas[1]!.resolver(), rb);
    expect(await rb).toBe('ok');
    expect(noServidor).toEqual([['valor', 'prazo', 'aderencia', 'local'], final]);
    expect(noServidor.at(-1)).toEqual(final);
    expect(result.current.ordem).toEqual(final);
  });

  it('dois toques com a resposta do segundo liberada antes: o servidor ainda termina com a última', async () => {
    const {result, respostas, noServidor, salvar, ra, rb} = await doisToques();
    // A "resposta" do segundo fica pronta antes da do primeiro: como ele só sai depois,
    // não ultrapassa o primeiro no servidor.
    respostas[1]!.resolver();
    await act(async () => {
      await Promise.resolve();
    });
    expect(salvar).toHaveBeenCalledTimes(1);
    await act(async () => {
      respostas[0]!.resolver();
      await Promise.all([ra, rb]);
    });
    expect(await ra).toBe('obsoleto');
    expect(await rb).toBe('ok');
    expect(noServidor.at(-1)).toEqual(final);
    expect(result.current.ordem).toEqual(final);
  });

  it('falha do PUT antigo não reverte o último toque, e o último ainda é enviado', async () => {
    const {result, respostas, noServidor, salvar, ra, rb} = await doisToques();
    await responder(() => respostas[0]!.rejeitar(new ErroFonte('A API respondeu 500', 500)), ra);
    expect(await ra).toBe('obsoleto');
    expect(result.current.ordem).toEqual(final);
    expect(salvar).toHaveBeenLastCalledWith(final);
    await responder(() => respostas[1]!.resolver(), rb);
    expect(await rb).toBe('ok');
    expect(noServidor).toEqual([final]);
  });

  it('falha do último PUT volta à ordem que o servidor guardou e avisa "limite" no 429', async () => {
    const {result, respostas, ra, rb} = await doisToques();
    await responder(() => respostas[0]!.resolver(), ra);
    await responder(() => respostas[1]!.rejeitar(new ErroFonte('A API respondeu 429', 429)), rb);
    expect(await rb).toBe('limite');
    // O primeiro PUT deu certo: é a ordem dele que o servidor tem.
    expect(result.current.ordem).toEqual(['valor', 'prazo', 'aderencia', 'local']);
  });

  it('PUT abortado no prazo vira "erro", volta à ordem guardada e a fila segue', async () => {
    const pendurado = pendente<Preferencias>();
    const salvar = vi
      .fn()
      .mockReturnValueOnce(pendurado.promessa)
      .mockImplementationOnce(async (p: Criterio[]) => guardada(p));
    const {result} = await montar({
      preferencias: async () => guardada(inicial),
      salvarPrioridade: salvar,
    });
    let primeiro!: Promise<string>;
    act(() => {
      primeiro = result.current.porEmPrimeiro('valor');
    });
    // O que o fonteApi faz quando o prazo do PUT estoura.
    const r = await responder(
      () => pendurado.rejeitar(new ErroFonte('Sem conexão com a API: TimeoutError')),
      primeiro,
    );
    expect(await r).toBe('erro');
    expect(result.current.ordem).toEqual(inicial);
    let segundo = '';
    await act(async () => {
      segundo = await result.current.porEmPrimeiro('prazo');
    });
    expect(segundo).toBe('ok');
    expect(salvar).toHaveBeenCalledTimes(2);
    expect(result.current.ordem).toEqual(['prazo', 'local', 'aderencia', 'valor']);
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
