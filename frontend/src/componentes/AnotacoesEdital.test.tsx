// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {Fonte} from '../dados/fonte';
import {ErroFonte} from '../dados/fonteApi';
import type {Anotacao} from '../dados/tipos';
import {fonteFalsa, renderizar, simularDialogo} from '../testes/apoio';
import {AnotacoesEdital} from './AnotacoesEdital';

afterEach(cleanup);
simularDialogo();

const ID = 'pncp~1';
const anotacao = (id: number, texto: string, por: string, minha: boolean): Anotacao => ({
  id,
  texto,
  por,
  em: '2026-11-28T10:15:00-03:00',
  minha,
});
const DUAS = [
  anotacao(1, 'Pedir o atestado ao Carlos', 'ana', true),
  anotacao(2, 'Visita marcada para sexta', 'bia', false),
];

async function abrir(iniciais: Anotacao[], parcial: Partial<Fonte> = {}) {
  const fonte = fonteFalsa({anotacoes: vi.fn(async () => iniciais), ...parcial});
  renderizar(<AnotacoesEdital id={ID} />, {fonte});
  await screen.findByRole('heading', {level: 2, name: 'Anotações'});
  return fonte;
}

const campo = () => screen.getByLabelText('Nova anotação') as HTMLTextAreaElement;
const digitar = (texto: string) => fireEvent.change(campo(), {target: {value: texto}});
const tocar = (nome: string) =>
  act(async () => fireEvent.click(screen.getByRole('button', {name: nome})));
const itens = () => within(screen.getByRole('list', {name: 'Anotações do edital'})).getAllByRole('listitem');
const noAviso = () => within(screen.getByRole('region', {hidden: true}));
// O diálogo de confirmar é um <dialog> aberto pelo `showModal` simulado.
const confirmar = () =>
  act(async () =>
    fireEvent.click(
      within(screen.getByRole('alertdialog', {hidden: true})).getByRole('button', {
        name: 'Apagar',
        hidden: true,
      }),
    ),
  );

describe('AnotacoesEdital', () => {
  it('lista as anotações com quem escreveu e quando; "Apagar" só nas minhas', async () => {
    await abrir(DUAS);
    const [minha, deOutra] = itens();
    expect(within(minha).getByText('Pedir o atestado ao Carlos')).toBeTruthy();
    expect(within(minha).getByText('ana · 28/11/2026 10:15')).toBeTruthy();
    expect(within(minha).getByRole('button', {name: 'Apagar'})).toBeTruthy();
    expect(within(deOutra).getByText('bia · 28/11/2026 10:15')).toBeTruthy();
    expect(within(deOutra).queryByRole('button', {name: 'Apagar'})).toBeNull();
  });

  it('sem anotações diz que não há nenhuma', async () => {
    await abrir([]);
    expect(screen.getByText(/^Nenhuma anotação ainda\./)).toBeTruthy();
    expect(screen.queryByRole('list', {name: 'Anotações do edital'})).toBeNull();
  });

  it('anotar grava o texto aparado, põe no fim da lista e limpa o campo', async () => {
    const anotar = vi.fn<Fonte['anotar']>(async (_id, texto) => anotacao(3, texto, 'ana', true));
    await abrir(DUAS, {anotar});
    digitar('  Conferir a planilha  ');
    await tocar('Anotar');
    expect(anotar).toHaveBeenCalledExactlyOnceWith(ID, 'Conferir a planilha');
    expect(itens()).toHaveLength(3);
    expect(within(itens()[2]).getByText('Conferir a planilha')).toBeTruthy();
    expect(campo().value).toBe('');
  });

  it('campo vazio não grava', async () => {
    const anotar = vi.fn<Fonte['anotar']>();
    await abrir([], {anotar});
    digitar('   ');
    await tocar('Anotar');
    expect(anotar).not.toHaveBeenCalled();
  });

  it('o campo conta até 1000 e não deixa passar disso; texto maior não é enviado', async () => {
    const anotar = vi.fn<Fonte['anotar']>();
    await abrir([], {anotar});
    expect(campo().maxLength).toBe(1000);
    digitar('abc');
    // O milhar sai no formato do idioma (sem o provedor de pt-BR, o do inglês).
    expect(screen.getByText(/^3\/1[.,]000$/)).toBeTruthy();
    // Colado por fora do limite do navegador (o jsdom não aplica o maxlength).
    digitar('x'.repeat(1001));
    await tocar('Anotar');
    expect(anotar).not.toHaveBeenCalled();
    expect(
      screen.getByText('A anotação pode ter até 1000 caracteres (esta tem 1001).'),
    ).toBeTruthy();
  });

  it('409 do teto de 50 mostra a frase da API e mantém o texto', async () => {
    const detalhe = 'você já tem 50 anotações neste edital: apague alguma das suas antes de escrever outra';
    await abrir(DUAS, {
      anotar: async () => {
        throw new ErroFonte('A API respondeu 409', 409, detalhe);
      },
    });
    digitar('Mais uma');
    await tocar('Anotar');
    expect(
      screen.getByText('Você já tem 50 anotações neste edital: apague alguma das suas antes de escrever outra.'),
    ).toBeTruthy();
    expect(campo().value).toBe('Mais uma');
    expect(itens()).toHaveLength(2);
  });

  it('outra falha ao anotar mostra a frase genérica', async () => {
    await abrir([], {
      anotar: async () => {
        throw new ErroFonte('A API respondeu 500', 500);
      },
    });
    digitar('Texto');
    await tocar('Anotar');
    expect(screen.getByText('Não foi possível salvar a anotação. Tente de novo.')).toBeTruthy();
  });

  it('apagar pede confirmação, tira da lista e chama a API', async () => {
    const apagarAnotacao = vi.fn<Fonte['apagarAnotacao']>(async () => undefined);
    await abrir(DUAS, {apagarAnotacao});
    await tocar('Apagar');
    expect(apagarAnotacao).not.toHaveBeenCalled();
    await confirmar();
    expect(apagarAnotacao).toHaveBeenCalledExactlyOnceWith(ID, 1);
    expect(itens()).toHaveLength(1);
    expect(screen.queryByText('Pedir o atestado ao Carlos')).toBeNull();
  });

  it('falha ao apagar devolve a anotação ao lugar e avisa', async () => {
    await abrir(DUAS, {
      apagarAnotacao: async () => {
        throw new ErroFonte('A API respondeu 403', 403, 'só quem escreveu a anotação pode apagá-la');
      },
    });
    await tocar('Apagar');
    await confirmar();
    expect(await noAviso().findByText('Só quem escreveu a anotação pode apagá-la.')).toBeTruthy();
    expect(itens()).toHaveLength(2);
    expect(within(itens()[0]).getByText('Pedir o atestado ao Carlos')).toBeTruthy();
  });

  it('erro ao carregar tem "Tentar de novo"', async () => {
    const anotacoes = vi
      .fn<Fonte['anotacoes']>()
      .mockRejectedValueOnce(new Error('falhou'))
      .mockResolvedValueOnce(DUAS);
    renderizar(<AnotacoesEdital id={ID} />, {fonte: fonteFalsa({anotacoes})});
    expect(await screen.findByText('Não foi possível carregar as anotações')).toBeTruthy();
    await tocar('Tentar de novo');
    expect(await screen.findByText('Visita marcada para sexta')).toBeTruthy();
  });
});
