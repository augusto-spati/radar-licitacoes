import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {
  DOCUMENTOS,
  QUALIFICACOES,
  SECOES,
  dadosDoRascunho,
  decimalDaTela,
  decimalParaTela,
  erroDoPerfil,
  preenchimento,
  rascunhoDe,
  secaoDaPendencia,
} from './perfil';
import type {DadosPerfil} from './tipos';

/** Perfil FICTÍCIO com tudo preenchido, inclusive o que a tela não edita. */
const completo = (): DadosPerfil => ({
  porte: 'demais',
  uf_sede: 'SC',
  capital_social: '123456789012345.67',
  patrimonio_liquido: '-2500.5',
  garantia_maxima_percentual: '5',
  faz_visita_tecnica: true,
  depende_de_consorcio: false,
  subcontratacao_percentual: '12.50',
  valor_maximo_obra: '1E+7',
  documentos: ['certidao_fgts', 'documento_do_futuro', 'certidao_federal'],
  qualificacoes: ['registro_crea'],
  indices_contabeis: {lg: '1.80', lc: '2.1', sg: null, eg: '0.42'},
  atestados: [
    {
      descricao: 'Rede de água (exemplo)',
      termos: ['rede de agua', 'rede de distribuicao'],
      quantidade: '30000.250',
      unidade: 'm',
    },
  ],
  aderencia: {
    pesos: {geografia: 15, valor: 7.5},
    linhas: {redes: 0.6},
    ajustes: {geografia: {longe_grande: 0.5, lista: [1, 2]}},
    bases: [
      {nome: 'Sede (exemplo)', municipio: 'Campinas', uf: 'SP', raio_km: 250.5},
      {nome: 'Ponto (exemplo)', lat: -25.43, lon: -49.27, raio_km: null},
    ],
    raio_km: 300,
    valor_min: '200000',
    valor_max: '2000000.00',
    valor_consorcio_max: '50000000',
    tipos_cliente: ['autarquia_saneamento', 'prefeitura'],
  },
});

const gravar = (dados: DadosPerfil | null, mudar: Partial<ReturnType<typeof rascunhoDe>> = {}) =>
  dadosDoRascunho({...rascunhoDe(dados), ...mudar}, dados);

describe('decimais na tela', () => {
  it.each([
    ['1234.56', '1.234,56'],
    ['1000000', '1.000.000'],
    ['123456789012345.67', '123.456.789.012.345,67'],
    ['0.42', '0,42'],
    ['-2500.5', '-2.500,5'],
    ['1.80', '1,80'],
    ['5', '5'],
  ])('%s aparece como %s', (api, tela) => {
    expect(decimalParaTela(api)).toBe(tela);
  });

  it('vazio e nulo aparecem em branco; o que não é número simples aparece como veio', () => {
    expect(decimalParaTela(null)).toBe('');
    expect(decimalParaTela(undefined)).toBe('');
    expect(decimalParaTela('1E+7')).toBe('1E+7');
  });

  it.each([
    ['1.234,56', '1234.56'],
    ['1234,56', '1234.56'],
    ['123.456.789.012.345,67', '123456789012345.67'],
    ['99999999999999999999,01', '99999999999999999999.01'],
    ['1.000.000', '1000000'],
    ['  2,10 ', '2.10'],
    ['-2.500,5', '-2500.5'],
    ['0,1', '0.1'],
    ['R$ 1.500,00', '1500.00'],
    ['12', '12'],
  ])('%s vai para a API como %s, sem arredondar', (tela, api) => {
    expect(decimalDaTela(tela)).toEqual({valor: api});
  });

  it('campo vazio é nulo', () => {
    expect(decimalDaTela('')).toEqual({valor: null});
    expect(decimalDaTela('   ')).toEqual({valor: null});
  });

  it.each(['abc', '1,2,3', '1.5', '1234.56', '1.23.456', '--1', '1,', ',5', '1 000'])(
    '%s é recusado com a frase que ensina a vírgula',
    texto => {
      expect(decimalDaTela(texto)).toEqual({erro: expect.stringContaining('vírgula')});
    },
  );
});

