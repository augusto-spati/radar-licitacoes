// @vitest-environment jsdom
import {cleanup, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import type {Proposta} from '../dados/tipos';
import {PropostasLicitacao} from './PropostasLicitacao';

afterEach(cleanup);

const proposta = (parcial: Partial<Proposta>): Proposta => ({
  lote: '1',
  posicao: 1,
  proponente: 'POTENCIAL PLUS SERVICOS E INFRAESTRUTURA LTDA',
  cnpj: null,
  valor: '3000000.00',
  situacao: 'vencedora',
  valor_estimado: '5044153.20',
  desconto: '0.4053',
  ...parcial,
});

describe('PropostasLicitacao', () => {
  it('sem propostas não mostra nada', () => {
    const {container} = render(<PropostasLicitacao propostas={[]} />);
    expect(container.textContent).toBe('');
  });

  it('lista as proponentes com posição, valor, desconto e a vencedora marcada', () => {
    render(
      <PropostasLicitacao
        propostas={[
          proposta({}),
          proposta({
            posicao: 2,
            proponente: 'ATEXARA TECNOLOGIA E SOLUCOES LTDA',
            valor: '50000000.00',
            situacao: 'participante',
            desconto: '-8.9125',
          }),
        ]}
      />,
    );
    expect(screen.getByRole('heading', {name: 'Propostas desta licitação'})).toBeTruthy();
    expect(screen.getByText('vencedora')).toBeTruthy();
    expect(screen.getByText('41%')).toBeTruthy();
    expect(screen.getByText('R$ 3,00 mi')).toBeTruthy();
    expect(screen.getByText('acima do estimado')).toBeTruthy();
    expect(screen.getByText('2º')).toBeTruthy();
    // Um lote só: sem a coluna "Lote".
    expect(screen.queryByText('Lote')).toBeNull();
  });
});
