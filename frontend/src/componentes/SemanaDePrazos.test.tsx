// @vitest-environment jsdom
import {cleanup, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import type {PrazoDaSemana} from '../dados/tipos';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {SemanaDePrazos} from './SemanaDePrazos';

afterEach(cleanup);

// Quinta-feira, 26/11/2026, 12:00 em Brasília.
const AGORA = new Date('2026-11-26T12:00:00-03:00');

const prazo = (parcial: Partial<PrazoDaSemana> = {}): PrazoDaSemana => ({
  id_publico: 'pncp~1/2026',
  objeto: 'Rede de esgoto',
  orgao_nome: 'SAAE',
  tipo: 'encerramento',
  quando: '2026-11-27T08:00:00',
  ate: null,
  dia_inteiro: false,
  a_conferir: false,
  ...parcial,
});

const mostrar = (prazos: PrazoDaSemana[], estreita = false, agora = AGORA) =>
  renderizar(<SemanaDePrazos prazos={prazos} agora={agora} estreita={estreita} />, {
    fonte: fonteFalsa(),
  });
const celulas = () => within(screen.getByRole('region', {name: 'Próximos 7 dias'})).getAllByRole('listitem');

describe('SemanaDePrazos', () => {
  it('mostra sete dias a partir de hoje, com hoje marcado', () => {
    mostrar([]);
    const dias = celulas();
    expect(dias.map(d => d.textContent)).toEqual([
      'Hoje · 26/11',
      'sex · 27/11',
      'sáb · 28/11',
      'dom · 29/11',
      'seg · 30/11',
      'ter · 01/12',
      'qua · 02/12',
    ]);
    expect(dias.map(d => d.getAttribute('aria-current'))).toEqual(['date', ...Array(6).fill(null)]);
  });

  it('o dia é o de Brasília, não o do fuso de quem abre', () => {
    // 01:30 UTC de 27/11 ainda é 26/11 em Brasília.
    mostrar([], false, new Date('2026-11-27T01:30:00Z'));
    expect(celulas()[0].textContent).toBe('Hoje · 26/11');
  });

  it('põe cada prazo no seu dia, com a hora, o tipo e o objeto ligado ao edital', () => {
    mostrar([
      prazo(),
      prazo({id_publico: 'sanepar~2', objeto: 'Adutora', tipo: 'sessao', quando: '2026-11-27T14:30:00'}),
      prazo({objeto: 'Poço', tipo: 'impugnacao', quando: '2026-11-26', dia_inteiro: true, a_conferir: true}),
    ]);
    const [hoje, sexta, sabado] = celulas();
    expect(within(hoje).getByText('dia todo · Impugnação (a conferir)')).toBeTruthy();
    expect(within(sexta).getByText('08:00 · Propostas')).toBeTruthy();
    expect(within(sexta).getByText('14:30 · Sessão')).toBeTruthy();
    expect(
      within(sexta)
        .getAllByRole('link')
        .map(l => [l.textContent, l.getAttribute('href')]),
    ).toEqual([
      ['Rede de esgoto', '/edital/pncp~1%2F2026'],
      ['Adutora', '/edital/sanepar~2'],
    ]);
    expect(within(sabado).queryByRole('link')).toBeNull();
  });

  it('um período aparece em todos os dias dele', () => {
    mostrar([prazo({tipo: 'visita_tecnica', quando: '2026-11-25', ate: '2026-11-27', dia_inteiro: true})]);
    const comVisita = celulas().map(d => within(d).queryByText('até 27/11 · Visita') !== null);
    expect(comVisita).toEqual([true, true, false, false, false, false, false]);
  });

  it('em tela estreita mostra só os dias com prazo', () => {
    mostrar([prazo()], true);
    // O órgão vem no texto da dica do link (o Tooltip do Astryx fica no DOM).
    expect(celulas().map(d => d.textContent)).toEqual([
      'sex · 27/1108:00 · PropostasRede de esgotoSAAE',
    ]);
  });

  it('em tela estreita, sem prazo na semana, diz que não há', () => {
    mostrar([], true);
    expect(screen.getByText('Nenhum prazo nos próximos 7 dias.')).toBeTruthy();
    expect(screen.queryByRole('listitem')).toBeNull();
  });
});