describe('ida e volta do perfil', () => {
  it('sem mexer em nada, o que vai para a API é idêntico ao que veio', () => {
    const dados = completo();
    expect(gravar(dados)).toEqual({dados});
  });

  it('os blocos de aderência que a tela não edita saem exatamente como vieram', () => {
    const dados = completo();
    const resultado = gravar(dados, {capital_social: '2.000.000,10', porte: 'epp'});
    if (!('dados' in resultado)) throw new Error('esperava dados');
    const {aderencia} = resultado.dados;
    const original = completo().aderencia;
    expect(aderencia?.pesos).toEqual(original?.pesos);
    expect(aderencia?.linhas).toEqual(original?.linhas);
    expect(aderencia?.ajustes).toEqual(original?.ajustes);
    expect(aderencia?.tipos_cliente).toEqual(original?.tipos_cliente);
    expect(aderencia?.raio_km).toBe(300);
    expect(aderencia?.valor_min).toBe('200000');
    expect(aderencia?.valor_max).toBe('2000000.00');
    expect(aderencia?.valor_consorcio_max).toBe('50000000');
    // A base por coordenadas guarda lat e lon, que a tela não mostra.
    expect(aderencia?.bases).toEqual(original?.bases);
    expect(resultado.dados.capital_social).toBe('2000000.10');
    expect(resultado.dados.porte).toBe('epp');
    // O que não foi tocado continua com o texto original, até o que a tela não sabe formatar.
    expect(resultado.dados.valor_maximo_obra).toBe('1E+7');
    expect(resultado.dados.documentos).toEqual(dados.documentos);
  });

  it('editar uma base mantém as coordenadas dela e as outras bases', () => {
    const dados = completo();
    const rascunho = rascunhoDe(dados);
    const bases = rascunho.bases.map((b, i) => (i === 1 ? {...b, raio_km: '120,5'} : b));
    const resultado = dadosDoRascunho({...rascunho, bases}, dados);
    if (!('dados' in resultado)) throw new Error('esperava dados');
    expect(resultado.dados.aderencia?.bases).toEqual([
      {nome: 'Sede (exemplo)', municipio: 'Campinas', uf: 'SP', raio_km: 250.5},
      {nome: 'Ponto (exemplo)', lat: -25.43, lon: -49.27, raio_km: 120.5},
    ]);
  });

  it('perfil sem bloco de aderência continua sem ele; a primeira base cria o bloco', () => {
    const dados = {...completo(), aderencia: null};
    expect(gravar(dados)).toEqual({dados});
    const rascunho = rascunhoDe(dados);
    const nova = {id: 'n1', nome: 'Filial (exemplo)', municipio: 'Recife', uf: 'PE', raio_km: ''};
    const resultado = dadosDoRascunho({...rascunho, bases: [nova]}, dados);
    if (!('dados' in resultado)) throw new Error('esperava dados');
    expect(resultado.dados.aderencia).toEqual({
      pesos: {},
      linhas: {},
      ajustes: {},
      tipos_cliente: [],
      bases: [{nome: 'Filial (exemplo)', municipio: 'Recife', uf: 'PE', raio_km: null}],
    });
  });

  it('atestado novo e atestado editado: termos por vírgula e quantidade em texto', () => {
    const dados = completo();
    const rascunho = rascunhoDe(dados);
    const atestados = [
      {...rascunho.atestados[0], termos: 'rede de agua, adutora ,, '},
      {id: 'n1', descricao: ' Leitura (exemplo) ', termos: 'leitura', quantidade: '500.000', unidade: 'un'},
    ];
    const resultado = dadosDoRascunho({...rascunho, atestados}, dados);
    if (!('dados' in resultado)) throw new Error('esperava dados');
    expect(resultado.dados.atestados).toEqual([
      {
        descricao: 'Rede de água (exemplo)',
        termos: ['rede de agua', 'adutora'],
        quantidade: '30000.250',
        unidade: 'm',
      },
      {descricao: 'Leitura (exemplo)', termos: ['leitura'], quantidade: '500000', unidade: 'un'},
    ]);
  });

  it('qualificações nulas continuam nulas enquanto nada é marcado', () => {
    const dados = {...completo(), qualificacoes: null};
    const semMarcar = gravar(dados);
    expect('dados' in semMarcar && semMarcar.dados.qualificacoes).toBeNull();
    const marcada = gravar(dados, {qualificacoes: ['registro_cau']});
    expect('dados' in marcada && marcada.dados.qualificacoes).toEqual(['registro_cau']);
  });

  it('campo apagado vira nulo', () => {
    const resultado = gravar(completo(), {
      capital_social: '',
      uf_sede: '',
      indices: {lg: ' ', lc: '2,1', sg: '', eg: '0,42'},
    });
    if (!('dados' in resultado)) throw new Error('esperava dados');
    expect(resultado.dados.capital_social).toBeNull();
    expect(resultado.dados.uf_sede).toBeNull();
    expect(resultado.dados.indices_contabeis).toEqual({lg: null, lc: '2.1', sg: null, eg: '0.42'});
  });
});

