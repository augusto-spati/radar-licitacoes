// @vitest-environment jsdom
import {cleanup, screen} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import type {AderenciaEmpresa} from '../dados/tipos';
import {edital, fonteFalsa, renderizar} from '../testes/apoio';
import {FilaEditais} from './FilaEditais';
import {PontuacaoAderencia} from './PontuacaoAderencia';

const ENCAIXE: AderenciaEmpresa = {
  pontos: 35,
  estimados: 0,
  baixa_confianca: false,
  criterios: [
    {
      criterio: 'linha_servico',
      rotulo: 'Linha de serviço',
      pontos: 30,
      maximo: 30,
      motivo: 'linha comercial',
      estimado: false,
    },
    {
      criterio: 'geografia',
      rotulo: 'Geografia',
      pontos: 5,
      maximo: 10,
      motivo: '~480 km da base Sede (raio 300 km; distância até o órgão, Limeira)',
      estimado: false,
    },
  ],
  portas: [
    {chave: 'so_consorcio', rotulo: 'Só em consórcio', motivo: 'valor acima do teto', fora: false},
  ],
};

const FORA: AderenciaEmpresa = {
  ...ENCAIXE,
  pontos: 30,
  portas: [
    {chave: 'me_epp', rotulo: 'Fora: exclusivo ME/EPP', motivo: 'edital exclusivo', fora: true},
  ],
};

const SEM_DADOS: AderenciaEmpresa = {
  ...ENCAIXE,
  portas: [],
  estimados: 1,
  baixa_confianca: true,
  criterios: [{...ENCAIXE.criterios[1], estimado: true}],
};

afterEach(cleanup);

describe('PontuacaoAderencia', () => {
  it('mostra a nota de encaixe, as portas e a quebra por critério com o motivo', () => {
    renderizar(<PontuacaoAderencia aderencia={ENCAIXE} />, {fonte: fonteFalsa()});

    expect(screen.getByRole('heading', {name: 'Encaixe com a empresa: 35/100'})).toBeTruthy();
    expect(screen.getByText('Só em consórcio: valor acima do teto')).toBeTruthy();
    expect(screen.getByText('Linha de serviço')).toBeTruthy();
    expect(screen.getByText('30/30')).toBeTruthy();
    expect(screen.getByText('5/10')).toBeTruthy();
    expect(screen.getByText(/distância até o órgão/)).toBeTruthy();
    expect(screen.queryByText(/estimados por falta de dado/)).toBeNull();
    expect(screen.queryByText('baixa confiança')).toBeNull();
  });

  it('mostra a porta fora', () => {
    renderizar(<PontuacaoAderencia aderencia={FORA} />, {fonte: fonteFalsa()});

    expect(screen.getByText('Fora: exclusivo ME/EPP: edital exclusivo')).toBeTruthy();
  });

  it('conta os estimados e marca baixa confiança', () => {
    renderizar(<PontuacaoAderencia aderencia={SEM_DADOS} />, {fonte: fonteFalsa()});

    expect(screen.getByText('1 de 1 critérios estimados por falta de dado')).toBeTruthy();
    expect(screen.getByText('baixa confiança')).toBeTruthy();
    expect(screen.getByText('Geografia (estimado)')).toBeTruthy();
  });
});

describe('FilaEditais com encaixe', () => {
  const agora = new Date('2026-11-26T12:00:00-03:00');
  const mostrar = (aderencia?: AderenciaEmpresa) =>
    renderizar(
      <FilaEditais
        editais={[edital({aderencia})]}
        agora={agora}
        comAderencia
        selecionado={null}
        hrefDe={() => '/x'}
      />,
      {fonte: fonteFalsa()},
    );
  const corDoSelo = (texto: string) =>
    screen.getByText(texto).closest('[data-color]')?.getAttribute('data-color');

  it('mostra o número do encaixe quando a API manda', () => {
    mostrar(ENCAIXE);

    expect(corDoSelo('encaixe 35')).toBe('blue');
  });

  it('com porta fora, o número diz "fora" e fica vermelho', () => {
    mostrar(FORA);

    expect(corDoSelo('encaixe 30 · fora')).toBe('red');
  });

  it('sem encaixe, nada muda na linha', () => {
    mostrar();

    expect(screen.queryByText(/encaixe/)).toBeNull();
  });
});
