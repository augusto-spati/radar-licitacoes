// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {VStack} from '@astryxdesign/core/Stack';
import {ErroFonte} from '../dados/fonteApi';
import {useTriagem} from '../dados/useTriagem';
import type {ResultadoTriagem} from '../dados/useTriagem';
import type {EditalResumo, Triagem} from '../dados/tipos';
import {edital, fixarRelogio, fonteFalsa, renderizar} from '../testes/apoio';
import {FilaEditais} from './FilaEditais';
import {TriagemEdital} from './TriagemEdital';

const FALHA = 'Não foi possível salvar a triagem. Ela voltou ao que era.';
const ID = 'pncp~13127340000120-1-000036/2025';
const triagem = (estado: Triagem['estado']): Triagem => ({
  estado,
  motivo: null,
  alterado_por: 'ana',
  alterado_em: '2026-11-28T10:15:00-03:00',
});

function montar(atual: Triagem | null, resultado: ResultadoTriagem = 'ok') {
  const aoMudar = vi.fn(async () => resultado);
  renderizar(<TriagemEdital idPublico={ID} triagem={atual} aoMudar={aoMudar} />, {
    fonte: fonteFalsa(),
  });
  return aoMudar;
}

const botao = (nome: string) => screen.getByRole('button', {name: nome});

// O viewport dos avisos é um popover: o jsdom não o abre e o trata como oculto, sem nome
// acessível. Por isso o viewport sai por role com hidden: true e o Desfazer pelo texto (o botão
// em volta é o que recebe o clique). O texto do aviso também sai na região viva, então a
// consulta fica dentro do viewport.
const aviso = () => within(screen.getByRole('region', {hidden: true}));
const desfazer = () => aviso().getByText('Desfazer').closest('button') as HTMLElement;
// Sem aviso nenhum, o viewport some; então a ausência é procurada na tela toda.
const semDesfazer = () => screen.queryByText('Desfazer') === null;

describe('TriagemEdital', () => {
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('marca Vamos participar com aria-pressed e mostra quem', () => {
    montar(triagem('participar'));
    expect(botao('Vamos participar').getAttribute('aria-pressed')).toBe('true');
    expect(botao('Avaliando').getAttribute('aria-pressed')).toBe('false');
    expect(botao('Não vamos').getAttribute('aria-pressed')).toBe('false');
    expect(screen.getByText(/^Vamos participar \(ana\)/)).toBeTruthy();
  });

  it('Vamos participar mostra "Participar" e guarda o nome inteiro para leitor de tela', () => {
    montar(null);
    const participar = botao('Vamos participar');
    expect(participar.getAttribute('aria-label')).toBe('Vamos participar');
    expect(participar.textContent).toContain('Participar');
    expect(participar.textContent).not.toContain('Vamos');
  });

  it('sem triagem, nenhum marcado e sem linha de quem', () => {
    montar(null);
    for (const nome of ['Avaliando', 'Vamos participar', 'Não vamos'])
      expect(botao(nome).getAttribute('aria-pressed')).toBe('false');
    expect(screen.queryByText(/\(ana\)/)).toBeNull();
  });

  it('tocar num botão do grupo chama aoMudar com o estado', async () => {
    const aoMudar = montar(null);
    await act(async () => fireEvent.click(botao('Avaliando')));
    expect(aoMudar).toHaveBeenCalledWith('avaliando');
  });

  it('tocar no marcado desmarca (aoMudar com null)', async () => {
    const aoMudar = montar(triagem('avaliando'));
    await act(async () => fireEvent.click(botao('Avaliando')));
    expect(aoMudar).toHaveBeenCalledWith(null);
    expect(aviso().getByText('Triagem removida.')).toBeTruthy();
  });

  it('Não vamos fica separado do grupo', async () => {
    const aoMudar = montar(null);
    const grupo = screen.getByRole('group', {name: 'Triagem'});
    expect(within(grupo).getByRole('button', {name: 'Avaliando'})).toBeTruthy();
    expect(within(grupo).queryByRole('button', {name: 'Não vamos'})).toBeNull();
    await act(async () => fireEvent.click(botao('Não vamos')));
    expect(aoMudar).toHaveBeenCalledWith('nao_vamos');
  });

  it('mostra Desfazer e o Desfazer volta ao anterior', async () => {
    vi.useFakeTimers();
    const aoMudar = montar(null);
    await act(async () => fireEvent.click(botao('Não vamos')));
    expect(aviso().getByText('Marcado como Não vamos.')).toBeTruthy();
    await act(async () => fireEvent.click(desfazer()));
    expect(aoMudar).toHaveBeenLastCalledWith(null, null);
  });

  it('o Desfazer volta ao estado e ao motivo anteriores', async () => {
    const aoMudar = montar({...triagem('avaliando'), motivo: 'prazo curto'});
    await act(async () => fireEvent.click(botao('Vamos participar')));
    await act(async () => fireEvent.click(desfazer()));
    expect(aoMudar).toHaveBeenLastCalledWith('avaliando', 'prazo curto');
  });

  it('o aviso com Desfazer some depois de 10 s', async () => {
    vi.useFakeTimers();
    // O aviso segura o tempo com a janela sem foco, e no jsdom ela nunca tem foco.
    vi.spyOn(document, 'hasFocus').mockReturnValue(true);
    montar(null);
    await act(async () => fireEvent.click(botao('Avaliando')));
    await act(async () => vi.advanceTimersByTime(9_900));
    const linha = desfazer().closest('[data-toast-id]') as HTMLElement;
    // O viewport tira o aviso quando a linha termina de recolher; o jsdom não anima,
    // então o teste dispara o fim da transição (antes dos 10 s ela não tira nada).
    const recolheu = () => fireEvent.transitionEnd(linha, {propertyName: 'grid-template-rows'});
    await act(async () => recolheu());
    expect(desfazer()).toBeTruthy();
    await act(async () => vi.advanceTimersByTime(101));
    await act(async () => recolheu());
    expect(semDesfazer()).toBe(true);
  });

  it('erro troca o aviso por "Não foi possível salvar a triagem. Ela voltou ao que era."', async () => {
    montar(null, 'erro');
    await act(async () => fireEvent.click(botao('Vamos participar')));
    expect(await aviso().findByText(FALHA)).toBeTruthy();
    expect(aviso().queryByText('Marcado como Vamos participar.')).toBeNull();
    expect(semDesfazer()).toBe(true);
  });

  it('resultado obsoleto não avisa nada', async () => {
    montar(null, 'obsoleto');
    await act(async () => fireEvent.click(botao('Avaliando')));
    expect(aviso().getByText('Marcado como Avaliando.')).toBeTruthy();
    expect(desfazer()).toBeTruthy();
  });

  it('429 avisa para esperar', async () => {
    montar(null, 'limite');
    await act(async () => fireEvent.click(botao('Avaliando')));
    expect(
      await aviso().findByText(
        'Muitas alterações seguidas. Espere alguns segundos e tente de novo.',
      ),
    ).toBeTruthy();
  });

  it('o Desfazer que falha também avisa', async () => {
    const aoMudar = montar(null);
    await act(async () => fireEvent.click(botao('Avaliando')));
    aoMudar.mockResolvedValueOnce('erro');
    await act(async () => fireEvent.click(desfazer()));
    expect(await aviso().findByText(FALHA)).toBeTruthy();
  });
});

