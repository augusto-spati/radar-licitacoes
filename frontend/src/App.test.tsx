// @vitest-environment jsdom
import {Suspense, createElement} from 'react';
import {act, cleanup, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {App, tituloDaRota} from './App';
import type {Fonte} from './dados/fonte';
import {rotas} from './rotas';
import {edital, fonteFalsa, renderizar, simularDialogo} from './testes/apoio';

afterEach(cleanup);
// A paleta de comandos (um diálogo) é montada junto com a moldura.
simularDialogo();

describe('título da aba', () => {
  // O id do edital chega com a barra codificada (%2F), como a lista navega.
  it('muda com a rota e mostra a 404 fora delas', () => {
    expect(tituloDaRota('/')).toBe('Hoje · Radar FR');
    expect(tituloDaRota('/editais')).toBe('Editais · Radar FR');
    expect(tituloDaRota('/edital/pncp~123-1-000001%2F2026')).toBe('Edital · Radar FR');
    expect(tituloDaRota('/entrar')).toBe('Entrar · Radar FR');
    expect(tituloDaRota('/nao-existe')).toBe('Página não encontrada · Radar FR');
  });
});

describe('moldura', () => {
  afterEach(() => {
    window.location.hash = '';
  });

  it('o login ocupa a página inteira: sem menu, sem selo de atualização e sem paleta', async () => {
    window.location.hash = '#/entrar';
    render(<App />);
    expect(await screen.findByRole('heading', {level: 1, name: 'Entrar'})).toBeTruthy();
    expect(screen.getByRole('main')).toBeTruthy();
    expect(screen.queryByRole('navigation')).toBeNull();
    expect(screen.queryByRole('link', {name: 'Editais'})).toBeNull();
    expect(screen.queryByText(/^atualizado às/)).toBeNull();
    fireEvent.keyDown(document, {key: 'k', ctrlKey: true});
    expect(screen.queryByRole('dialog', {hidden: true})).toBeNull();
  });

  it('as outras páginas ficam dentro da moldura, com o menu', async () => {
    window.location.hash = '#/nao-existe';
    render(<App />);
    expect(await screen.findByText('Página não encontrada')).toBeTruthy();
    const menu = screen.getByRole('navigation');
    expect(within(menu).getByRole('link', {name: 'Editais'})).toBeTruthy();
    // Com a moldura, a paleta abre.
    fireEvent.keyDown(document, {key: 'k', ctrlKey: true});
    expect(await screen.findByRole('dialog', {hidden: true})).toBeTruthy();
  });
});

// O App usa a fonte de exemplo (sem VITE_FONTE): o perfil fictício, gravado só em memória.
describe('sair do Perfil com alteração não salva', () => {
  afterEach(() => {
    window.location.hash = '';
  });

  const CAPITAL = 'Capital social (R$)';
  const capital = () => screen.findByRole<HTMLInputElement>('textbox', {name: CAPITAL});
  const titulo = (nome: string) => screen.findByRole('heading', {level: 1, name: nome});
  const irPeloMenu = (nome: string) =>
    act(async () =>
      fireEvent.click(screen.getByRole('link', {name: nome})),
    );
  const noDialogo = (nome: string) => screen.getByRole('button', {name: nome, hidden: true});
  // O diálogo fica no documento mesmo fechado: aberto é o `<dialog>` com `open`.
  const dialogoAberto = () =>
    screen.queryByText('Sair sem salvar?')?.closest('dialog')?.hasAttribute('open') === true;
  const esperarDialogo = () => waitFor(() => expect(dialogoAberto()).toBe(true));
  async function abrirPerfil() {
    window.location.hash = '#/perfil';
    render(<App />);
    return capital();
  }
  const escrever = (onde: HTMLElement, texto: string) =>
    act(async () => fireEvent.change(onde, {target: {value: texto}}));

  it('pelo menu: pergunta antes de sair; "Continuar editando" mantém o rascunho e o endereço', async () => {
    await escrever(await abrirPerfil(), '4.321');
    await irPeloMenu('Editais');
    await esperarDialogo();
    // A página do perfil continua montada por trás do diálogo.
    expect(screen.getByRole('heading', {level: 1, name: 'Perfil da empresa', hidden: true})).toBeTruthy();
    await act(async () => fireEvent.click(noDialogo('Continuar editando')));
    await waitFor(() => expect(window.location.hash).toBe('#/perfil'));
    await waitFor(() => expect(dialogoAberto()).toBe(false));
    expect((await capital()).value).toBe('4.321');
  });

  it('pelo menu: "Sair sem salvar" leva à página pedida', async () => {
    await escrever(await abrirPerfil(), '4.321');
    await irPeloMenu('Editais');
    await esperarDialogo();
    await act(async () => fireEvent.click(noDialogo('Sair sem salvar')));
    expect(await titulo('Editais')).toBeTruthy();
    expect(window.location.hash).toBe('#/editais');
    expect(dialogoAberto()).toBe(false);
    // De volta ao perfil, o que não foi salvo não está lá.
    await irPeloMenu('Perfil da empresa');
    expect((await capital()).value).not.toBe('4.321');
  });

  it('sem alteração, navega direto', async () => {
    await abrirPerfil();
    await irPeloMenu('Editais');
    expect(await titulo('Editais')).toBeTruthy();
    expect(dialogoAberto()).toBe(false);
  });

  it('depois de salvar, navega direto', async () => {
    await escrever(await abrirPerfil(), '4.322');
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Salvar'})));
    expect(await screen.findByText('Perfil salvo')).toBeTruthy();
    await irPeloMenu('Editais');
    expect(await titulo('Editais')).toBeTruthy();
    expect(dialogoAberto()).toBe(false);
  });

  it('pelo botão voltar do navegador: pergunta, e ficar devolve o endereço do perfil', async () => {
    window.location.hash = '#/editais';
    render(<App />);
    await titulo('Editais');
    await irPeloMenu('Perfil da empresa');
    await escrever(await capital(), '4.323');
    await act(async () => window.history.back());
    await esperarDialogo();
    await act(async () => fireEvent.click(noDialogo('Continuar editando')));
    await waitFor(() => expect(window.location.hash).toBe('#/perfil'));
    expect((await capital()).value).toBe('4.323');
  });

  it('pela paleta de comandos: também pergunta', async () => {
    await escrever(await abrirPerfil(), '4.324');
    fireEvent.keyDown(document, {key: 'k', ctrlKey: true});
    const paleta = await screen.findByRole('dialog', {hidden: true});
    await act(async () =>
      fireEvent.click(within(paleta).getByRole('option', {name: 'Mercado', hidden: true})),
    );
    await esperarDialogo();
    expect(screen.getByRole('heading', {level: 1, name: 'Perfil da empresa', hidden: true})).toBeTruthy();
  });
});

const tela = (caminho: string) => {
  const rota = rotas.find(r => r.caminho === caminho);
  if (rota === undefined) throw new Error(caminho);
  return <Suspense fallback={null}>{createElement(rota.elemento)}</Suspense>;
};

describe('rotas reais', () => {
  it('link_antigo_da_lista_abre_a_lista_filtrada_e_o_voltar_do_detalhe_volta_para_ela', async () => {
    const listar = vi.fn<Fonte['listar']>(async () => ({
      atualizado_em: new Date().toISOString(),
      perfil_exemplo: false,
      editais: [edital()],
    }));
    renderizar(tela('/'), {
      fonte: fonteFalsa({listar, obter: async () => edital()}),
      endereco: '/?linha=redes&uf=SP',
      outras: {'/editais': tela('/editais'), '/edital/:id': tela('/edital/:id')},
    });

    await screen.findByText('Execução de rede de esgoto no bairro Centro');
    expect(screen.getByRole('status', {name: 'endereço'}).textContent).toBe(
      '/editais?linha=redes&uf=SP',
    );
    expect(listar).toHaveBeenLastCalledWith({
      ordem: ['prazo', 'aderencia', 'valor', 'local'],
      linha: 'redes',
      ufs: ['SP'],
    });

    // O objeto da primeira linha da tabela abre o edital; a trilha volta para a lista filtrada.
    fireEvent.click(within(await screen.findByRole('table')).getAllByRole('link')[0]);
    // A página do edital chega por import dinâmico: a espera padrão de 1 s não basta.
    await screen.findByRole('navigation', {name: 'Caminho'}, {timeout: 10_000});
    const volta = within(screen.getByRole('navigation', {name: 'Caminho'})).getByRole('link');
    expect(volta.getAttribute('href')).toBe('/editais?linha=redes&uf=SP');
  });
});