describe('perfil vazio e validação antes de enviar', () => {
  it('o rascunho de um perfil que não existe vem em branco', () => {
    const rascunho = rascunhoDe(null);
    expect(rascunho.porte).toBe('');
    expect(rascunho.capital_social).toBe('');
    expect(rascunho.faz_visita_tecnica).toBe('');
    expect(rascunho.documentos).toEqual([]);
    expect(rascunho.atestados).toEqual([]);
    expect(rascunho.bases).toEqual([]);
  });

  it('os obrigatórios em branco voltam como erro, cada um no seu campo', () => {
    expect(gravar(null)).toEqual({
      erros: {
        porte: expect.any(String),
        garantia_maxima_percentual: expect.any(String),
        faz_visita_tecnica: expect.any(String),
        depende_de_consorcio: expect.any(String),
      },
    });
  });

  it('com os obrigatórios preenchidos, o resto vai nulo ou vazio', () => {
    const resultado = gravar(null, {
      porte: 'me',
      garantia_maxima_percentual: '5',
      faz_visita_tecnica: 'sim',
      depende_de_consorcio: 'nao',
    });
    expect(resultado).toEqual({
      dados: {
        porte: 'me',
        uf_sede: null,
        capital_social: null,
        patrimonio_liquido: null,
        garantia_maxima_percentual: '5',
        faz_visita_tecnica: true,
        depende_de_consorcio: false,
        subcontratacao_percentual: null,
        valor_maximo_obra: null,
        documentos: [],
        qualificacoes: null,
        indices_contabeis: {lg: null, lc: null, sg: null, eg: null},
        atestados: [],
        aderencia: null,
      },
    });
  });

  it('número mal escrito aponta o campo, inclusive dentro de atestado e de base', () => {
    const rascunho = rascunhoDe(completo());
    const resultado = dadosDoRascunho(
      {
        ...rascunho,
        capital_social: '1.5',
        indices: {...rascunho.indices, eg: 'x'},
        atestados: [{...rascunho.atestados[0], quantidade: ''}],
        bases: [{...rascunho.bases[0], raio_km: 'longe'}, rascunho.bases[1]],
      },
      completo(),
    );
    expect(resultado).toEqual({
      erros: {
        capital_social: expect.any(String),
        'indices_contabeis.eg': expect.any(String),
        'atestados.0.quantidade': expect.any(String),
        'aderencia.bases.0.raio_km': expect.any(String),
      },
    });
  });
});

describe('recusa da API (422)', () => {
  it.each([
    ['capital_social: tem de ser maior ou igual a 0', 'capital_social', 'Tem de ser maior ou igual a 0.'],
    ['atestados.0.descricao: diga qual é o serviço do atestado', 'atestados.0.descricao', 'Diga qual é o serviço do atestado.'],
    ['atestados.2.quantidade: número inválido', 'atestados.2.quantidade', 'Número inválido.'],
    ['indices_contabeis.lg: número inválido', 'indices_contabeis.lg', 'Número inválido.'],
    ['documentos: documentos desconhecidos no perfil: x', 'documentos', 'Documentos desconhecidos no perfil: x.'],
    ['documentos.3: texto inválido', 'documentos', 'Texto inválido.'],
    ['qualificacoes.0: texto inválido', 'qualificacoes', 'Texto inválido.'],
    ['aderencia.bases.1: base Filial: informe municipio e uf, ou lat e lon', 'aderencia.bases.1', 'Base Filial: informe municipio e uf, ou lat e lon.'],
    ['aderencia.bases.0.uf: formato inválido', 'aderencia.bases.0.uf', 'Formato inválido.'],
    ['porte: valor fora da lista (me, epp, demais)', 'porte', 'Valor fora da lista (me, epp, demais).'],
    // Os limites de tamanho do back (texto, lista e número).
    ['atestados.0.descricao: no máximo 300 caracteres', 'atestados.0.descricao', 'No máximo 300 caracteres.'],
    ['atestados.1.termos.4: no máximo 60 caracteres', 'atestados.1.termos', 'No máximo 60 caracteres.'],
    ['atestados.0.termos: no máximo 30 itens', 'atestados.0.termos', 'No máximo 30 itens.'],
    ['atestados: no máximo 100 itens', 'atestados', 'No máximo 100 itens.'],
    ['aderencia.bases: no máximo 20 itens', 'aderencia.bases', 'No máximo 20 itens.'],
    ['aderencia.bases.2.nome: no máximo 60 caracteres', 'aderencia.bases.2.nome', 'No máximo 60 caracteres.'],
    ['documentos: no máximo 50 itens', 'documentos', 'No máximo 50 itens.'],
    ['subcontratacao_percentual: tem de ser menor ou igual a 100', 'subcontratacao_percentual', 'Tem de ser menor ou igual a 100.'],
  ])('%s cai no campo %s', (detalhe, campo, motivo) => {
    expect(erroDoPerfil(detalhe)).toEqual({campo, motivo});
  });

  it.each([
    ['aderencia.pesos: peso de critério desconhecido: x', 'Aderencia.pesos: peso de critério desconhecido: x.'],
    ['aderencia.bases.0.lat: tem de ser maior ou igual a -90', 'Aderencia.bases.0.lat: tem de ser maior ou igual a -90.'],
    ['dados: formato inválido', 'Dados: formato inválido.'],
    ['o corpo não é um JSON válido', 'O corpo não é um JSON válido.'],
  ])('%s não tem campo na tela: fica a frase inteira', (detalhe, frase) => {
    expect(erroDoPerfil(detalhe)).toEqual({campo: null, motivo: frase});
  });

  it('sem detalhe, a frase genérica', () => {
    expect(erroDoPerfil(undefined)).toEqual({campo: null, motivo: expect.stringContaining('Não foi possível')});
  });
});

