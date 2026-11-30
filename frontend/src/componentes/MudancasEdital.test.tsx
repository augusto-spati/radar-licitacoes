// @vitest-environment jsdom
import {cleanup, screen} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import type {EditalDetalhe} from '../dados/tipos';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {MudancasEdital} from './MudancasEdital';
import {ehAlterado, SeloAlterado} from './SeloAlterado';

type Mudanca = EditalDetalhe['mudancas'][number];

const mudanca = (parcial: Partial<Mudanca>): Mudanca => ({
  momento: '2026-11-10T07:00:00-03:00',
  campo: 'data_encerramento_proposta',
  valor_anterior: '2026-12-10T09:00:00',
  valor_novo: '2026-12-22T09:00:00',
  tipo_documento: null,
  origem: 'coleta',
  relevante: true,
  ...parcial,
});

const AGORA = new Date('2026-11-12T12:00:00-03:00');

describe('SeloAlterado', () => {
  afterEach(cleanup);

  it('vale só nos últimos 7 dias', () => {
    expect(ehAlterado('2026-11-06T12:00:00-03:00', AGORA)).toBe(true);
    expect(ehAlterado('2026-11-04T12:00:00-03:00', AGORA)).toBe(false);
    expect(ehAlterado(null, AGORA)).toBe(false);
    expect(ehAlterado(undefined, AGORA)).toBe(false);
  });

  it('mostra "alterado" dentro da janela e nada fora', () => {
    renderizar(<SeloAlterado mudouEm="2026-11-10T07:00:00-03:00" agora={AGORA} />, {
      fonte: fonteFalsa(),
    });
    expect(screen.getByText('alterado')).toBeTruthy();
    cleanup();
    renderizar(<SeloAlterado mudouEm="2026-10-01T07:00:00-03:00" agora={AGORA} />, {
      fonte: fonteFalsa(),
    });
    expect(screen.queryByText('alterado')).toBeNull();
  });
});

describe('MudancasEdital', () => {
  afterEach(cleanup);

  it('mostra a linha do tempo com prazo, documento novo e situação', () => {
    renderizar(
      <MudancasEdital
        mudancas={[
          mudanca({}),
          mudanca({
            campo: 'documento_novo',
            valor_anterior: null,
            valor_novo: 'Resposta à impugnação.pdf',
            tipo_documento: 'resposta',
          }),
          mudanca({
            campo: 'situacao',
            valor_anterior: 'Abertura',
            valor_novo: 'saiu da lista',
            origem: 'reconciliacao',
          }),
        ]}
      />,
      {fonte: fonteFalsa()},
    );
    expect(screen.getByText('O que mudou')).toBeTruthy();
    expect(
      screen.getByText('Encerramento das propostas: 10/12/2026 09:00 → 22/12/2026 09:00'),
    ).toBeTruthy();
    expect(screen.getByText('Documento novo: Resposta à impugnação.pdf')).toBeTruthy();
    expect(screen.getByText('resposta a pedido')).toBeTruthy();
    expect(screen.getByText('Situação: Abertura → saiu da lista')).toBeTruthy();
    expect(screen.getByText('percebido em 10/11/2026 07:00, na leitura da fonte')).toBeTruthy();
  });

  it('valor por extenso e objeto anterior no expansível', () => {
    renderizar(
      <MudancasEdital
        mudancas={[
          mudanca({campo: 'valor_estimado', valor_anterior: '150200', valor_novo: '150400'}),
          mudanca({campo: 'objeto', valor_anterior: 'Objeto antigo', valor_novo: 'Objeto novo'}),
        ]}
      />,
      {fonte: fonteFalsa()},
    );
    expect(screen.getByText('Valor estimado: R$ 150.200,00 → R$ 150.400,00')).toBeTruthy();
    expect(screen.getByText('Objeto alterado')).toBeTruthy();
    expect(screen.getByText('Ver o objeto anterior')).toBeTruthy();
  });

  it('sem mudança, diz que nada mudou', () => {
    renderizar(<MudancasEdital mudancas={[]} />, {fonte: fonteFalsa()});
    expect(screen.getByText(/desde que o radar passou a guardar o histórico/)).toBeTruthy();
  });
});
