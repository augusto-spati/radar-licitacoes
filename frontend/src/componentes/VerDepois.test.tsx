// @vitest-environment jsdom
import {act, fireEvent, screen, within} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import type {Fonte} from '../dados/fonte';
import {ErroFonte} from '../dados/fonteApi';
import type {EditalDetalhe} from '../dados/tipos';
import {useAdiamentos} from '../dados/useAdiamentos';
import {edital, fixarRelogio, fonteFalsa, renderizar} from '../testes/apoio';
import {SeloAdiado, useMudarAdiamento, VerDepois} from './VerDepois';

// 26/11/2026 12:00 em Brasília.
const AGORA = new Date('2026-11-26T12:00:00-03:00');
fixarRelogio(AGORA);

// Encerra em 14 dias (10/12): adiado, sai da fila.
const DISTANTE = edital();
// Encerra em 5 dias (01/12): adiado, continua na fila.
const PROXIMO = edital({data_encerramento_proposta: '2026-12-01T08:00:00'});

// O controle ligado ao estado e ao aviso, como as páginas o usam.
function Ligado({alvo}: {alvo: EditalDetalhe}) {
  const adiamentos = useAdiamentos();
  const mudar = useMudarAdiamento(adiamentos);
  return (
    <VerDepois
      edital={alvo}
      adiadoAte={adiamentos.de(alvo)}
      agora={AGORA}
      aoMudar={ate => mudar(alvo, ate)}
    />
  );
}

function montar(alvo: EditalDetalhe, parcial: Partial<Fonte> = {}) {
  const adiar = vi.fn<Fonte['adiar']>(async (_id, ate) => ({ate, por: 'ana', em: AGORA.toISOString()}));
  const desfazerAdiar = vi.fn<Fonte['desfazerAdiar']>(async () => undefined);
  renderizar(<Ligado alvo={alvo} />, {fonte: fonteFalsa({adiar, desfazerAdiar, ...parcial})});
  return {adiar, desfazerAdiar};
}

const botao = (nome: string) => screen.getByRole('button', {name: nome});
const tocar = (nome: string) => act(async () => fireEvent.click(botao(nome)));
const noAviso = () => within(screen.getByRole('region', {hidden: true}));

describe('VerDepois', () => {
  it('fechado mostra só o botão; aberto, os três atalhos e a data à escolha', async () => {
    montar(DISTANTE);
    expect(botao('Ver depois').getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByRole('button', {name: '7 dias'})).toBeNull();
    await tocar('Ver depois');
    expect(botao('Ver depois').getAttribute('aria-expanded')).toBe('true');
    for (const nome of ['3 dias', '7 dias', '14 dias']) expect(botao(nome)).toBeTruthy();
    expect(screen.getByLabelText('Escolher data')).toBeTruthy();
  });

  it.each([
    ['3 dias', '2026-11-29', '29/11'],
    ['7 dias', '2026-12-03', '03/12'],
    ['14 dias', '2026-12-10', '10/12'],
  ])('"%s" adia até %s e mostra "Adiado até %s" com Desfazer', async (atalho, ate, diaMes) => {
    const {adiar, desfazerAdiar} = montar(DISTANTE);
    await tocar('Ver depois');
    await tocar(atalho);
    expect(adiar).toHaveBeenCalledExactlyOnceWith(DISTANTE.id_publico, ate);
    expect(screen.getByText(`Adiado até ${diaMes}`)).toBeTruthy();
    expect(noAviso().getByText(`Adiado até ${diaMes}.`)).toBeTruthy();
    expect(screen.queryByRole('button', {name: 'Ver depois'})).toBeNull();

    await tocar('Desfazer');
    expect(desfazerAdiar).toHaveBeenCalledExactlyOnceWith(DISTANTE.id_publico);
    expect(botao('Ver depois')).toBeTruthy();
    expect(noAviso().getByText('Voltou para a fila.')).toBeTruthy();
  });

  it('o "Desfazer" do aviso volta ao que era antes', async () => {
    const {desfazerAdiar} = montar(DISTANTE);
    await tocar('Ver depois');
    await tocar('7 dias');
    await act(async () =>
      fireEvent.click(noAviso().getByText('Desfazer').closest('button') as HTMLElement),
    );
    expect(desfazerAdiar).toHaveBeenCalledExactlyOnceWith(DISTANTE.id_publico);
    expect(botao('Ver depois')).toBeTruthy();
  });

  it('edital que já veio adiado mostra até quando; o que encerra em até 7 dias avisa que fica na fila', () => {
    montar(edital({...PROXIMO, adiado_ate: '2026-12-09'}));
    expect(screen.getByText('Adiado até 09/12')).toBeTruthy();
    expect(screen.getByText('Como encerra em até 7 dias, continua na fila do Hoje.')).toBeTruthy();
  });

  it('adiado que encerra longe não fala em fila', async () => {
    montar(DISTANTE);
    await tocar('Ver depois');
    await tocar('3 dias');
    expect(screen.queryByText(/continua na fila/)).toBeNull();
  });

  it.each([
    [500, 'Não foi possível salvar o "ver depois". Ele voltou ao que era.'],
    [429, 'Muitas alterações seguidas. Espere alguns segundos e tente de novo.'],
    [409, 'Este edital já foi triado: "ver depois" é só para edital sem triagem.'],
  ])('falha %i volta ao botão e avisa', async (status, frase) => {
    montar(DISTANTE, {
      adiar: async () => {
        throw new ErroFonte('recusou', status);
      },
    });
    await tocar('Ver depois');
    await tocar('7 dias');
    expect(await noAviso().findByText(frase)).toBeTruthy();
    expect(botao('Ver depois')).toBeTruthy();
    expect(screen.queryByText('Adiado até 03/12')).toBeNull();
  });

  it('a data à escolha adia até o dia digitado', async () => {
    const {adiar} = montar(DISTANTE);
    await tocar('Ver depois');
    const campo = screen.getByLabelText('Escolher data') as HTMLInputElement;
    // Sem o provedor de pt-BR o campo lê a data no formato do inglês (mês/dia/ano).
    await act(async () => {
      fireEvent.change(campo, {target: {value: '12/15/2026'}});
      fireEvent.blur(campo);
    });
    expect(adiar).toHaveBeenCalledExactlyOnceWith(DISTANTE.id_publico, '2026-12-15');
    expect(screen.getByText('Adiado até 15/12')).toBeTruthy();
  });

  it('data fora do intervalo (hoje, ou a mais de 60 dias) não adia', async () => {
    const {adiar} = montar(DISTANTE);
    await tocar('Ver depois');
    const campo = screen.getByLabelText('Escolher data') as HTMLInputElement;
    for (const fora of ['11/26/2026', '01/26/2027']) {
      await act(async () => {
        fireEvent.change(campo, {target: {value: fora}});
        fireEvent.blur(campo);
      });
    }
    expect(adiar).not.toHaveBeenCalled();
  });
});

describe('SeloAdiado', () => {
  it('mostra "adiado até dd/mm" e nada sem adiamento', () => {
    renderizar(<SeloAdiado ate="2026-12-09" />, {fonte: fonteFalsa()});
    expect(screen.getByText('adiado até 09/12')).toBeTruthy();
  });

  it('sem data não mostra nada', () => {
    renderizar(<SeloAdiado ate={null} />, {fonte: fonteFalsa()});
    expect(screen.queryByText(/adiado até/)).toBeNull();
  });
});
