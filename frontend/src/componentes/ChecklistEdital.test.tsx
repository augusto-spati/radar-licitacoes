// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {Fonte} from '../dados/fonte';
import type {Checklist, ItemChecklist} from '../dados/tipos';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {ChecklistEdital} from './ChecklistEdital';

afterEach(cleanup);

const ID = 'pncp~1';
const item = (texto: string, feito = false): ItemChecklist => ({
  item: texto,
  feito,
  por: 'ana',
  em: '2026-11-28T10:15:00-03:00',
});
const SUGESTAO = {
  campo: 'visita_tecnica',
  exigido: 'obrigatória',
  texto: 'Visita técnica: obrigatória',
};
const COM_DOIS: Checklist = {
  itens: [item('Certidão negativa', true), item('Atestado de capacidade')],
  sugestoes: [SUGESTAO],
};

async function abrir(checklist: Checklist, parcial: Partial<Fonte> = {}) {
  const fonte = fonteFalsa({checklist: vi.fn(async () => checklist), ...parcial});
  renderizar(<ChecklistEdital id={ID} />, {fonte});
  await screen.findByRole('heading', {level: 2, name: 'Checklist'});
  return fonte;
}

const caixa = (nome: string) => screen.getByRole('checkbox', {name: nome}) as HTMLInputElement;
const campo = () => screen.getByLabelText('Novo item') as HTMLInputElement;
const digitar = (texto: string) => fireEvent.change(campo(), {target: {value: texto}});
const clicar = (nome: string) =>
  act(async () => fireEvent.click(screen.getByRole('button', {name: nome})));
const itens = () =>
  within(screen.getByRole('list', {name: 'Itens do checklist'}))
    .getAllByRole('checkbox')
    .map(c => (c as HTMLInputElement).labels?.[0]?.textContent);
const FALHA = 'Não foi possível salvar o checklist. Ele voltou ao que era.';
const aviso = () => within(screen.getByRole('region', {hidden: true}));
const falhar = async () => {
  throw new Error('A API respondeu 500');
};

