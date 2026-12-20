import {describe, expect, expectTypeOf, it} from 'vitest';
import type {Linha, UF} from './tipos';
import {
  naturezaDoObjeto,
  corteProvavel,
  LINHAS,
  UFS,
  ehLinha,
  ehUF,
  diasAteEncerrar,
  ehNovo,
  nomeCampo,
  estaDesatualizado,
  formatarCnpj,
  formatarData,
  formatarDataHora,
  formatarDia,
  formatarHora,
  formatarPercentual,
  formatarReais,
  formatarPrazo,
  formatarValor,
  localidade,
  localidadeComOrigem,
  localidadeDoEdital,
  regiaoDoEdital,
  nomeLinha,
  valorComOrigem,
  valorDoEdital,
  NOMES_FONTE,
  idNaFonte,
  quemTriou,
  ordemAplicavel,
  porEmPrimeiro,
  textoDoPrazo,
  hojeEmBrasilia,
  somarDias,
  somarMeses,
} from './formatos';

// 26/11/2026 12:00 em Brasília.
const agora = new Date('2026-11-26T12:00:00-03:00');

describe('formatarValor', () => {
  it('acima de 1 milhão usa "mi" com 2 casas', () => {
    expect(formatarValor('1369661.52')).toBe('R$ 1,37 mi');
  });
  it('a partir de mil usa "mil" sem casas', () => {
    expect(formatarValor('845000')).toBe('R$ 845 mil');
    expect(formatarValor('1000')).toBe('R$ 1 mil');
  });
  it('abaixo de mil mostra o valor cheio, com espaço comum (sem NBSP)', () => {
    expect(formatarValor('999.5')).toBe('R$ 999,50');
    expect(formatarValor('0')).toBe('R$ 0,00');
  });
  it('nulo vira travessão', () => {
    expect(formatarValor(null)).toBe('—');
  });
  it('perto de 1 milhão não escreve "R$ 1.000 mil"', () => {
    expect(formatarValor('999499')).toBe('R$ 999 mil');
    expect(formatarValor('999500')).toBe('R$ 1,00 mi');
    expect(formatarValor('999999.99')).toBe('R$ 1,00 mi');
    expect(formatarValor('1000000')).toBe('R$ 1,00 mi');
  });
  it('texto que não é número vira travessão', () => {
    expect(formatarValor('abc')).toBe('—');
    expect(formatarValor('')).toBe('—');
  });
});

describe('formatarPrazo', () => {
  it('nulo vira travessão', () => {
    expect(formatarPrazo(null, agora)).toBe('—');
  });
  it('nulo adiado sem data nova vira "data a confirmar"', () => {
    expect(formatarPrazo(null, agora, true)).toBe('data a confirmar');
    expect(formatarPrazo('2026-11-27T08:00:00', agora, true)).toBe('encerra amanhã · 27/11');
  });
  it('hoje mostra a hora', () => {
    expect(formatarPrazo('2026-11-26T14:30:00', agora)).toBe('encerra hoje · 14:30');
  });
  it('amanhã diz "amanhã", não "1 dias"', () => {
    expect(formatarPrazo('2026-11-27T08:00:00', agora)).toBe('encerra amanhã · 27/11');
  });
  it('dias futuros contam por dia de calendário em Brasília', () => {
    expect(formatarPrazo('2026-11-28T08:00:00', agora)).toBe('encerra em 2 dias · 28/11');
    expect(formatarPrazo('2026-12-10T08:00:00', agora)).toBe('encerra em 14 dias · 10/12');
  });
  it('perto da meia-noite de Brasília o dia não escorrega por UTC', () => {
    // 23:30 em Brasília de 26/11 já é 27/11 em UTC.
    const tarde = new Date('2026-11-26T23:30:00-03:00');
    expect(formatarPrazo('2026-11-27T08:00:00', tarde)).toBe('encerra amanhã · 27/11');
    expect(formatarPrazo('2026-11-26T23:59:00', tarde)).toBe('encerra hoje · 23:59');
  });
  it('já encerrado mostra a data', () => {
    expect(formatarPrazo('2026-11-20T08:00:00', agora)).toBe('encerrado · 20/11');
    expect(formatarPrazo('2026-11-26T09:00:00', agora)).toBe('encerrado · 26/11');
  });
});

