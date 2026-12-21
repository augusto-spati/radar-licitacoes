// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {ErroFonte} from '../dados/fonteApi';
import type {Fonte} from '../dados/fonte';
import type {Acompanhamento} from '../dados/tipos';
import {type Mudanca, useEtapas} from '../dados/useEtapas';
import {fonteFalsa, renderizar, simularDialogo} from '../testes/apoio';
import {EtapaDoEdital, useMudarEtapa} from './EtapaDoEdital';

afterEach(cleanup);
simularDialogo();

const ID = 'pncp~1';
const etapa = (parcial: Partial<Acompanhamento> = {}): Acompanhamento => ({
  etapa: 'proposta_enviada',
  resultado: null,
  motivo: null,
  observacao: null,
  alterado_por: 'ana',
  alterado_em: '2026-11-28T10:15:00-03:00',
  ...parcial,
});

function montar(atual: Acompanhamento | null) {
  const aoMudar = vi.fn<(m: Mudanca) => void>();
  renderizar(<EtapaDoEdital atual={atual} aoMudar={aoMudar} />, {fonte: fonteFalsa()});
  return aoMudar;
}

const botao = (nome: string) => screen.getByRole('button', {name: nome});
const botoes = () => screen.getAllByRole('button').map(b => b.textContent);
const clicar = (nome: string) => act(async () => fireEvent.click(botao(nome)));

describe('EtapaDoEdital', () => {
  it('sem etapa mostra "Vamos participar" e oferece só "Proposta enviada"', async () => {
    const aoMudar = montar(null);
    expect(screen.getByText('Vamos participar')).toBeTruthy();
    expect(botoes()).toEqual(['Proposta enviada']);
    await clicar('Proposta enviada');
    expect(aoMudar).toHaveBeenCalledWith({etapa: 'proposta_enviada'});
  });

  it('com a proposta enviada mostra quem registrou e oferece o resultado e a volta', async () => {
    const aoMudar = montar(etapa());
    expect(screen.getByText('Proposta enviada')).toBeTruthy();
    expect(screen.getByText('Registrado por ana em 28/11/2026 10:15')).toBeTruthy();
    expect(botoes()).toEqual([
      'Resultado: vencemos',
      'Resultado: perdemos…',
      'Voltar para Vamos participar',
    ]);
    await clicar('Resultado: vencemos');
    expect(aoMudar).toHaveBeenLastCalledWith({etapa: 'resultado', resultado: 'vencemos'});
    await clicar('Voltar para Vamos participar');
    expect(aoMudar).toHaveBeenLastCalledWith(null);
  });

  it('"perdemos" sem motivo não envia; com motivo e observação envia e fecha', async () => {
    const aoMudar = montar(etapa());
    await clicar('Resultado: perdemos…');
    const dialogo = within(screen.getByRole('dialog', {hidden: true}));
    const registrar = dialogo.getByText('Registrar resultado').closest('button') as HTMLElement;
    await act(async () => fireEvent.click(registrar));
    expect(aoMudar).not.toHaveBeenCalled();
    expect(dialogo.getByText('Escolha o motivo.')).toBeTruthy();
    expect(
      dialogo.getAllByRole('radio', {hidden: true}).map(r => r.closest('label')?.textContent),
    ).toHaveLength(6);

    await act(async () => fireEvent.click(dialogo.getByLabelText('Preço')));
    expect(dialogo.queryByText('Escolha o motivo.')).toBeNull();
    fireEvent.change(dialogo.getByLabelText(/^Observação/), {target: {value: '  por 2%  '}});
    await act(async () => fireEvent.click(registrar));
    expect(aoMudar).toHaveBeenCalledWith({
      etapa: 'resultado',
      resultado: 'perdemos',
      motivo: 'preco',
      observacao: 'por 2%',
    });
    expect(screen.queryByText('Registrar resultado')).toBeNull();
  });

  it('cancelar o "perdemos" fecha sem enviar', async () => {
    const aoMudar = montar(etapa());
    await clicar('Resultado: perdemos…');
    await act(async () =>
      fireEvent.click(screen.getByText('Cancelar').closest('button') as HTMLElement),
    );
    expect(screen.queryByText('Registrar resultado')).toBeNull();
    expect(aoMudar).not.toHaveBeenCalled();
  });

  it('com o resultado mostra o motivo e a observação e oferece desfazer', async () => {
    const aoMudar = montar(
      etapa({etapa: 'resultado', resultado: 'perdemos', motivo: 'inabilitacao', observacao: 'faltou a CAT'}),
    );
    expect(screen.getByText('Resultado: perdemos')).toBeTruthy();
    expect(screen.getByText('Motivo: Inabilitação')).toBeTruthy();
    expect(screen.getByText('faltou a CAT')).toBeTruthy();
    expect(botoes()).toEqual(['Desfazer o resultado']);
    await clicar('Desfazer o resultado');
    expect(aoMudar).toHaveBeenCalledWith({etapa: 'proposta_enviada'});
  });
});