describe('ChecklistEdital', () => {
  it('mostra os itens, quantos estão prontos e quem marcou', async () => {
    await abrir(COM_DOIS);
    expect(screen.getByText('1 de 2 prontos')).toBeTruthy();
    const barra = screen.getByRole('progressbar', {name: 'Itens prontos'});
    expect(barra.getAttribute('aria-valuenow')).toBe('1');
    expect(barra.getAttribute('aria-valuemax')).toBe('2');
    expect(caixa('Certidão negativa').checked).toBe(true);
    expect(caixa('Atestado de capacidade').checked).toBe(false);
    expect(screen.getByText('Pronto por ana em 28/11/2026 10:15')).toBeTruthy();
  });

  it('marcar um item grava e atualiza a contagem', async () => {
    const marcarItem = vi.fn<Fonte['marcarItem']>(async (_id, texto, feito) => ({
      ...item(texto, feito),
      por: 'bia',
    }));
    await abrir(COM_DOIS, {marcarItem});
    await act(async () => fireEvent.click(caixa('Atestado de capacidade')));
    expect(marcarItem).toHaveBeenCalledWith(ID, 'Atestado de capacidade', true);
    expect(screen.getByText('2 de 2 prontos')).toBeTruthy();
    expect(screen.getByText('Pronto por bia em 28/11/2026 10:15')).toBeTruthy();
    await act(async () => fireEvent.click(caixa('Certidão negativa')));
    expect(marcarItem).toHaveBeenLastCalledWith(ID, 'Certidão negativa', false);
    expect(screen.getByText('1 de 2 prontos')).toBeTruthy();
  });

  it('falha ao marcar volta a marca e avisa', async () => {
    await abrir(COM_DOIS, {marcarItem: falhar});
    await act(async () => fireEvent.click(caixa('Atestado de capacidade')));
    expect(await aviso().findByText(FALHA)).toBeTruthy();
    expect(caixa('Atestado de capacidade').checked).toBe(false);
    expect(screen.getByText('1 de 2 prontos')).toBeTruthy();
  });

  it('adicionar um item manda o texto aparado, põe no fim da lista e limpa o campo', async () => {
    const fonte = await abrir(COM_DOIS);
    const marcarItem = vi.spyOn(fonte, 'marcarItem');
    digitar('  Garantia da proposta  ');
    await clicar('Adicionar item');
    expect(marcarItem).toHaveBeenCalledWith(ID, 'Garantia da proposta', false);
    expect(itens()).toEqual(['Certidão negativa', 'Atestado de capacidade', 'Garantia da proposta']);
    expect(campo().value).toBe('');
    expect(screen.getByText('1 de 3 prontos')).toBeTruthy();
  });

  it('Enter no campo também adiciona', async () => {
    const fonte = await abrir({itens: [], sugestoes: []});
    const marcarItem = vi.spyOn(fonte, 'marcarItem');
    expect(screen.getByText(/^Nenhum item ainda/)).toBeTruthy();
    digitar('Balanço patrimonial');
    await act(async () => fireEvent.keyDown(campo(), {key: 'Enter'}));
    expect(marcarItem).toHaveBeenCalledWith(ID, 'Balanço patrimonial', false);
    expect(screen.getByText('0 de 1 pronto')).toBeTruthy();
  });

  it('item de 121 caracteres não envia e diz o limite; o de 120 envia', async () => {
    const fonte = await abrir(COM_DOIS);
    const marcarItem = vi.spyOn(fonte, 'marcarItem');
    digitar('x'.repeat(121));
    await clicar('Adicionar item');
    expect(marcarItem).not.toHaveBeenCalled();
    expect(screen.getByText('O item pode ter até 120 caracteres (este tem 121).')).toBeTruthy();
    expect(campo().value).toHaveLength(121);
    digitar('x'.repeat(120));
    expect(screen.queryByText(/^O item pode ter até/)).toBeNull();
    await clicar('Adicionar item');
    expect(marcarItem).toHaveBeenCalledWith(ID, 'x'.repeat(120), false);
  });

  it('campo vazio ou item repetido não envia', async () => {
    const fonte = await abrir(COM_DOIS);
    const marcarItem = vi.spyOn(fonte, 'marcarItem');
    digitar('   ');
    await clicar('Adicionar item');
    digitar('Certidão negativa');
    await clicar('Adicionar item');
    expect(screen.getByText('Esse item já está no checklist.')).toBeTruthy();
    expect(marcarItem).not.toHaveBeenCalled();
  });

  it('"Adicionar" numa sugestão manda o texto pronto dela e a tira das sugestões', async () => {
    const fonte = await abrir(COM_DOIS);
    const marcarItem = vi.spyOn(fonte, 'marcarItem');
    const sugestoes = screen.getByRole('list', {name: 'Sugestões da análise'});
    expect(within(sugestoes).getByText(SUGESTAO.texto)).toBeTruthy();
    await act(async () => fireEvent.click(within(sugestoes).getByRole('button', {name: 'Adicionar'})));
    expect(marcarItem).toHaveBeenCalledWith(ID, SUGESTAO.texto, false);
    expect(itens()).toContain(SUGESTAO.texto);
    expect(screen.queryByRole('list', {name: 'Sugestões da análise'})).toBeNull();
  });

  it('falha ao adicionar tira o item da lista e avisa', async () => {
    await abrir(COM_DOIS, {marcarItem: falhar});
    digitar('Garantia da proposta');
    await clicar('Adicionar item');
    expect(await aviso().findByText(FALHA)).toBeTruthy();
    expect(itens()).toEqual(['Certidão negativa', 'Atestado de capacidade']);
  });

  it('remover tira o item e busca as sugestões de novo', async () => {
    const tirarItem = vi.fn<Fonte['tirarItem']>(async () => undefined);
    const checklist = vi
      .fn<Fonte['checklist']>()
      .mockResolvedValueOnce({itens: [item(SUGESTAO.texto)], sugestoes: []})
      .mockResolvedValue({itens: [], sugestoes: [SUGESTAO]});
    await abrir(COM_DOIS, {checklist, tirarItem});
    await clicar(`Remover: ${SUGESTAO.texto}`);
    expect(tirarItem).toHaveBeenCalledWith(ID, SUGESTAO.texto);
    expect(screen.queryByRole('checkbox')).toBeNull();
    const sugestoes = await screen.findByRole('list', {name: 'Sugestões da análise'});
    expect(within(sugestoes).getByText(SUGESTAO.texto)).toBeTruthy();
  });

  it('falha ao remover devolve o item e avisa', async () => {
    await abrir(COM_DOIS, {tirarItem: falhar});
    await clicar('Remover: Certidão negativa');
    expect(await aviso().findByText(FALHA)).toBeTruthy();
    expect(itens()).toContain('Certidão negativa');
  });

  it('falha ao carregar oferece tentar de novo', async () => {
    const checklist = vi
      .fn<Fonte['checklist']>()
      .mockRejectedValueOnce(new Error('A API respondeu 500'))
      .mockResolvedValue(COM_DOIS);
    renderizar(<ChecklistEdital id={ID} />, {fonte: fonteFalsa({checklist})});
    expect(await screen.findByText('Não foi possível carregar o checklist')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Tentar de novo'}));
    expect(await screen.findByText('1 de 2 prontos')).toBeTruthy();
  });
});