describe('estaDesatualizado', () => {
  it('nulo conta como desatualizado', () => {
    expect(estaDesatualizado(null, agora)).toBe(true);
  });
  it('até 36 h está atualizado; acima, não', () => {
    expect(estaDesatualizado('2026-11-25T00:00:00-03:00', agora)).toBe(false); // 36 h exatas
    expect(estaDesatualizado('2026-11-24T23:59:00-03:00', agora)).toBe(true);
    expect(estaDesatualizado('2026-11-26T11:00:00-03:00', agora)).toBe(false);
  });
});

describe('formatarDataHora', () => {
  it('mostra dd/mm/aaaa HH:MM no relógio de Brasília', () => {
    expect(formatarDataHora('2026-11-25T10:16:40')).toBe('25/11/2026 10:16');
    expect(formatarDataHora('2026-11-26T01:30:00Z')).toBe('25/11/2026 22:30');
  });
  it('nulo vira travessão', () => {
    expect(formatarDataHora(null)).toBe('—');
  });
});

describe('formatarData', () => {
  it('mostra dd/mm/aaaa no relógio de Brasília', () => {
    expect(formatarData('2026-11-26T01:30:00Z')).toBe('25/11/2026');
    expect(formatarData(null)).toBe('—');
  });
});

describe('textoDoPrazo', () => {
  const prazo = {
    tipo: 'sessao' as const,
    data: null,
    hora: null,
    data_hora: null,
    data_fim: null,
    dias_antes: null,
    dias_uteis: false,
    trecho: 't',
    documento: null,
    pagina: null,
    medido: false,
  };
  it('data com e sem hora, sem passar por fuso', () => {
    expect(textoDoPrazo({...prazo, data: '2026-12-10', hora: '09:30'})).toBe(
      '10/12/2026 às 09:30',
    );
    expect(textoDoPrazo({...prazo, data: '2026-12-01'})).toBe('01/12/2026');
    expect(formatarDia('2026-01-31')).toBe('31/01/2026');
  });
  it('período da visita e prazo relativo', () => {
    expect(textoDoPrazo({...prazo, data: '2026-12-01', data_fim: '2026-12-05'})).toBe(
      'de 01/12/2026 a 05/12/2026',
    );
    expect(textoDoPrazo({...prazo, dias_antes: 3, dias_uteis: true})).toBe(
      'até 3 dias úteis antes da abertura',
    );
    expect(textoDoPrazo({...prazo, dias_antes: 1, dias_uteis: true})).toBe(
      'até 1 dia útil antes da abertura',
    );
    expect(textoDoPrazo({...prazo, data: '2026-12-04', dias_antes: 2})).toBe(
      '04/12/2026; até 2 dias antes da abertura',
    );
  });
});

describe('formatarPercentual', () => {
  it('fração vira percentual inteiro arredondado', () => {
    expect(formatarPercentual('0.2415')).toBe('24%');
    expect(formatarPercentual('0.3149')).toBe('31%');
    expect(formatarPercentual('0.75')).toBe('75%');
    expect(formatarPercentual('0.70')).toBe('70%');
  });
  it('meio arredonda para cima, sem erro de ponto flutuante', () => {
    expect(formatarPercentual('0.285')).toBe('29%');
    expect(formatarPercentual('0.245')).toBe('25%');
    expect(formatarPercentual(null)).toBe('—');
    expect(formatarPercentual('x')).toBe('—');
  });
});

describe('formatarHora', () => {
  it('mostra HH:MM em Brasília, com ou sem fuso no texto', () => {
    expect(formatarHora('2026-11-26T13:09:37.476379-03:00')).toBe('13:09');
    expect(formatarHora('2026-11-26T16:05:00Z')).toBe('13:05');
  });
});

describe('formatarCnpj', () => {
  it('aplica a máscara de 14 dígitos', () => {
    expect(formatarCnpj('13127340000120')).toBe('13.127.340/0001-20');
  });
  it('fora do formato devolve como veio; nulo (fontes sem CNPJ) vira travessão', () => {
    expect(formatarCnpj('123')).toBe('123');
    expect(formatarCnpj(null)).toBe('—');
  });
});