describe('seções e pendências', () => {
  it('as seções vêm na ordem da tela', () => {
    expect(SECOES.map(s => s.titulo)).toEqual([
      'Dados gerais',
      'Índices contábeis',
      'Atestados técnicos',
      'Qualificações e documentos',
      'Garantia, visita técnica, consórcio e subcontratação',
      'Encaixe',
    ]);
  });

  it.each([
    ['capital_social_minimo', 'gerais'],
    ['patrimonio_liquido_minimo', 'gerais'],
    ['me_epp', 'gerais'],
    ['indice_lg', 'indices'],
    ['indice_xy', 'indices'],
    ['atestados', 'atestados'],
    ['documentos', 'qualificacoes'],
    ['qualificacao_pessoal', 'qualificacoes'],
    ['garantia_proposta_percentual', 'condicoes'],
    ['garantia_contratual_percentual', 'condicoes'],
    ['visita_tecnica', 'condicoes'],
    ['consorcio', 'condicoes'],
    ['subcontratacao', 'condicoes'],
  ])('a pendência %s leva à seção %s', (campo, secao) => {
    expect(secaoDaPendencia(campo)).toBe(secao);
  });

  it('campo que a tela não preenche não tem atalho', () => {
    expect(secaoDaPendencia('prazo_execucao_dias')).toBeNull();
    expect(secaoDaPendencia('campo_novo')).toBeNull();
  });

  it('o preenchimento conta os dados que a comparação usa', () => {
    expect(preenchimento(rascunhoDe(null))).toEqual({feitos: 0, total: 15});
    const cheio = preenchimento(rascunhoDe(completo()));
    // Só a solvência geral (SG) está em branco no perfil completo.
    expect(cheio).toEqual({feitos: 14, total: 15});
  });
});

// As listas fechadas não saem como enum no OpenAPI (`documentos: string[]`): este teste é o
// que acusa quando o back muda a lista e o front não acompanha.
describe('listas fechadas iguais às do back', () => {
  const exigencias = readFileSync(
    path.join(
      path.dirname(fileURLToPath(import.meta.url)),
      '../../../src/radar/analise/exigencias.py',
    ),
    'utf8',
  );
  const tupla = (nome: string): string[] => {
    // Até o parêntese que fecha no começo da linha: os comentários da tupla também têm parênteses.
    const corpo = new RegExp(`^${nome}: tuple\\[str, \\.\\.\\.\\] = \\(([\\s\\S]*?)^\\)`, 'm').exec(
      exigencias,
    );
    if (corpo === null) throw new Error(`não achei ${nome} em exigencias.py`);
    return [...corpo[1].matchAll(/^\s*"([a-z_]+)",/gm)].map(m => m[1]);
  };

  it('qualificações', () => {
    expect(Object.keys(QUALIFICACOES)).toEqual(tupla('QUALIFICACOES'));
  });

  it('documentos (menos o piso de faturamento, que não é documento que a empresa tem)', () => {
    expect(Object.keys(DOCUMENTOS)).toEqual(
      tupla('DOCUMENTOS').filter(d => d !== 'faturamento_ou_rentabilidade'),
    );
  });
});
