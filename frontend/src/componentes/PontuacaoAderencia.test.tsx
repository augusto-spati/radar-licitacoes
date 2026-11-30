// @vitest-environment jsdom
import {cleanup, screen} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import type {AderenciaEmpresa} from '../dados/tipos';
import {edital, fonteFalsa, renderizar} from '../testes/apoio';
import {CartaoEdital} from './CartaoEdital';
import {PontuacaoAderencia} from './PontuacaoAderencia';

const ADERENCIA: AderenciaEmpresa = {
  pontos: 72,
  criterios: [
    {
      criterio: 'linha_servico',
      rotulo: 'Linha de serviço',
      pontos: 30,
      maximo: 30,
      motivo: 'serviços comerciais e hidrometria (termo “religa”)',
    },
    {
      criterio: 'geografia',
      rotulo: 'Geografia',
      pontos: 5,
      maximo: 10,
      motivo: '~480 km da base Sede (raio 300 km): até o dobro do raio',
    },
  ],
  portas: [
    {chave: 'so_consorcio', rotulo: 'Só em consórcio', motivo: 'valor acima do teto', fora: false},
  ],
};

afterEach(cleanup);

describe('PontuacaoAderencia', () => {
  it('mostra a nota, as portas e a quebra por critério com o motivo', () => {
    renderizar(<PontuacaoAderencia aderencia={ADERENCIA} />, {fonte: fonteFalsa()});

    expect(screen.getByRole('heading', {name: 'Aderência à empresa: 72/100'})).toBeTruthy();
    expect(screen.getByText('Só em consórcio: valor acima do teto')).toBeTruthy();
    expect(screen.getByText('Linha de serviço')).toBeTruthy();
    expect(screen.getByText('30/30')).toBeTruthy();
    expect(screen.getByText('5/10')).toBeTruthy();
    expect(screen.getByText(/até o dobro do raio/)).toBeTruthy();
  });
});

describe('CartaoEdital com aderência', () => {
  const agora = new Date('2026-11-26T12:00:00-03:00');

  it('mostra o número da aderência quando a API manda', () => {
    renderizar(<CartaoEdital edital={edital({aderencia: ADERENCIA})} href="/x" agora={agora} />, {
      fonte: fonteFalsa(),
    });

    expect(screen.getByText('aderência 72')).toBeTruthy();
  });

  it('sem aderência, nada muda no cartão', () => {
    renderizar(<CartaoEdital edital={edital()} href="/x" agora={agora} />, {fonte: fonteFalsa()});

    expect(screen.queryByText(/aderência/)).toBeNull();
  });
});