describe('fontes', () => {
  it('cada fonte tem seu nome de tela', () => {
    expect(NOMES_FONTE).toEqual({
      pncp: 'PNCP',
      sanepar: 'Sanepar',
      compesa: 'Compesa',
      dae_jundiai: 'DAE Jundiaí',
      caesb: 'Caesb',
    });
  });
  it('idNaFonte tira o prefixo "fonte~" e mantém o resto', () => {
    expect(idNaFonte('sanepar~OE-345/26')).toBe('OE-345/26');
    expect(idNaFonte('pncp~13127340000120-1-000036/2025')).toBe('13127340000120-1-000036/2025');
    expect(idNaFonte('sanepar~OE~estranho')).toBe('OE~estranho');
    expect(idNaFonte('sem-separador')).toBe('sem-separador');
  });
});

describe('localidade', () => {
  it('junta município e UF; o que faltar vira travessão', () => {
    expect(localidade('Holambra', 'SP')).toBe('Holambra/SP');
    expect(localidade(null, 'SP')).toBe('—/SP');
    expect(localidade(null, null)).toBe('—');
  });
});

describe('dados tirados do edital', () => {
  const dados = {
    valor_estimado: null,
    orcamento_sigiloso: false,
    valor_do_edital: false,
    municipio: null,
    uf: 'PR',
    municipio_do_edital: false,
    fonte: 'pncp' as const,
    objeto: 'Obra de saneamento',
  };

  it('orçamento sigiloso sem valor vira "sigiloso"; com valor, vale o valor', () => {
    expect(valorDoEdital(dados)).toBe('—');
    expect(valorDoEdital({...dados, orcamento_sigiloso: true})).toBe('sigiloso');
    expect(valorDoEdital({...dados, valor_estimado: '845000', orcamento_sigiloso: true})).toBe(
      'R$ 845 mil',
    );
  });

  it('o detalhe diz quando o valor ou o município veio do edital', () => {
    const doEdital = {
      ...dados,
      valor_estimado: '845000',
      valor_do_edital: true,
      municipio: 'Curitiba',
      municipio_do_edital: true,
    };
    expect(valorComOrigem(doEdital)).toBe('R$ 845 mil (lido pela IA no edital, a conferir)');
    expect(localidadeComOrigem(doEdital)).toBe('Curitiba/PR (lido pela IA no edital, a conferir)');
    expect(valorComOrigem({...dados, valor_estimado: '845000'})).toBe('R$ 845 mil');
    expect(localidadeComOrigem(dados)).toBe('—/PR');
  });
});

describe('região da Sanepar', () => {
  const sanepar = (objeto: string) => ({fonte: 'sanepar' as const, objeto});

  it('tira o nome da gerência regional do objeto, com acento e até a sigla', () => {
    const casos: [string, string][] = [
      ['NA AREA DE ABRANGENCIA DA GERENCIA OPERACIONAL REGIONAL DE UMUARAMA - GRUM, CONFORME', 'Região de Umuarama'],
      ['NO AMBITO DA GERENCIA REGIONAL CASCAVEL, COM O OBJETIVO', 'Região de Cascavel'],
      ['DA GERENCIA OPERACIONAL REGIONAL CURITIBA SUL - GRCS, COM', 'Região de Curitiba Sul'],
      ['DA GERENCIA OPERACIONAL REGIONAL DE PATO BRANCO (GRPB), CONFORME', 'Região de Pato Branco'],
      ['PERTENCENTE A GERENCIA REGIONAL DE PONTA GROSSA GRPG, COM', 'Região de Ponta Grossa'],
      ['DA GERENCIA DE REGIONAL DE CASCAVEL GRCA, COM', 'Região de Cascavel'],
      ['DA GERENCIA OPERACIONAL REGIONAL DE MARINGA GRMA, CONFORME', 'Região de Maringá'],
      ['DA GERENCIA REGIONAL LONDRINA CAMBE - GRLC, COM', 'Região de Londrina Cambé'],
      ['DA GERENCIA OPERACIONAL REGIONAL DE PARANAVAI - GRPV, CONFORME', 'Região de Paranavaí'],
      ['da Gerência Operacional Regional Apucarana.', 'Região de Apucarana'],
    ];
    for (const [objeto, esperado] of casos) expect(regiaoDoEdital(sanepar(objeto))).toBe(esperado);
  });

  it('só vale para a Sanepar e só sem município', () => {
    expect(regiaoDoEdital({fonte: 'pncp', objeto: 'DA GERENCIA REGIONAL CASCAVEL, COM'})).toBeNull();
    expect(regiaoDoEdital(sanepar('OBRA DE REDE EM CURITIBA'))).toBeNull();
    const base = {municipio: null, uf: 'PR' as const, ...sanepar('GERENCIA REGIONAL DE TOLEDO - GRTO')};
    expect(localidadeDoEdital(base)).toBe('Região de Toledo/PR');
    expect(localidadeDoEdital({...base, municipio: 'Toledo'})).toBe('Toledo/PR');
    const dados = {
      ...base,
      valor_estimado: null,
      orcamento_sigiloso: false,
      valor_do_edital: false,
      municipio_do_edital: false,
    };
    expect(localidadeComOrigem(dados)).toBe('Região de Toledo/PR (vários municípios)');
  });
});

