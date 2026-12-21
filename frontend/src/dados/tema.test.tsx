// @vitest-environment jsdom
import {act, cleanup, renderHook} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {ROTULOS_TEMA, ehTema, useTemaGuardado} from './tema';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

describe('tema', () => {
  it('sem escolha guardada vale o do sistema', () => {
    const {result} = renderHook(() => useTemaGuardado());
    expect(result.current.tema).toBe('system');
  });

  it('mudar troca o tema e guarda a escolha neste navegador', () => {
    const {result} = renderHook(() => useTemaGuardado());
    act(() => result.current.mudar('dark'));
    expect(result.current.tema).toBe('dark');
    expect(localStorage.getItem('radar.tema')).toBe('dark');
    // Quem abre de novo encontra a escolha.
    expect(renderHook(() => useTemaGuardado()).result.current.tema).toBe('dark');
  });

  it('valor estranho guardado é ignorado', () => {
    localStorage.setItem('radar.tema', 'roxo');
    expect(renderHook(() => useTemaGuardado()).result.current.tema).toBe('system');
  });

  it('com o armazenamento bloqueado a troca vale até fechar a aba, sem erro', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('bloqueado');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('bloqueado');
    });
    const {result} = renderHook(() => useTemaGuardado());
    expect(result.current.tema).toBe('system');
    act(() => result.current.mudar('light'));
    expect(result.current.tema).toBe('light');
  });

  it('os três temas têm rótulo e só eles são aceitos', () => {
    expect(Object.keys(ROTULOS_TEMA)).toEqual(['system', 'light', 'dark']);
    expect(ehTema('dark')).toBe(true);
    expect(ehTema('escuro')).toBe(false);
    expect(ehTema(null)).toBe(false);
  });
});