// A linha da fila (como link, sem prévia) e a triagem de verdade (useTriagem sobre a fonte falsa).
function LinhaTriada({e}: {e: EditalResumo}) {
  const uso = useTriagem();
  return (
    <VStack gap={2}>
      <FilaEditais
        editais={[e]}
        agora={new Date()}
        comAderencia={false}
        selecionado={null}
        hrefDe={() => '/edital/x'}
      />
      <TriagemEdital
        idPublico={e.id_publico}
        triagem={uso.de(e)}
        aoMudar={(estado, motivo) => uso.mudar(e, estado, motivo)}
      />
    </VStack>
  );
}

describe('FilaEditais com triagem', () => {
  fixarRelogio(new Date('2026-11-28T12:00:00-03:00'));
  const recente = {primeiro_visto_em: '2026-11-27T10:00:00-03:00'};

  it('linha: botões fora do link (nenhum botão dentro do link da linha)', () => {
    renderizar(<LinhaTriada e={edital(recente)} />, {fonte: fonteFalsa()});
    const link = screen.getByRole('link');
    expect(link.getAttribute('href')).toBe('/edital/x');
    expect(within(link).queryAllByRole('button')).toHaveLength(0);
    expect(within(link).getByText('novo')).toBeTruthy();
    expect(screen.getByRole('button', {name: 'Avaliando'})).toBeTruthy();
  });

  it('tocar em Avaliando grava e mostra quem triou', async () => {
    renderizar(<LinhaTriada e={edital(recente)} />, {fonte: fonteFalsa()});
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Avaliando'})));
    expect(screen.getByText(/^Avaliando \(ana\)/)).toBeTruthy();
  });

  it('dois toques: a falha do toque antigo, depois do novo, não troca o aviso do novo', async () => {
    let falhar!: (e: unknown) => void;
    const triar = vi
      .fn()
      .mockReturnValueOnce(new Promise<Triagem>((_ok, no) => (falhar = no)))
      .mockResolvedValueOnce(triagem('participar'));
    renderizar(<LinhaTriada e={edital(recente)} />, {fonte: fonteFalsa({triar})});
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Avaliando'})));
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Vamos participar'})));
    await act(async () => falhar(new ErroFonte('falhou', 500)));
    expect(aviso().getByText('Marcado como Vamos participar.')).toBeTruthy();
    expect(desfazer()).toBeTruthy();
    expect(aviso().queryByText(FALHA)).toBeNull();
    expect(screen.getByText(/^Vamos participar \(ana\)/)).toBeTruthy();
  });

  it('dois toques: o novo falha antes, o antigo dá certo depois e a tela fica com o antigo', async () => {
    let gravar!: (t: Triagem) => void;
    const triar = vi
      .fn()
      .mockReturnValueOnce(new Promise<Triagem>(ok => (gravar = ok)))
      .mockRejectedValueOnce(new ErroFonte('falhou', 500));
    renderizar(<LinhaTriada e={edital(recente)} />, {fonte: fonteFalsa({triar})});
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Avaliando'})));
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Vamos participar'})));
    expect(await aviso().findByText(FALHA)).toBeTruthy();
    expect(screen.getByRole('button', {name: 'Avaliando'}).getAttribute('aria-pressed')).toBe(
      'true',
    );
    await act(async () => gravar(triagem('avaliando')));
    expect(screen.getByText(/^Avaliando \(ana\)/)).toBeTruthy();
    expect(
      screen.getByRole('button', {name: 'Vamos participar'}).getAttribute('aria-pressed'),
    ).toBe('false');
  });

  it('edital que já chegou triado não leva o selo novo', () => {
    renderizar(<LinhaTriada e={edital({...recente, triagem: triagem('avaliando')})} />, {
      fonte: fonteFalsa(),
    });
    expect(screen.queryByText('novo')).toBeNull();
    expect(screen.getByText(/^Avaliando \(ana\)/)).toBeTruthy();
  });
});