describe('nomeLinha', () => {
  it('dá o nome de tela das linhas de serviço', () => {
    expect(nomeLinha('redes')).toBe('Redes');
    expect(nomeLinha('consultoria')).toBe('Consultoria');
    expect(nomeLinha('outra')).toBe('outra');
  });
});

describe('linhas e UFs vêm do contrato da API (config/filtro.toml)', () => {
  it('LINHAS tem exatamente as linhas do api.d.ts e UFS exatamente as UFs', () => {
    // Checagem de tipo (tsc): linha ou UF a mais ou a menos não compila.
    expectTypeOf<keyof typeof LINHAS>().toEqualTypeOf<Linha>();
    expectTypeOf<(typeof UFS)[number]>().toEqualTypeOf<UF>();
    expect(Object.keys(LINHAS)).toEqual(['redes', 'perdas', 'comercial', 'consultoria']);
    expect(UFS).toEqual(['SP', 'PR', 'PE', 'MG', 'DF']);
  });
  it('ehLinha e ehUF só aceitam valores do contrato', () => {
    expect(ehLinha('redes')).toBe(true);
    expect(ehLinha('inexistente')).toBe(false);
    expect(ehLinha('toString')).toBe(false);
    expect(ehUF('SP')).toBe(true);
    expect(ehUF('BA')).toBe(false);
  });
});

describe('diasAteEncerrar', () => {
  it('conta dias de calendário em Brasília', () => {
    expect(diasAteEncerrar('2026-12-16T23:59:00', agora)).toBe(20);
    expect(diasAteEncerrar('2026-12-17T00:00:00', agora)).toBe(21);
  });
});

describe('ehNovo', () => {
  it('vale até 3 dias, inclusive', () => {
    expect(ehNovo('2026-11-23T12:00:00-03:00', agora)).toBe(true);
    expect(ehNovo('2026-11-23T11:59:00-03:00', agora)).toBe(false);
    expect(ehNovo(null, agora)).toBe(false);
  });
});

describe('nomeCampo', () => {
  it('traduz o campo e deixa o desconhecido como veio', () => {
    expect(nomeCampo('atestados')).toBe('Atestado técnico');
    expect(nomeCampo('novo_campo')).toBe('novo_campo');
  });
});

describe('quemTriou', () => {
  it('mostra rótulo, quem e quando', () =>
    expect(
      quemTriou({
        estado: 'participar',
        motivo: null,
        alterado_por: 'ana',
        alterado_em: '2026-11-28T10:15:00-03:00',
      }),
    ).toBe('Vamos participar (ana) · 28/11/2026 10:15'));
  it('sem alterado_por, só o rótulo', () =>
    expect(quemTriou({estado: 'avaliando', motivo: null, alterado_por: '', alterado_em: 'x'})).toBe(
      'Avaliando',
    ));
});

describe('prioridade', () => {
  it('porEmPrimeiro põe o critério na frente e mantém os outros', () =>
    expect(porEmPrimeiro(['prazo', 'aderencia', 'valor', 'local'], 'valor')).toEqual([
      'valor',
      'prazo',
      'aderencia',
      'local',
    ]));
  it('ordemAplicavel tira os indisponíveis e mantém a ordem do usuário', () =>
    expect(
      ordemAplicavel(['local', 'aderencia', 'prazo', 'valor'], ['prazo', 'valor', 'local']),
    ).toEqual(['local', 'prazo', 'valor']));
});

