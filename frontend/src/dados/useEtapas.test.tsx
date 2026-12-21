// @vitest-environment jsdom
import {act} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {pendente, renderizarHook} from '../testes/apoio';
import type {Fonte} from './fonte';
import {ErroFonte} from './fonteApi';
import type {Acompanhamento} from './tipos';
import {type Mudanca, useEtapas} from './useEtapas';

const ID = 'pncp~1';
const gravada = (parcial: Partial<Acompanhamento> = {}): Acompanhamento => ({
  etapa: 'proposta_enviada',
  resultado: null,
  motivo: null,
  observacao: null,
  alterado_por: 'ana',
  alterado_em: '2026-11-28T10:15:00-03:00',
  ...parcial,
});
const PROPOSTA = gravada();
const VENCEMOS = gravada({etapa: 'resultado', resultado: 'vencemos'});
const falha = () => new ErroFonte('falhou', 500);

// Dois toques seguidos no mesmo edital sem etapa: "Proposta enviada" e logo o `segundo`
// ("Vencemos", ou `null` para desfazer). Cada resposta fica na mão do teste; `tela()` é a etapa
// que o edital mostra.
function tocarDuasVezes(segundo: Mudanca = {etapa: 'resultado', resultado: 'vencemos'}) {
  const primeira = pendente<Acompanhamento>();
  const segunda = pendente<Acompanhamento>();
  const marcarEtapa = vi
    .fn<Fonte['marcarEtapa']>()
    .mockReturnValueOnce(primeira.promessa)
    .mockReturnValueOnce(segunda.promessa);
  const limparEtapa = () => segunda.promessa.then(() => undefined);
  const {result} = renderizarHook(() => useEtapas(), {marcarEtapa, limparEtapa});
  let a!: Promise<string>;
  let b!: Promise<string>;
  act(() => {
    a = result.current.mudar(ID, null, {etapa: 'proposta_enviada'});
    b = result.current.mudar(ID, null, segundo);
  });
  const tela = () => result.current.de(ID, null);
  /** Solta as respostas na ordem dada e devolve o que cada toque respondeu a quem chamou. */
  const responder = async (...passos: Array<() => Promise<string>>) => {
    const resultados: string[] = [];
    for (const passo of passos) {
      await act(async () => {
        resultados.push(await passo());
      });
    }
    return resultados;
  };
  return {
    tela,
    responder,
    antigoDaCerto: () => (primeira.resolver(PROPOSTA), a),
    antigoFalha: () => (primeira.rejeitar(falha()), a),
    novoDaCerto: () => (segunda.resolver(VENCEMOS), b),
    novoFalha: () => (segunda.rejeitar(falha()), b),
  };
}

describe('useEtapas', () => {
  it('mostra na hora, grava e fica com o que o servidor devolveu', async () => {
    const {result} = renderizarHook(() => useEtapas(), {marcarEtapa: async () => PROPOSTA});
    let fim!: Promise<string>;
    act(() => {
      fim = result.current.mudar(ID, null, {etapa: 'proposta_enviada'});
    });
    expect(result.current.de(ID, null)).toMatchObject({etapa: 'proposta_enviada', alterado_por: ''});
    await act(async () => {
      expect(await fim).toBe('ok');
    });
    expect(result.current.de(ID, null)).toEqual(PROPOSTA);
  });

  it.each([
    [500, 'erro'],
    [429, 'limite'],
    [409, 'conflito'],
  ])('falha %i volta à etapa que valia e devolve "%s"', async (status, esperado) => {
    const recusar = () => Promise.reject(new ErroFonte('recusou', status));
    const {result} = renderizarHook(() => useEtapas(), {marcarEtapa: recusar, limparEtapa: recusar});
    for (const mudanca of [{etapa: 'resultado', resultado: 'vencemos'} as const, null]) {
      let r = '';
      await act(async () => {
        r = await result.current.mudar(ID, PROPOSTA, mudanca);
      });
      expect(r).toBe(esperado);
      expect(result.current.de(ID, PROPOSTA)).toEqual(PROPOSTA);
    }
  });

  it('a resposta do toque antigo chega depois (os dois dão certo): vale o novo', async () => {
    const {tela, responder, novoDaCerto, antigoDaCerto} = tocarDuasVezes();
    expect(await responder(novoDaCerto, antigoDaCerto)).toEqual(['ok', 'obsoleto']);
    expect(tela()).toEqual(VENCEMOS);
  });

  it('o novo falha e o antigo dá certo depois: a tela fica com o que o servidor gravou', async () => {
    const {tela, responder, novoFalha, antigoDaCerto} = tocarDuasVezes();
    expect(await responder(novoFalha)).toEqual(['erro']);
    // A falha do novo volta ao toque antigo, ainda no ar; nunca à etapa de antes dos dois.
    expect(tela()).toMatchObject({etapa: 'proposta_enviada'});
    expect(await responder(antigoDaCerto)).toEqual(['ok']);
    expect(tela()).toEqual(PROPOSTA);
  });

  it('o antigo dá certo com o novo no ar, e o novo falha: fica o do antigo', async () => {
    const {tela, responder, antigoDaCerto, novoFalha} = tocarDuasVezes();
    expect(await responder(antigoDaCerto)).toEqual(['obsoleto']);
    expect(tela()).toMatchObject({etapa: 'resultado'});
    expect(await responder(novoFalha)).toEqual(['erro']);
    expect(tela()).toEqual(PROPOSTA);
  });

  it('desfazer no ar enquanto o toque antigo dá certo: a tela continua sem etapa', async () => {
    const {tela, responder, antigoDaCerto, novoDaCerto} = tocarDuasVezes(null);
    expect(await responder(antigoDaCerto)).toEqual(['obsoleto']);
    expect(tela()).toBeNull();
    expect(await responder(novoDaCerto)).toEqual(['ok']);
    expect(tela()).toBeNull();
  });

  it.each([
    ['o novo primeiro', ['novoFalha', 'antigoFalha'], ['erro', 'erro']],
    ['o antigo primeiro', ['antigoFalha', 'novoFalha'], ['obsoleto', 'erro']],
  ] as const)('os dois falham (%s): volta à etapa de antes dos dois', async (_, ordem, esperado) => {
    const toques = tocarDuasVezes();
    expect(await toques.responder(...ordem.map(nome => toques[nome]))).toEqual(esperado);
    expect(toques.tela()).toBeNull();
  });
});
