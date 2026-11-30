// @vitest-environment jsdom
import {cleanup, fireEvent, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {Contestaveis, PontoContestavel} from '../dados/tipos';
import type {Carga} from '../dados/useCarga';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {PontosContestaveis, textoDoPrazo} from './PontosContestaveis';

const prazo = (parcial: Partial<Contestaveis['prazo']> = {}): Contestaveis['prazo'] => ({
  data_abertura: '2026-12-09T11:00:00',
  data_limite: '2026-12-04',
  dias_uteis_antes: 3,
  dias_uteis_restantes: 5,
  vencido: false,
  origem: 'lei',
  fundamento: null,
  evidencia: null,
  aviso: 'Estimativa: o prazo do edital prevalece.',
  ...parcial,
});

const ponto = (parcial: Partial<PontoContestavel> = {}): PontoContestavel => ({
  id: 'capital-pl-acima-10',
  titulo: 'Patrimônio líquido mínimo acima de 10% do valor estimado',
  forca: 'forte',
  condicional: false,
  tipo_pedido: 'impugnacao',
  resumo: 'Patrimônio líquido mínimo de R$ 200.000,00: 20% do valor estimado.',
  argumento: 'O edital exige...',
  fundamentos: [
    {
      chave: 'l14133-art69-p4',
      tipo: 'lei',
      texto: 'art. 69, § 4º, da Lei nº 14.133/2021',
      status: 'verificado',
      resumo: 'Até 10% do valor estimado.',
      fonte: 'https://www.planalto.gov.br/',
      por_analogia: false,
    },
    {
      chave: 'ac-1321-2020-plenario',
      tipo: 'acordao',
      texto: 'Acórdão TCU nº 1321/2020-Plenário',
      status: 'secundario',
      resumo: 'Percentual justificado nos autos.',
      fonte: 'https://licitacoesecontratos.tcu.gov.br/',
      por_analogia: false,
    },
  ],
  evidencias: [
    {
      campo: 'patrimonio_liquido_minimo',
      trecho: 'patrimônio líquido mínimo de R$ 200.000,00',
      documento: 'edital.pdf',
      pagina: 14,
    },
  ],
  ...parcial,
});

const dados = (parcial: Partial<Contestaveis> = {}): Contestaveis => ({
  id_publico: 'pncp~1-1-1/2026',
  analisado: true,
  versao_catalogo: '2026-11-29',
  regime: '14133',
  regime_origem: 'padrao',
  aviso: 'Triagem automática por regras: não é parecer jurídico.',
  prazo: prazo(),
  pontos_contestaveis: [ponto()],
  minuta: '# Rascunho — revisão jurídica obrigatória antes de protocolar\n\ntexto',
  minuta_cabecalho: 'Rascunho — revisão jurídica obrigatória antes de protocolar',
  minuta_arquivo: 'minuta-pncp-1-1-1-2026.md',
  ...parcial,
});

function montar(carga: Carga<Contestaveis | null>) {
  const tentar = vi.fn();
  renderizar(<PontosContestaveis carga={carga} onTentarDeNovo={tentar} />, {fonte: fonteFalsa()});
  return tentar;
}

const pronto = (parcial: Partial<Contestaveis> = {}): Carga<Contestaveis | null> => ({
  estado: 'pronto',
  dados: dados(parcial),
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('textoDoPrazo', () => {
  it('diz o último dia e quantos dias úteis faltam', () => {
    expect(textoDoPrazo(prazo())).toBe(
      'Prazo-limite estimado para impugnar ou pedir esclarecimento: 04/12/2026 (5 dias úteis, contando hoje).',
    );
    expect(textoDoPrazo(prazo({dias_uteis_restantes: 1}))).toContain('(último dia útil)');
  });

  it('avisa quando já passou e quando não há data de abertura', () => {
    expect(textoDoPrazo(prazo({vencido: true, dias_uteis_restantes: 0}))).toContain(
      '04/12/2026 (já passou).',
    );
    expect(textoDoPrazo(prazo({data_limite: null, vencido: null}))).toBe(
      'Prazo-limite: o edital não tem data de abertura conhecida.',
    );
  });
});

describe('PontosContestaveis', () => {
  it('mostra força, fundamento, evidência e prazo-limite de cada ponto', () => {
    montar(pronto());
    expect(screen.getByRole('heading', {level: 2, name: 'Pontos contestáveis'})).toBeTruthy();
    expect(screen.getByText(/04\/12\/2026 \(5 dias úteis, contando hoje\)/)).toBeTruthy();
    expect(screen.getByText('Estimativa: o prazo do edital prevalece.')).toBeTruthy();
    expect(screen.getByText('Regime considerado: Lei 14.133/2021.')).toBeTruthy();
    expect(screen.getByText('Tese forte')).toBeTruthy();
    expect(screen.getByText('Caminho sugerido: impugnação.')).toBeTruthy();
    expect(screen.getByText('Fundamento: art. 69, § 4º, da Lei nº 14.133/2021.')).toBeTruthy();
    expect(
      screen.getByText(
        'A conferir no inteiro teor antes de citar: Acórdão TCU nº 1321/2020-Plenário.',
      ),
    ).toBeTruthy();
    expect(
      screen.getByText('“patrimônio líquido mínimo de R$ 200.000,00” (edital.pdf, página 14)'),
    ).toBeTruthy();
    expect(screen.getByText('Triagem, não parecer jurídico')).toBeTruthy();
  });

  it('ponto condicional sai como "A verificar", com a analogia marcada no regime estatal', () => {
    const condicional = ponto({
      condicional: true,
      forca: 'fraca',
      fundamentos: [{...ponto().fundamentos[0], por_analogia: true}],
    });
    montar(pronto({regime: '13303-analogia', pontos_contestaveis: [condicional]}));
    expect(screen.getByText('A verificar')).toBeTruthy();
    expect(screen.queryByText(/Caminho sugerido/)).toBeNull();
    expect(
      screen.getByText('Fundamento: art. 69, § 4º, da Lei nº 14.133/2021 (por analogia).'),
    ).toBeTruthy();
    expect(screen.getByText(/Regime considerado: estatal/)).toBeTruthy();
  });

  it('copia a minuta e avisa', async () => {
    const escrever = vi.fn(async () => undefined);
    vi.stubGlobal('navigator', {clipboard: {writeText: escrever}});
    montar(pronto());
    expect(
      screen.getByText(/Rascunho — revisão jurídica obrigatória antes de protocolar\./),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Copiar minuta'}));
    expect(await screen.findByText('Minuta copiada.')).toBeTruthy();
    expect(escrever).toHaveBeenCalledWith(dados().minuta);
  });

  it('baixa a minuta como arquivo .md', () => {
    const criar = vi.fn(() => 'blob:minuta');
    const revogar = vi.fn();
    vi.stubGlobal('URL', {createObjectURL: criar, revokeObjectURL: revogar});
    const baixados: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      baixados.push(this.download);
    });
    montar(pronto());
    fireEvent.click(screen.getByRole('button', {name: 'Baixar minuta'}));
    expect(baixados).toEqual(['minuta-pncp-1-1-1-2026.md']);
    expect(criar).toHaveBeenCalledTimes(1);
    expect(revogar).toHaveBeenCalledWith('blob:minuta');
  });

  it('sem análise mostra só o prazo; analisado sem pontos diz que nada apareceu', () => {
    montar(pronto({analisado: false, pontos_contestaveis: [], minuta: null}));
    expect(screen.getByText(/ainda não foi analisado/)).toBeTruthy();
    expect(screen.getByText(/04\/12\/2026/)).toBeTruthy();
    expect(screen.queryByRole('button', {name: 'Copiar minuta'})).toBeNull();
    cleanup();
    montar(pronto({pontos_contestaveis: [], minuta: null}));
    expect(screen.getByText(/Nenhum ponto do catálogo apareceu/)).toBeTruthy();
  });

  it('sem dados, carregando e erro', () => {
    montar({estado: 'pronto', dados: null});
    expect(screen.getByText('Sem pontos contestáveis para este edital.')).toBeTruthy();
    cleanup();
    montar({estado: 'carregando'});
    expect(screen.getByRole('status', {name: 'Carregando pontos contestáveis'})).toBeTruthy();
    cleanup();
    const tentar = montar({estado: 'erro'});
    fireEvent.click(screen.getByRole('button', {name: 'Tentar de novo'}));
    expect(tentar).toHaveBeenCalledTimes(1);
  });
});
