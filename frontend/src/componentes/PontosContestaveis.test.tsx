// @vitest-environment jsdom
import {cleanup, fireEvent, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {Contestaveis, PontoContestavel} from '../dados/tipos';
import type {Carga} from '../dados/useCarga';
import {fonteFalsa, renderizar} from '../testes/apoio';
import {
  PontosContestaveis,
  agrupar,
  textoDaOpcao,
  textoDaSessao,
  textoDoPrazo,
  textoDoPrazoLido,
} from './PontosContestaveis';

const fundamento164: NonNullable<Contestaveis['prazo']['fundamento']> = {
  chave: 'l14133-art164',
  tipo: 'lei',
  texto: 'art. 164 da Lei nº 14.133/2021',
  status: 'verificado',
  resumo: 'Até 3 dias úteis antes da abertura.',
  fonte: 'https://www.planalto.gov.br/',
  por_analogia: false,
};
const opcao164: Contestaveis['prazo']['opcoes'][number] = {
  regime: 'lei_14133',
  dias_uteis_antes: 3,
  data_limite: '2026-12-04',
  fundamento: fundamento164,
};
const opcao87: Contestaveis['prazo']['opcoes'][number] = {
  regime: 'lei_13303',
  dias_uteis_antes: 5,
  data_limite: '2026-12-02',
  fundamento: {
    ...fundamento164,
    chave: 'l13303-art87-p1',
    texto: 'art. 87, § 1º, da Lei nº 13.303/2016',
  },
};

const prazo = (parcial: Partial<Contestaveis['prazo']> = {}): Contestaveis['prazo'] => ({
  data_sessao: '2026-12-09T11:00:00',
  origem_sessao: 'encerramento',
  data_limite: '2026-12-04',
  data_segura: '2026-12-03',
  dias_uteis_antes: 3,
  dias_uteis_restantes: 5,
  vencido: false,
  origem: 'lei',
  fundamento: fundamento164,
  evidencia: null,
  opcoes: [opcao164],
  edital_mais_curto: false,
  aviso: 'Estimativa: o prazo do edital prevalece.',
  ...parcial,
});

const ponto = (parcial: Partial<PontoContestavel> = {}): PontoContestavel => ({
  id: 'capital-pl-acima-10',
  titulo: 'Patrimônio líquido mínimo acima de 10% do valor estimado',
  forca: 'forte',
  origem: 'lei',
  condicional: false,
  tipo_pedido: 'impugnacao',
  resumo: 'Patrimônio líquido mínimo de R$ 200.000,00: 20% do valor estimado.',
  argumento: 'O edital exige...',
  ressalva: null,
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
  regime: 'lei_14133',
  regime_origem: 'padrao',
  aviso: 'Triagem automática por regras: não é parecer jurídico.',
  prazo: prazo(),
  pontos_contestaveis: [ponto()],
  minuta: '# Rascunho — revisão jurídica obrigatória antes de protocolar\n\ntexto',
  minuta_indisponivel: null,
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

describe('textoDoPrazoLido', () => {
  it('prazo lido pela IA sem acerto medido sai a conferir, nunca como o limite', () => {
    expect(textoDoPrazoLido(prazo())).toBeNull();
    expect(textoDoPrazoLido(prazo({limite_lido_a_conferir: '2026-11-25'}))).toBe(
      'O edital parece indicar o limite 25/11/2026 (lido pela IA, a conferir no trecho).',
    );
    expect(textoDoPrazoLido(prazo({dias_lidos_a_conferir: 5}))).toContain('5 dias úteis');
  });
});

describe('textoDoPrazo', () => {
  it('diz o último dia e quantos dias úteis faltam', () => {
    expect(textoDoPrazo(prazo())).toBe(
      'Limite estimado para impugnar: 04/12/2026 (5 dias úteis, contando hoje).',
    );
    expect(textoDoPrazo(prazo({dias_uteis_restantes: 1}))).toContain('(último dia útil)');
  });

  it('avisa quando já passou e quando não há data de abertura', () => {
    expect(textoDoPrazo(prazo({vencido: true, dias_uteis_restantes: 0}))).toContain(
      '04/12/2026 (já passou).',
    );
    expect(textoDoPrazo(prazo({data_limite: null, vencido: null}))).toBe(
      'Prazo para impugnar: o edital não tem data de sessão conhecida.',
    );
  });

  it('diz qual sessão foi considerada e de que data do cadastro ela veio', () => {
    expect(textoDaSessao(prazo())).toBe(
      'Sessão considerada: 09/12/2026 11:00 (encerramento do recebimento das propostas). Confira no edital.',
    );
    expect(textoDaSessao(prazo({origem_sessao: 'mais_cedo'}))).toContain(
      '(a mais cedo das datas do cadastro)',
    );
    expect(textoDaSessao(prazo({data_sessao: null, origem_sessao: null}))).toBeNull();
  });
});

describe('PontosContestaveis', () => {
  it('mostra a origem do argumento, fundamento, evidência e prazo-limite de cada ponto', () => {
    montar(pronto());
    expect(screen.getByRole('heading', {level: 2, name: 'Pontos contestáveis'})).toBeTruthy();
    expect(screen.getByText('Data segura para protocolar: 03/12/2026.')).toBeTruthy();
    expect(screen.getByText(/04\/12\/2026 \(5 dias úteis, contando hoje\)/)).toBeTruthy();
    expect(screen.getByText(/^Sessão considerada: 09\/12\/2026 11:00/)).toBeTruthy();
    expect(
      screen.getByText(
        'Contagem: 3 dias úteis antes da sessão (art. 164 da Lei nº 14.133/2021).',
      ),
    ).toBeTruthy();
    expect(screen.getByText('Estimativa: o prazo do edital prevalece.')).toBeTruthy();
    expect(screen.queryByText(/deduzido do nome do órgão/)).toBeNull();
    cleanup();
    // Administração direta reconhecida pelo nome não pede confirmação.
    montar(pronto({regime_origem: 'nome_orgao'}));
    expect(screen.queryByText(/deduzido do nome do órgão/)).toBeNull();
    expect(screen.getByText('Regime considerado: Lei 14.133/2021.')).toBeTruthy();
    // No lugar de "tese forte/média", de onde vem o argumento; o caminho é o nome do grupo.
    expect(screen.getByRole('heading', {level: 3, name: 'Vale impugnar'})).toBeTruthy();
    expect(screen.getByText('Limite da lei')).toBeTruthy();
    expect(screen.queryByText(/Tese (forte|média|fraca)/)).toBeNull();
    expect(screen.queryByRole('heading', {name: 'Vale perguntar'})).toBeNull();
    expect(screen.queryByText(/Hipóteses a conferir/)).toBeNull();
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

  it('hipótese fica recolhida, com título próprio e sem linha de fundamento', () => {
    const hipotese = ponto({
      id: 'atestado-acima-50',
      titulo: 'Atestado com quantidade mínima: conferir se passa de 50% da parcela',
      condicional: true,
      forca: 'fraca',
      resumo: 'Verificar quantidade total: o Radar não tem o total da parcela.',
      // Mesmo que a API mandasse fundamentos, o cartão da hipótese não os mostra.
      fundamentos: [{...ponto().fundamentos[0], por_analogia: true}],
      ressalva: 'O limite vale para as parcelas de maior relevância.',
    });
    montar(pronto({regime: 'lei_13303', pontos_contestaveis: [hipotese], minuta: null}));
    expect(screen.getByText(/Regime considerado: estatal/)).toBeTruthy();
    // Só com hipótese, a visão principal diz que não há ponto firme.
    expect(
      screen.getByText('Nenhum ponto firme para impugnar ou perguntar neste edital.'),
    ).toBeTruthy();
    expect(screen.queryByRole('heading', {name: 'Vale impugnar'})).toBeNull();
    const gatilho = screen.getByRole('button', {name: /Hipóteses a conferir \(1\)/});
    expect(gatilho.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(gatilho);
    expect(gatilho.getAttribute('aria-expanded')).toBe('true');
    expect(
      screen.getByText('Atestado com quantidade mínima: conferir se passa de 50% da parcela'),
    ).toBeTruthy();
    expect(screen.getByText('A conferir')).toBeTruthy();
    expect(screen.queryByText(/Fundamento:/)).toBeNull();
    expect(screen.queryByText(/A conferir no inteiro teor/)).toBeNull();
    expect(screen.queryByText(/Ressalva:/)).toBeNull();
    expect(screen.queryByText(/Limite da lei|Entendimento do TCU|Analogia/)).toBeNull();
  });

  it('separa o que vale impugnar do que vale perguntar e esconde a tese fraca', () => {
    const pergunta = ponto({
      id: 'consorcio-vedado',
      titulo: 'Consórcio vedado: pedir a justificativa',
      tipo_pedido: 'esclarecimento',
      forca: 'fraca',
      origem: 'analogia',
      resumo: 'Consórcio vedado. Peça que o órgão indique a justificativa.',
      fundamentos: [{...ponto().fundamentos[0], por_analogia: true}],
      ressalva: 'Vedar consórcio é decisão discricionária.',
    });
    const fraca = ponto({
      id: 'vinculo-empregaticio',
      titulo: 'Vínculo empregatício exigido do responsável técnico',
      forca: 'fraca',
      origem: 'analogia',
    });
    const doTcu = ponto({
      id: 'atestado-limite-tempo-local',
      titulo: 'Atestado limitado no tempo',
      forca: 'media',
      origem: 'tcu',
      fundamentos: [],
    });
    montar(pronto({regime: 'lei_13303', pontos_contestaveis: [doTcu, pergunta, fraca]}));
    expect(screen.getByRole('heading', {level: 3, name: 'Vale impugnar'})).toBeTruthy();
    expect(screen.getByRole('heading', {level: 3, name: 'Vale perguntar'})).toBeTruthy();
    expect(screen.getByText('Atestado limitado no tempo')).toBeTruthy();
    expect(screen.getByText('Entendimento do TCU')).toBeTruthy();
    // Pergunta aparece mesmo fraca: perguntar não afirma tese.
    expect(screen.getByText('Consórcio vedado: pedir a justificativa')).toBeTruthy();
    expect(screen.getByText('Analogia (estatal)')).toBeTruthy();
    expect(
      screen.getByText('Fundamento: art. 69, § 4º, da Lei nº 14.133/2021 (por analogia).'),
    ).toBeTruthy();
    expect(screen.getByText('Ressalva: Vedar consórcio é decisão discricionária.')).toBeTruthy();
    // A tese fraca de impugnação não aparece; a tela só diz que ela existe.
    expect(screen.queryByText('Vínculo empregatício exigido do responsável técnico')).toBeNull();
    expect(
      screen.getByText('Mais 1 tese fraca de impugnação ficou fora desta tela e da minuta.'),
    ).toBeTruthy();
    expect(screen.queryByText(/^Tese fraca$/)).toBeNull();
    expect(screen.queryByText(/Nenhum ponto firme/)).toBeNull();
  });

  it('agrupa por caminho: impugnar, perguntar, hipóteses e a contagem das fracas', () => {
    const grupos = agrupar([
      ponto({id: 'a'}),
      ponto({id: 'b', forca: 'media'}),
      ponto({id: 'c', forca: 'fraca'}),
      ponto({id: 'd', forca: 'fraca'}),
      ponto({id: 'e', tipo_pedido: 'esclarecimento', forca: 'fraca'}),
      ponto({id: 'f', condicional: true, forca: 'fraca'}),
      // Hipótese de pergunta continua hipótese.
      ponto({id: 'g', condicional: true, tipo_pedido: 'esclarecimento', forca: 'fraca'}),
    ]);
    expect(grupos.impugnar.map(p => p.id)).toEqual(['a', 'b']);
    expect(grupos.perguntar.map(p => p.id)).toEqual(['e']);
    expect(grupos.hipoteses.map(p => p.id)).toEqual(['f', 'g']);
    expect(grupos.fracas).toBe(2);
  });

  it('pede confirmação quando o regime veio do nome do órgão', () => {
    montar(pronto({regime: 'lei_13303', regime_origem: 'nome_orgao'}));
    expect(
      screen.getByText(/O regime foi deduzido do nome do órgão: confirme no edital\./),
    ).toBeTruthy();
  });

  it('regime não identificado: mostra os dois prazos, pede confirmação e não oferece minuta', () => {
    const motivo = 'Minuta indisponível: o Radar não identificou se o órgão é estatal.';
    montar(
      pronto({
        regime: 'nao_identificado',
        regime_origem: 'padrao',
        prazo: prazo({
          data_limite: '2026-12-02',
          data_segura: '2026-12-01',
          dias_uteis_antes: 5,
          dias_uteis_restantes: 3,
          fundamento: opcao87.fundamento,
          opcoes: [opcao164, opcao87],
        }),
        minuta: null,
        minuta_indisponivel: motivo,
      }),
    );
    expect(screen.getByText(/Regime considerado: não identificado\./)).toBeTruthy();
    expect(screen.getByText('Data segura para protocolar: 01/12/2026.')).toBeTruthy();
    expect(screen.getByText(textoDaOpcao(opcao164))).toBeTruthy();
    expect(screen.getByText(textoDaOpcao(opcao87))).toBeTruthy();
    expect(textoDaOpcao(opcao87)).toBe(
      'Se for empresa pública ou sociedade de economia mista: 5 dias úteis antes da sessão, limite 02/12/2026 (art. 87, § 1º, da Lei nº 13.303/2016).',
    );
    expect(textoDaOpcao({...opcao164, data_limite: null})).toContain('limite sem data de sessão');
    expect(screen.getByText(motivo)).toBeTruthy();
    expect(screen.queryByRole('button', {name: 'Copiar minuta'})).toBeNull();
  });

  it('regime conhecido não repete o prazo em linhas por regime', () => {
    montar(pronto());
    expect(screen.queryByText(/^Se for /)).toBeNull();
  });

  it('diz na tela quando a minuta foi reprovada ou não pode sair', () => {
    const motivo = 'Minuta indisponível: o texto montado traria citação que não está no catálogo.';
    montar(pronto({minuta: null, minuta_indisponivel: motivo}));
    expect(screen.getByText(motivo)).toBeTruthy();
    expect(screen.queryByRole('button', {name: 'Copiar minuta'})).toBeNull();
    expect(screen.getByText('Limite da lei')).toBeTruthy();
  });

  it('prazo vencido não mostra data segura; prazo do edital diz a origem', () => {
    montar(pronto({prazo: prazo({vencido: true, dias_uteis_restantes: 0})}));
    expect(screen.queryByText(/Data segura/)).toBeNull();
    expect(screen.getByText(/04\/12\/2026 \(já passou\)/)).toBeTruthy();
    cleanup();
    montar(pronto({prazo: prazo({origem: 'edital', dias_uteis_antes: null})}));
    expect(screen.getByText('Prazo lido no próprio edital.')).toBeTruthy();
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