describe('contratos a vencer: dias sem hora', () => {
  it('formata o dia, acha hoje em Brasília e soma meses como o back', () => {
    expect(formatarDia('2027-08-11')).toBe('11/08/2027');
    expect(formatarDia(null)).toBe('—');
    expect(hojeEmBrasilia(new Date('2026-11-27T01:00:00Z'))).toBe('2026-11-26');
    expect(somarMeses('2026-11-29', 24)).toBe('2028-11-29');
    expect(somarMeses('2026-01-31', 1)).toBe('2026-02-28');
    expect(somarMeses('2026-12-15', 1)).toBe('2027-01-15');
    expect(somarMeses('2026-11-26', -12)).toBe('2025-11-26');
    expect(somarMeses('2026-03-31', -1)).toBe('2026-02-28');
    expect(somarDias('2026-11-26', 7)).toBe('2026-12-03');
    expect(somarDias('2026-12-31', 1)).toBe('2027-01-01');
    expect(somarDias('2028-03-01', -1)).toBe('2028-02-29');
  });
});

describe('naturezaDoObjeto', () => {
  it.each([
    // Casos da re-revisão.
    ['Aquisição de tubos e conexões para adutora', [], 'comum'],
    ['Aquisição de tubos de PEAD para obras de ampliação da rede', ['redes'], 'comum'],
    ['Prestação de serviços de limpeza com fornecimento de mão de obra', [], 'indefinida'],
    ['Contratação de mão de obra terceirizada', [], 'indefinida'],
    ['Implantação de sistema de gestão (software)', [], 'indefinida'],
    ['Implantação do Sistema de Registro de Preços', [], 'indefinida'],
    ['Perfuração de poços tubulares com fornecimento de materiais', [], 'engenharia'],
    ['Serviços de manutenção de redes com fornecimento de materiais', [], 'engenharia'],
    ['Instalação de bombas na estação elevatória', [], 'engenharia'],
    ['Fornecimento e instalação de bombas na estação elevatória', [], 'indefinida'],
    // Os de antes.
    ['Execução de obra de rede de esgoto', [], 'engenharia'],
    ['Implantação do sistema de abastecimento de água', [], 'engenharia'],
    ['Pesquisa de vazamentos', ['redes'], 'engenharia'],
    ['Aquisição de hidrômetros', ['perdas'], 'comum'],
    ['Locação de veículos', [], 'comum'],
    ['Pesquisa de vazamentos não visíveis', ['perdas'], 'indefinida'],
  ] as const)('%s → %s', (objeto, linhas, natureza) => {
    expect(naturezaDoObjeto({objeto, linhas: [...linhas]})).toBe(natureza);
  });
});

describe('API antiga sem o campo', () => {
  it('formatarPercentual e formatarReais aceitam undefined', () => {
    expect(formatarPercentual(undefined)).toBe('—');
    expect(formatarReais(undefined)).toBe('—');
  });
});

describe('corteProvavel', () => {
  const regua = (parcial: {linha?: string | null; mediana?: string | null; poucos_casos?: boolean}) => ({
    linha: 'redes',
    mediana: '0.11',
    poucos_casos: false,
    ...parcial,
  });

  it('valor estimado menos o desconto mediano da régua da linha', () => {
    expect(corteProvavel('1000000', ['redes'], [regua({})])).toBe(890000);
    // A primeira régua que serve é a que vale: a de outra linha fica de fora.
    expect(
      corteProvavel('1000000', ['perdas', 'redes'], [regua({linha: 'esgoto', mediana: '0.50'}), regua({})]),
    ).toBe(890000);
  });

  it('sem valor estimado não há corte', () => {
    expect(corteProvavel(null, ['redes'], [regua({})])).toBeNull();
    expect(corteProvavel(' ', ['redes'], [regua({})])).toBeNull();
    expect(corteProvavel('sigiloso', ['redes'], [regua({})])).toBeNull();
  });

  it('sem régua da linha do edital não há corte', () => {
    expect(corteProvavel('1000000', ['redes'], [])).toBeNull();
    expect(corteProvavel('1000000', ['redes'], [regua({linha: 'perdas'})])).toBeNull();
    expect(corteProvavel('1000000', ['redes'], [regua({linha: null})])).toBeNull();
    expect(corteProvavel('1000000', [], [regua({})])).toBeNull();
  });

  it('régua com poucos casos ou sem mediana não dá corte', () => {
    expect(corteProvavel('1000000', ['redes'], [regua({poucos_casos: true})])).toBeNull();
    expect(corteProvavel('1000000', ['redes'], [regua({mediana: null})])).toBeNull();
    expect(corteProvavel('1000000', ['redes'], [regua({mediana: 'x'})])).toBeNull();
  });
});
