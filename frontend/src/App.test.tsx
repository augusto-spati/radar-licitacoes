// @vitest-environment jsdom
import {Suspense, createElement} from 'react';
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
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
