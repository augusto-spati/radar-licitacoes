// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {Fonte} from '../dados/fonte';
import {ErroFonte} from '../dados/fonteApi';
import type {Analise, Contestacao, ItemAnalise} from '../dados/tipos';
import {analiseSemItens, fonteFalsa, renderizar, simularDialogo} from '../testes/apoio';
import {Aderencia, trechoContestado, useContestacoesNovas} from './Aderencia';

afterEach(cleanup);
simularDialogo();

const ID = 'pncp~1';
const item = (parcial: Partial<ItemAnalise> = {}): ItemAnalise => ({
  campo: 'capital_social_minimo',
  situacao: 'atende',
  exigido: 'R$ 100.000,00',
  perfil: 'R$ 500.000,00',
  motivo: 'perfil ≥ exigido',
  trecho: 'capital social mínimo de R$ 100.000,00',
  documento: 'Edital',
  pagina: 12,
  verificacao: '',
  medido: true,
  ...parcial,
});
const SEM_TRECHO = item({campo: 'atestados', situacao: 'verificar', trecho: null});
const contestacao = (parcial: Partial<Contestacao> = {}): Contestacao => ({
  campo: 'capital_social_minimo',
  trecho: 'capital social mínimo de R$ 100.000,00',
  tipo: 'errado',
  texto: 'o edital pede 10% do valor',
  por: 'bia',
  em: '2026-11-28T10:15:00-03:00',
  ...parcial,
});
const analise = (parcial: Partial<Analise> = {}): Analise =>
  analiseSemItens(ID, {itens: [item(), SEM_TRECHO], ...parcial});

function montar(dados: Analise, parcial: Partial<Fonte> = {}) {
  const contestar = vi.fn<Fonte['contestar']>(async (_id, {campo, trecho = '', tipo, texto = null}) => ({
    campo,
    trecho,
    tipo,
    texto,
    por: 'ana',
    em: '2026-11-29T09:00:00-03:00',
  }));
  // O estado das contestações novas mora em quem carrega a análise (a página do edital).
  function NoEdital() {
    const novas = useContestacoesNovas();
    return (
      <Aderencia
        id={ID}
        carga={{estado: 'pronto', dados}}
        onTentarDeNovo={() => undefined}
        novas={novas}
      />
    );
  }
  renderizar(<NoEdital />, {fonte: fonteFalsa({contestar, ...parcial})});
  return contestar;
}

const abrirDialogo = async (campo: string) => {
  await act(async () =>
    fireEvent.click(screen.getByRole('button', {name: `Está errado: ${campo}`})),
  );
  return within(screen.getByRole('dialog', {hidden: true}));
};
const registrar = (dialogo: ReturnType<typeof within>) =>
  act(async () =>
    fireEvent.click(dialogo.getByText('Registrar').closest('button') as HTMLElement),
  );
const escrever = (dialogo: ReturnType<typeof within>, texto: string) =>
  fireEvent.change(dialogo.getByLabelText(/^O que você viu/), {target: {value: texto}});