// A etapa de verdade (useEtapas sobre a fonte falsa) com o aviso do useMudarEtapa.
function EtapaGravada({inicial}: {inicial: Acompanhamento | null}) {
  const etapas = useEtapas();
  const mudar = useMudarEtapa(etapas);
  const atual = etapas.de(ID, inicial);
  return <EtapaDoEdital atual={atual} aoMudar={m => mudar(ID, atual, m)} />;
}

const aviso = () => within(screen.getByRole('region', {hidden: true}));
const desfazer = () => aviso().getByText('Desfazer').closest('button') as HTMLElement;
const gravada = (parcial: Partial<Fonte>, inicial: Acompanhamento | null = null) =>
  renderizar(<EtapaGravada inicial={inicial} />, {fonte: fonteFalsa(parcial)});

describe('useMudarEtapa', () => {
  it('grava, avisa e o Desfazer volta à etapa anterior', async () => {
    const marcarEtapa = vi.fn<Fonte['marcarEtapa']>(async (_id, e) => etapa({...e, alterado_por: 'bia'}));
    const limparEtapa = vi.fn<Fonte['limparEtapa']>(async () => undefined);
    gravada({marcarEtapa, limparEtapa});
    await clicar('Proposta enviada');
    expect(marcarEtapa).toHaveBeenCalledWith(ID, {etapa: 'proposta_enviada'});
    expect(aviso().getByText('Movido para Proposta enviada.')).toBeTruthy();
    expect(await screen.findByText('Registrado por bia em 28/11/2026 10:15')).toBeTruthy();

    await act(async () => fireEvent.click(desfazer()));
    expect(limparEtapa).toHaveBeenCalledWith(ID);
    expect(botoes()).toContain('Proposta enviada');
  });

  it('o Desfazer de um resultado regrava a etapa anterior inteira', async () => {
    const marcarEtapa = vi.fn<Fonte['marcarEtapa']>(async (_id, e) => etapa(e));
    gravada({marcarEtapa}, etapa());
    await clicar('Resultado: vencemos');
    expect(aviso().getByText('Resultado registrado: vencemos.')).toBeTruthy();
    await act(async () => fireEvent.click(desfazer()));
    expect(marcarEtapa).toHaveBeenLastCalledWith(ID, {
      etapa: 'proposta_enviada',
      resultado: null,
      motivo: null,
      observacao: null,
    });
  });

  it.each([
    [500, 'Não foi possível salvar a etapa. Ela voltou ao que era.'],
    [429, 'Muitas alterações seguidas. Espere alguns segundos e tente de novo.'],
    [409, 'A etapa só pode ser registrada num edital marcado como Vamos participar.'],
  ])('falha %i volta à etapa de antes e avisa, sem Desfazer', async (status, frase) => {
    const marcarEtapa = async () => {
      throw new ErroFonte('falhou', status);
    };
    gravada({marcarEtapa});
    await clicar('Proposta enviada');
    expect(await aviso().findByText(frase)).toBeTruthy();
    expect(screen.queryByText('Desfazer')).toBeNull();
    expect(botoes()).toEqual(['Proposta enviada']);
  });

  it('dois toques seguidos: a resposta do primeiro, que chega depois, não troca a tela', async () => {
    let soltar!: (a: Acompanhamento) => void;
    const marcarEtapa = vi
      .fn<Fonte['marcarEtapa']>()
      .mockReturnValueOnce(new Promise(ok => (soltar = ok)))
      .mockImplementation(async (_id, e) => etapa(e));
    gravada({marcarEtapa});
    await clicar('Proposta enviada');
    await clicar('Resultado: vencemos');
    await act(async () => soltar(etapa()));
    expect(screen.getByText('Resultado: vencemos')).toBeTruthy();
    expect(botoes()).toEqual(['Desfazer o resultado']);
  });
});
