// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {Fonte} from '../dados/fonte';
import {edital, fonteFalsa, pendente, renderizar, simularDialogo} from '../testes/apoio';
import {PaletaComandos} from './PaletaComandos';

afterEach(cleanup);
simularDialogo();

const PAGINAS = [
  {caminho: '/', nome: 'Hoje'},
  {caminho: '/editais', nome: 'Editais'},
  {caminho: '/saude', nome: 'Saúde das coletas'},
];
const ESGOTO = edital({id_publico: 'pncp~1/2026', objeto: 'Rede de esgoto no Centro'});
const ADUTORA = edital({
  id_publico: 'sanepar~2',
  fonte: 'sanepar',
  objeto: 'Adutora de água tratada',
  orgao_nome: 'Companhia de Saneamento do Paraná',
  municipio: 'Curitiba',
  uf: 'PR',
});

type Lista = Awaited<ReturnType<Fonte['listar']>>;
const VAZIA: Lista = {atualizado_em: null, perfil_exemplo: false, editais: []};

function montar(parcial: Partial<Fonte> = {}) {
  const listar = vi.fn<Fonte['listar']>(async () => ({...VAZIA, editais: [ESGOTO, ADUTORA]}));
  renderizar(<PaletaComandos paginas={PAGINAS} />, {
    fonte: fonteFalsa({listar, ...parcial}),
    endereco: '/editais',
    padrao: '*',
  });
  return listar;
}

// "mod" é Ctrl fora do Mac (o jsdom não se diz Mac).
const ctrlK = (alvo: Element | Document = document) =>
  act(async () => fireEvent.keyDown(alvo, {key: 'k', ctrlKey: true}));
const paleta = () => screen.queryByRole('dialog', {name: 'Ir para', hidden: true});
const aberta = () => paleta()?.hasAttribute('open') ?? false;
const campo = () =>
  within(paleta() as HTMLElement).getByRole('combobox', {hidden: true}) as HTMLInputElement;
const buscar = (texto: string) =>
  act(async () => fireEvent.change(campo(), {target: {value: texto}}));
const opcoes = () =>
  within(paleta() as HTMLElement)
    .queryAllByRole('option', {hidden: true})
    .map(o => o.textContent);
const escolher = (texto: string | RegExp) =>
  act(async () =>
    fireEvent.click(within(paleta() as HTMLElement).getByRole('option', {name: texto, hidden: true})),
  );
const endereco = () => screen.getByRole('status', {name: 'endereço'}).textContent;

describe('PaletaComandos', () => {
  it('fechada não carrega editais; Ctrl K abre com as páginas do menu e carrega os abertos', async () => {
    const listar = montar();
    expect(aberta()).toBe(false);
    expect(listar).not.toHaveBeenCalled();
    await ctrlK();
    expect(aberta()).toBe(true);
    expect(listar).toHaveBeenCalledExactlyOnceWith({});
    await vi.waitFor(() => expect(opcoes()).toEqual(['Hoje', 'Editais', 'Saúde das coletas']));
  });

  it('Ctrl K de novo fecha; a tecla K sozinha não abre', async () => {
    montar();
    await act(async () => fireEvent.keyDown(document, {key: 'k'}));
    expect(aberta()).toBe(false);
    await ctrlK();
    expect(aberta()).toBe(true);
    await ctrlK();
    expect(aberta()).toBe(false);
  });

  it('abre também com o foco num campo de texto', async () => {
    montar();
    const texto = document.body.appendChild(document.createElement('input'));
    await ctrlK(texto);
    texto.remove();
    expect(aberta()).toBe(true);
  });

  it('busca editais por objeto ou órgão, sem ligar para acento, e páginas pelo nome', async () => {
    montar();
    await ctrlK();
    await buscar('saneamento parana');
    await vi.waitFor(() =>
      expect(opcoes()).toEqual([
        expect.stringMatching(/^Adutora de água tratada.*Companhia de Saneamento do Paraná · Curitiba\/PR$/),
      ]),
    );
    await buscar('ESGOTO');
    await vi.waitFor(() => expect(opcoes()).toEqual([expect.stringContaining('Rede de esgoto no Centro')]));
    await buscar('saude');
    await vi.waitFor(() => expect(opcoes()).toEqual(['Saúde das coletas']));
    await buscar('nada disso existe');
    await vi.waitFor(() => expect(opcoes()).toEqual([]));
    expect(
      within(paleta() as HTMLElement).getByText('Nenhuma página ou edital aberto com esse texto.'),
    ).toBeTruthy();
  });

  it('as páginas aparecem na busca na hora, sem esperar os editais; eles entram quando chegam', async () => {
    const chegando = pendente<Lista>();
    montar({listar: () => chegando.promessa});
    await ctrlK();
    await buscar('saude');
    await vi.waitFor(() => expect(opcoes()).toEqual(['Saúde das coletas']));
    await buscar('e');
    await vi.waitFor(() => expect(opcoes()).toEqual(['Hoje', 'Editais', 'Saúde das coletas']));
    // Os editais chegam com a busca na tela: entram sem digitar de novo.
    await act(async () => chegando.resolver({...VAZIA, editais: [ESGOTO, ADUTORA]}));
    await vi.waitFor(() => expect(opcoes()).toHaveLength(5));
    expect(campo().value).toBe('e');
  });

  it('lista cortada no limite da API: o rodapé diz que a busca cobre só os primeiros', async () => {
    const AVISO = 'A busca cobre só os 200 primeiros editais abertos.';
    const muitos = Array.from({length: 200}, (_, i) =>
      edital({id_publico: `pncp~${i}`, objeto: `Edital ${i}`}),
    );
    montar({listar: async () => ({...VAZIA, editais: muitos})});
    await ctrlK();
    expect(await within(paleta() as HTMLElement).findByText(AVISO)).toBeTruthy();
    cleanup();

    // Abaixo do limite a lista veio inteira: sem aviso.
    montar();
    await ctrlK();
    await buscar('esgoto');
    await vi.waitFor(() => expect(opcoes()).toHaveLength(1));
    expect(within(paleta() as HTMLElement).queryByText(AVISO)).toBeNull();
  });

  it('escolher um edital navega para /edital/:id (com a barra do id codificada) e fecha', async () => {
    montar();
    await ctrlK();
    await buscar('esgoto');
    await vi.waitFor(() => expect(opcoes()).toHaveLength(1));
    await escolher(/Rede de esgoto no Centro/);
    expect(endereco()).toBe('/edital/pncp~1%2F2026');
    expect(aberta()).toBe(false);
  });

  it('escolher uma página navega para ela', async () => {
    montar();
    await ctrlK();
    await vi.waitFor(() => expect(opcoes()).toHaveLength(3));
    await escolher('Saúde das coletas');
    expect(endereco()).toBe('/saude');
  });

  it('cada abertura carrega os editais de novo; se a leitura falha, ficam só as páginas', async () => {
    const listar = montar({
      listar: vi.fn<Fonte['listar']>(async () => {
        throw new Error('A API respondeu 500');
      }),
    });
    await ctrlK();
    await buscar('e');
    await vi.waitFor(() => expect(opcoes()).toEqual(['Hoje', 'Editais', 'Saúde das coletas']));
    await ctrlK();
    await ctrlK();
    expect(listar).not.toHaveBeenCalled();
  });
});
