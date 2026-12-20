// @vitest-environment jsdom
import {cleanup, fireEvent, renderHook} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {useAtalhosTriagem} from './useAtalhosTriagem';

const IDS = ['pncp~1', 'pncp~2', 'pncp~3'];

function montar(ids: readonly string[], selecionado: string | null, comAdiar = true) {
  const aoSelecionar = vi.fn<(id: string) => void>();
  const aoTriar = vi.fn();
  const aoAdiar = vi.fn();
  renderHook(() =>
    useAtalhosTriagem({
      ids,
      selecionado,
      aoSelecionar,
      aoTriar,
      aoAdiar: comAdiar ? aoAdiar : undefined,
    }),
  );
  return {aoSelecionar, aoTriar, aoAdiar};
}

const tecla = (key: string, alvo: Element | Document = document) => fireEvent.keyDown(alvo, {key});

describe('useAtalhosTriagem', () => {
  afterEach(() => {
    cleanup();
    document.body.replaceChildren();
  });

  it('j anda para o próximo e k para o anterior', () => {
    const {aoSelecionar, aoTriar} = montar(IDS, 'pncp~2');
    tecla('j');
    expect(aoSelecionar).toHaveBeenLastCalledWith('pncp~3');
    tecla('k');
    expect(aoSelecionar).toHaveBeenLastCalledWith('pncp~1');
    expect(aoSelecionar).toHaveBeenCalledTimes(2);
    expect(aoTriar).not.toHaveBeenCalled();
  });

  it('tecla segurada (keydown repetido) tria uma vez só', () => {
    const {aoTriar} = montar(IDS, 'pncp~1');
    tecla('n');
    fireEvent.keyDown(document, {key: 'n', repeat: true});
    fireEvent.keyDown(document, {key: 'n', repeat: true});
    expect(aoTriar).toHaveBeenCalledTimes(1);
    expect(aoTriar).toHaveBeenLastCalledWith('nao_vamos');
  });

  it('sem `aoTriar` (edital com etapa registrada) P, A e N não fazem nada; J e K andam', () => {
    const aoSelecionar = vi.fn<(id: string) => void>();
    renderHook(() => useAtalhosTriagem({ids: IDS, selecionado: 'pncp~1', aoSelecionar}));
    // Sem quem trie, a tecla não é atalho: o evento nem é consumido.
    for (const key of ['p', 'a', 'n']) expect(tecla(key)).toBe(true);
    tecla('j');
    expect(aoSelecionar).toHaveBeenCalledExactlyOnceWith('pncp~2');
    cleanup();

    // Com quem trie, a tecla é atalho e o evento é consumido.
    const {aoTriar} = montar(IDS, 'pncp~1');
    expect(tecla('p')).toBe(false);
    expect(aoTriar).toHaveBeenCalledExactlyOnceWith('participar');
  });

  it('d adia o marcado, uma vez só com a tecla segurada', () => {
    const {aoAdiar, aoTriar, aoSelecionar} = montar(IDS, 'pncp~2');
    tecla('d');
    fireEvent.keyDown(document, {key: 'd', repeat: true});
    fireEvent.keyDown(document, {key: 'd', repeat: true});
    expect(aoAdiar).toHaveBeenCalledTimes(1);
    tecla('D');
    expect(aoAdiar).toHaveBeenCalledTimes(2);
    expect(aoTriar).not.toHaveBeenCalled();
    expect(aoSelecionar).not.toHaveBeenCalled();
  });

  it('d não faz nada sem marcado, sem "ver depois" (edital triado) nem num campo de texto', () => {
    const semMarcado = montar(IDS, null);
    tecla('d');
    expect(semMarcado.aoAdiar).not.toHaveBeenCalled();
    cleanup();

    const triado = montar(IDS, 'pncp~2', false);
    tecla('d');
    expect(triado.aoAdiar).not.toHaveBeenCalled();
    cleanup();

    const noCampo = montar(IDS, 'pncp~2');
    const campo = document.body.appendChild(document.createElement('textarea'));
    tecla('d', campo);
    expect(noCampo.aoAdiar).not.toHaveBeenCalled();
  });

  it('k no primeiro e j no último não fazem nada', () => {
    const primeiro = montar(IDS, 'pncp~1');
    tecla('k');
    expect(primeiro.aoSelecionar).not.toHaveBeenCalled();
    cleanup();

    const ultimo = montar(IDS, 'pncp~3');
    tecla('j');
    expect(ultimo.aoSelecionar).not.toHaveBeenCalled();
  });

  it('sem marcado, j vai para o primeiro e as teclas de triagem não fazem nada', () => {
    const {aoSelecionar, aoTriar} = montar(IDS, null);
    tecla('j');
    expect(aoSelecionar).toHaveBeenCalledExactlyOnceWith('pncp~1');
    for (const key of ['p', 'a', 'n']) tecla(key);
    expect(aoTriar).not.toHaveBeenCalled();
  });

  it.each([
    ['n', 'nao_vamos'],
    ['p', 'participar'],
    ['a', 'avaliando'],
  ])('%s chama aoTriar("%s")', (key, estado) => {
    const {aoSelecionar, aoTriar} = montar(IDS, 'pncp~2');
    tecla(key);
    expect(aoTriar).toHaveBeenCalledExactlyOnceWith(estado);
    expect(aoSelecionar).not.toHaveBeenCalled();
  });

  it('a tecla maiúscula vale igual; com Ctrl não vale', () => {
    const {aoTriar} = montar(IDS, 'pncp~2');
    fireEvent.keyDown(document, {key: 'n', ctrlKey: true});
    expect(aoTriar).not.toHaveBeenCalled();
    tecla('N');
    expect(aoTriar).toHaveBeenCalledExactlyOnceWith('nao_vamos');
  });

  it('lista vazia não chama nada', () => {
    const {aoSelecionar, aoTriar} = montar([], null);
    for (const key of ['j', 'k', 'p', 'a', 'n']) tecla(key);
    expect(aoSelecionar).not.toHaveBeenCalled();
    expect(aoTriar).not.toHaveBeenCalled();
  });

  it('com o foco num campo de texto as teclas não fazem nada', () => {
    const {aoSelecionar, aoTriar} = montar(IDS, 'pncp~2');
    const campo = document.body.appendChild(document.createElement('input'));
    for (const key of ['j', 'k', 'n']) tecla(key, campo);
    expect(aoSelecionar).not.toHaveBeenCalled();
    expect(aoTriar).not.toHaveBeenCalled();
  });

  it('desmontado, não escuta mais', () => {
    const {aoTriar} = montar(IDS, 'pncp~2');
    cleanup();
    tecla('n');
    expect(aoTriar).not.toHaveBeenCalled();
  });
});
