// @vitest-environment jsdom
import {act, fireEvent, screen, within} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import type {EtapaDoQuadro} from '../dados/tipos';
import {
  cartaoAcompanhamento as cartao,
  escolherNoMenuDoCartao as escolher,
  fixarRelogio,
  fonteFalsa,
  renderizar,
} from '../testes/apoio';
import {ListaEtapas, QuadroEtapas} from './QuadroEtapas';

const AGORA = new Date('2026-11-26T12:00:00-03:00');
fixarRelogio(AGORA);


const REDE = cartao('Rede de esgoto', {checklist_feitos: 1, checklist_total: 1});
const ETAPAS: EtapaDoQuadro[] = [
  {chave: 'avaliando', editais: [cartao('Reservatório', {data_encerramento_proposta: null})]},
  {chave: 'participar', editais: [REDE]},
  {chave: 'proposta_enviada', editais: []},
  {chave: 'resultado', editais: []},
];

function montar(Visao: typeof QuadroEtapas, estreita = false) {
  const aoMudar = vi.fn();
  renderizar(<Visao etapas={ETAPAS} agora={AGORA} estreita={estreita} aoMudar={aoMudar} />, {
    fonte: fonteFalsa(),
  });
  return aoMudar;
}

describe('QuadroEtapas', () => {
  it('mostra uma região por etapa, na ordem, com os cartões como itens de lista', () => {
    montar(QuadroEtapas);
    expect(screen.getAllByRole('region').map(r => r.getAttribute('aria-label'))).toEqual([
      'Avaliando',
      'Vamos participar',
      'Proposta enviada',
      'Resultado',
    ]);
    const participar = within(screen.getByRole('region', {name: 'Vamos participar'}));
    expect(participar.getAllByRole('listitem')).toHaveLength(1);
    expect(participar.getByText('1 de 1 documento pronto')).toBeTruthy();
    // Sem prazo o selo mostra o travessão, sem cor de urgência.
    expect(within(screen.getByRole('region', {name: 'Avaliando'})).getByText('—')).toBeTruthy();
  });

  it('o menu do cartão entrega o cartão e a mudança; o link do menu leva ao checklist', async () => {
    const aoMudar = montar(QuadroEtapas, true);
    await escolher('Rede de esgoto', 'Proposta enviada');
    expect(aoMudar).toHaveBeenCalledWith(REDE, {etapa: 'proposta_enviada'});
    const links = screen
      .getAllByRole('menuitem', {name: 'Abrir o checklist', hidden: true})
      .map(l => l.getAttribute('href'));
    expect(links).toContain('/edital/pncp~Rede%20de%20esgoto?aba=checklist');
  });
});

describe('cartão com resultado registrado', () => {
  const VENCIDO = cartao('Adutora', {
    acompanhamento: {
      etapa: 'resultado',
      resultado: 'vencemos',
      motivo: null,
      observacao: null,
      alterado_por: 'ana',
      // 01:30 em Brasília do dia 21 (ainda dia 20 em UTC seria errado: é 04:30Z do dia 21).
      alterado_em: '2026-11-21T04:30:00+00:00',
    },
  });
  const COM_RESULTADO: EtapaDoQuadro[] = [...ETAPAS.slice(0, 3), {chave: 'resultado', editais: [VENCIDO]}];
  const mostrar = (Visao: typeof QuadroEtapas, estreita = false) =>
    renderizar(
      <Visao etapas={COM_RESULTADO} agora={AGORA} estreita={estreita} aoMudar={vi.fn()} />,
      {fonte: fonteFalsa()},
    );

  it('no quadro, o selo diz quando o resultado foi registrado, não em quantos dias encerra', () => {
    mostrar(QuadroEtapas);
    const resultado = within(screen.getByRole('region', {name: 'Resultado'}));
    expect(resultado.getByText('registrado em 21/11')).toBeTruthy();
    expect(resultado.queryByText(/encerr/)).toBeNull();
    // Nas outras colunas o prazo continua.
    expect(
      within(screen.getByRole('region', {name: 'Vamos participar'})).getByText(/^encerra em 14 dias/),
    ).toBeTruthy();
  });

  it.each([false, true])('na lista também (estreita: %s)', estreita => {
    mostrar(ListaEtapas, estreita);
    const linha = within(screen.getByRole('row', {name: /Adutora/}));
    expect(linha.getByText('registrado em 21/11')).toBeTruthy();
    expect(linha.queryByText(/encerr/)).toBeNull();
  });
});

describe('ListaEtapas', () => {
  const cabecalhos = () => screen.getAllByRole('columnheader').map(c => c.textContent);

  it('em tela larga tem as colunas de prazo, valor e checklist', async () => {
    const aoMudar = montar(ListaEtapas);
    expect(cabecalhos()).toEqual(['Edital', 'Prazo', 'Valor', 'O que falta', 'Ações']);
    expect(screen.getByRole('cell', {name: 'Sem checklist'})).toBeTruthy();
    await escolher('Rede de esgoto', 'Proposta enviada');
    expect(aoMudar).toHaveBeenCalledWith(expect.objectContaining({objeto: 'Rede de esgoto'}), {
      etapa: 'proposta_enviada',
    });
  });

  it('em tela estreita fica só o edital, com o prazo e o checklist na mesma célula, e o menu', () => {
    montar(ListaEtapas, true);
    expect(cabecalhos()).toEqual(['Edital', 'Ações']);
    const linha = screen.getByRole('row', {name: /Rede de esgoto/});
    expect(within(linha).getByText('encerra em 14 dias · 10/12')).toBeTruthy();
    expect(within(linha).getByText('1 de 1 documento pronto')).toBeTruthy();
  });

  it('recolher um grupo esconde as linhas dele e deixa o cabeçalho do grupo', async () => {
    montar(ListaEtapas);
    const grupo = screen.getByRole('row', {name: /^Vamos participar/});
    await act(async () => fireEvent.click(within(grupo).getByRole('button')));
    expect(screen.queryByRole('link', {name: 'Rede de esgoto'})).toBeNull();
    expect(screen.getByRole('link', {name: 'Reservatório'})).toBeTruthy();
    expect(screen.getByRole('row', {name: /^Vamos participar/})).toBeTruthy();
  });
});