describe('Aderencia: a análise está errada', () => {
  it('cada exigência tem "Está errado" e a tela diz que o veredito não muda', () => {
    montar(analise());
    expect(screen.getByRole('button', {name: 'Está errado: Capital social mínimo'})).toBeTruthy();
    expect(screen.getByRole('button', {name: 'Está errado: Atestado técnico'})).toBeTruthy();
    expect(screen.getByText(/registra o ponto para a conferência; o veredito não muda\.$/)).toBeTruthy();
    expect(screen.queryByRole('dialog', {hidden: true})).toBeNull();
  });

  it('registra "a leitura está errada" com o campo, o trecho e o texto, e mostra no item', async () => {
    const contestar = montar(analise());
    const dialogo = await abrirDialogo('Capital social mínimo');
    expect(dialogo.getAllByRole('radio', {hidden: true})).toHaveLength(2);
    expect((dialogo.getByLabelText('A leitura está errada') as HTMLInputElement).checked).toBe(true);
    expect((dialogo.getByLabelText('Faltou uma exigência') as HTMLInputElement).checked).toBe(false);
    escrever(dialogo, '  o edital pede 10% do valor  ');
    await registrar(dialogo);
    expect(contestar).toHaveBeenCalledExactlyOnceWith(ID, {
      campo: 'capital_social_minimo',
      trecho: 'capital social mínimo de R$ 100.000,00',
      tipo: 'errado',
      texto: 'o edital pede 10% do valor',
    });
    expect(screen.queryByRole('dialog', {hidden: true})).toBeNull();
    expect(
      screen.getByText(
        'Apontado por ana, 29/11/2026 09:00: A leitura está errada — o edital pede 10% do valor',
      ),
    ).toBeTruthy();
  });

  it('"faltou uma exigência" sem texto vai com o tipo certo e texto nulo', async () => {
    const contestar = montar(analise());
    const dialogo = await abrirDialogo('Capital social mínimo');
    await act(async () => fireEvent.click(dialogo.getByLabelText('Faltou uma exigência')));
    await registrar(dialogo);
    expect(contestar).toHaveBeenCalledExactlyOnceWith(
      ID,
      expect.objectContaining({tipo: 'faltou', texto: null}),
    );
  });

  it('trecho de 600 caracteres vai cortado em 500 e a contestação casa com o item', async () => {
    const longo = 'x'.repeat(600);
    const contestar = montar(analise({itens: [item({trecho: longo})]}));
    await registrar(await abrirDialogo('Capital social mínimo'));
    const enviado = contestar.mock.calls[0][1];
    expect(enviado.trecho).toBe('x'.repeat(500));
    expect(screen.getByText('Apontado por ana, 29/11/2026 09:00: A leitura está errada')).toBeTruthy();
    expect(screen.queryByText('Outras observações sobre a análise')).toBeNull();
  });

  it('o trecho é aparado antes e depois do corte, como a API grava', () => {
    expect(trechoContestado(null)).toBe('');
    expect(trechoContestado(`  ${'a'.repeat(499)} ${'b'.repeat(50)}`)).toBe('a'.repeat(499));
  });

  it('"faltou" em item sem trecho exige dizer o quê', async () => {
    const contestar = montar(analise());
    const dialogo = await abrirDialogo('Atestado técnico');
    await act(async () => fireEvent.click(dialogo.getByLabelText('Faltou uma exigência')));
    await registrar(dialogo);
    expect(contestar).not.toHaveBeenCalled();
    expect(dialogo.getByText('Diga qual exigência faltou.')).toBeTruthy();
    escrever(dialogo, 'faltou a visita técnica');
    await registrar(dialogo);
    expect(contestar).toHaveBeenCalledExactlyOnceWith(ID, {
      campo: 'atestados',
      trecho: '',
      tipo: 'faltou',
      texto: 'faltou a visita técnica',
    });
  });

  it('texto acima de 500 caracteres não é enviado', async () => {
    const contestar = montar(analise());
    const dialogo = await abrirDialogo('Capital social mínimo');
    escrever(dialogo, 'y'.repeat(501));
    await registrar(dialogo);
    expect(contestar).not.toHaveBeenCalled();
    expect(dialogo.getByText('O texto pode ter até 500 caracteres (este tem 501).')).toBeTruthy();
  });

  it('contestações já registradas aparecem no item; as que não casam, em "Outras observações"', () => {
    montar(
      analise({
        contestacoes: [
          contestacao(),
          contestacao({campo: 'visita_tecnica', trecho: 'visita obrigatória', tipo: 'faltou', texto: null}),
          // Mesmo campo, outro trecho (a análise foi refeita e o texto mudou): não casa.
          contestacao({trecho: 'capital de 5%', texto: 'trecho antigo'}),
        ],
      }),
    );
    expect(
      screen.getByText(
        'Apontado por bia, 28/11/2026 10:15: A leitura está errada — o edital pede 10% do valor',
      ),
    ).toBeTruthy();
    const titulo = screen.getByRole('heading', {name: 'Outras observações sobre a análise'});
    const outras = within(titulo.parentElement as HTMLElement);
    expect(
      outras.getByText('Visita técnica · bia, 28/11/2026 10:15: Faltou uma exigência'),
    ).toBeTruthy();
    expect(
      outras.getByText(
        'Capital social mínimo · bia, 28/11/2026 10:15: A leitura está errada — trecho antigo',
      ),
    ).toBeTruthy();
  });

  it('falha ao registrar mantém o diálogo aberto com a frase (a da API no 409)', async () => {
    const detalhe = 'o edital já tem 100 contestações da análise registradas';
    montar(analise(), {
      contestar: async () => {
        throw new ErroFonte('A API respondeu 409', 409, detalhe);
      },
    });
    const dialogo = await abrirDialogo('Capital social mínimo');
    await registrar(dialogo);
    expect(
      dialogo.getByText('O edital já tem 100 contestações da análise registradas.'),
    ).toBeTruthy();
    expect(screen.queryByText(/^Apontado por/)).toBeNull();
  });

  it('"Cancelar" fecha sem registrar', async () => {
    const contestar = montar(analise());
    const dialogo = await abrirDialogo('Capital social mínimo');
    await act(async () =>
      fireEvent.click(dialogo.getByText('Cancelar').closest('button') as HTMLElement),
    );
    expect(contestar).not.toHaveBeenCalled();
    expect(screen.queryByRole('dialog', {hidden: true})).toBeNull();
  });
});
