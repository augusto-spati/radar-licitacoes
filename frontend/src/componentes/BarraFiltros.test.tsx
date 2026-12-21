// @vitest-environment jsdom
import {cleanup, fireEvent, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {montarSolto as montar, vemAntes as antes} from '../testes/apoio';
import {BarraFiltros, BotaoCsv, FiltroMeses} from './BarraFiltros';

afterEach(cleanup);

describe('BarraFiltros', () => {
  it('os filtros vêm antes das ações', () => {
    const aoMudar = vi.fn();
    montar(
      <BarraFiltros acoes={<BotaoCsv aoExportar={() => undefined} />}>
        <FiltroMeses rotulo="Período" opcoes={[3, 6, 12]} valor={6} aoMudar={aoMudar} />
      </BarraFiltros>,
    );
    const periodo = screen.getByRole('button', {name: '3 meses'});
    expect(antes(periodo, screen.getByRole('button', {name: 'Exportar CSV'}))).toBe(true);
  });

  it('o filtro de meses marca o valor atual e avisa o escolhido como texto', () => {
    const aoMudar = vi.fn();
    montar(
      <BarraFiltros>
        <FiltroMeses rotulo="Período" opcoes={[3, 6, 12]} valor={6} aoMudar={aoMudar} />
      </BarraFiltros>,
    );
    expect(screen.getByRole('button', {name: '6 meses'}).getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('button', {name: '12 meses'}).getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(screen.getByRole('button', {name: '12 meses'}));
    expect(aoMudar).toHaveBeenCalledWith(['12']);
  });

  it('o botão de CSV tem o mesmo rótulo em todas as telas e desliga sem linhas', () => {
    const aoExportar = vi.fn();
    montar(<BotaoCsv aoExportar={aoExportar} />);
    fireEvent.click(screen.getByRole('button', {name: 'Exportar CSV'}));
    expect(aoExportar).toHaveBeenCalledTimes(1);
    cleanup();
    montar(<BotaoCsv aoExportar={aoExportar} isDisabled />);
    const desligado = screen.getByRole('button', {name: 'Exportar CSV'});
    expect(desligado.hasAttribute('disabled') || desligado.getAttribute('aria-disabled') === 'true').toBe(true);
  });
});
