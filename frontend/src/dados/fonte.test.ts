// @vitest-environment jsdom
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {ErroFonte, PRAZO_PRIORIDADE_MS, fonteApi, mensagemDoErro, statusDoErro} from './fonteApi';
import casosPrioridade from './casos-prioridade.json';
import {LIMITE_DA_LISTA} from './fonte';
import {
  PERFIL_EXEMPLO,
  criarFonteExemplo,
  disponiveisDe,
  ordenarPorPrioridade,
  resolverOrdem,
} from './fonteExemplo';
import {edital, respostaJson, simularFetch} from '../testes/apoio';
import type {Criterio, EditalDetalhe, Linha} from './tipos';

// Sem sessão por padrão; os testes da escrita põem um token.
const sessao = vi.hoisted(() => ({token: null as string | null, sair: vi.fn()}));
vi.mock('./sessao', () => ({obterToken: async () => sessao.token, sair: sessao.sair}));

const agora = new Date('2026-11-26T12:00:00-03:00');
// Sem análise, UF de sede nem teto: valem Prazo e Valor (sem teto, do maior valor para o menor).
const SO_PRAZO = {considerarVeredito: false, ufSede: null, valorMaximoObra: null};
const fonteExemplo = criarFonteExemplo(() => agora, undefined, SO_PRAZO);

describe('fonteExemplo', () => {
  it('filtra por UF', async () => {
    const {editais} = await fonteExemplo.listar({ufs: ['SP']});
    expect(editais.length).toBeGreaterThan(0);
    expect(editais.every(e => e.uf === 'SP')).toBe(true);
  });
  it('várias UFs fazem interseção por pertencimento', async () => {
    const {editais} = await fonteExemplo.listar({ufs: ['SP', 'PR']});
    expect(new Set(editais.map(e => e.uf))).toEqual(new Set(['SP', 'PR']));
  });
  it('filtra pela linha de serviço', async () => {
    const {editais} = await fonteExemplo.listar({linha: 'redes'});
    expect(editais.length).toBeGreaterThan(0);
    expect(editais.every(e => e.linhas.includes('redes'))).toBe(true);
    expect((await fonteExemplo.listar({linha: 'inexistente' as Linha})).editais).toEqual([]);
  });
  it('sem "todos" só traz encerramento no futuro', async () => {
    const {editais} = await fonteExemplo.listar({});
    const datas = editais.map(e => e.data_encerramento_proposta);
    expect(datas.every(d => d !== null && new Date(`${d}-03:00`) > agora)).toBe(true);
  });
  it('com "todos" traz também os encerrados', async () => {
    const depois = criarFonteExemplo(
      () => new Date('2026-12-05T12:00:00-03:00'),
      undefined,
      SO_PRAZO,
    );
    const abertos = await depois.listar({});
    const todos = await depois.listar({todos: true});
    expect(todos.editais.length).toBeGreaterThan(abertos.editais.length);
  });
  it('devolve a data da última atualização do arquivo', async () => {
    const lista = await fonteExemplo.listar({});
    expect(lista.atualizado_em).toBe((await fonteExemplo.status()).atualizado_em);
  });
  it('obter acha pelo id público (com barra) e devolve null se não existe', async () => {
    const {editais} = await fonteExemplo.listar({});
    const id = editais[0].id_publico;
    expect((await fonteExemplo.obter(id))?.id_publico).toBe(id);
    expect(await fonteExemplo.obter('pncp~0-0-0/0000')).toBeNull();
  });
});

describe('fonteExemplo: recorte e painel', () => {
  const pronto = (id: string, parcial: Partial<EditalDetalhe> = {}) =>
    edital({
      id_publico: `pncp~${id}`,
      data_encerramento_proposta: '2026-12-10T08:00:00',
      ...parcial,
    });
  const dados = {
    atualizado_em: null,
    editais: [
      pronto('perto', {veredito: 'apto', primeiro_visto_em: '2026-11-25T10:00:00-03:00'}),
      pronto('limite', {data_encerramento_proposta: '2026-12-16T23:59:00', veredito: 'inapto'}),
      pronto('longe', {data_encerramento_proposta: '2026-12-17T00:00:00', veredito: 'verificar'}),
    ],
  };
  const fonte = criarFonteExemplo(() => agora, dados);
  const ids = (l: {editais: {id_publico: string}[]}) => l.editais.map(e => e.id_publico);

  it('recorta por encerraEmDias, novos e vereditos (sem_analise casa veredito nulo)', async () => {
    expect(ids(await fonte.listar({encerraEmDias: 20}))).toEqual(['pncp~perto', 'pncp~limite']);
    expect(ids(await fonte.listar({novos: true}))).toEqual(['pncp~perto']);
    expect(ids(await fonte.listar({vereditos: ['inapto', 'verificar']}))).toEqual([
      'pncp~limite',
      'pncp~longe',
    ]);
    expect((await fonte.listar({vereditos: ['sem_analise']})).editais).toEqual([]);
    const sem = criarFonteExemplo(() => agora, {atualizado_em: null, editais: [pronto('x')]});
    expect(ids(await sem.listar({vereditos: ['sem_analise']}))).toEqual(['pncp~x']);
  });
  it('painel separa Decidir e Mais adiante, um edital numa seção só e contadores da base', async () => {
    const painel = await fonte.painel();
    const [reta, decidir, acompanhando, adiante, naoVamos] = painel.secoes;
    expect(painel.secoes.map(x => x.chave)).toEqual([
      'reta_final',
      'decidir',
      'acompanhando',
      'mais_adiante',
      'nao_vamos',
    ]);
    expect([ids(reta), ids(acompanhando), ids(naoVamos)]).toEqual([[], [], []]);
    expect([decidir.chave, ids(decidir)]).toEqual(['decidir', ['pncp~perto', 'pncp~limite']]);
    expect([adiante.chave, ids(adiante)]).toEqual(['mais_adiante', ['pncp~longe']]);
    expect(painel.contadores).toEqual({abertos: 3, decidir: 2, novos: 1, reta_final: 0});
    expect(painel.contadores.abertos).toBe((await fonte.listar({})).editais.length);
    expect(painel.perfil_exemplo).toBe(true);
    expect(painel.coleta).toEqual([]);
  });
  it('triar guarda em memória e a lista esconde o Não vamos', async () => {
    const f = criarFonteExemplo(() => agora, dados);
    const gravada = await f.triar('pncp~longe', 'nao_vamos', 'fora do perfil');
    expect(gravada).toMatchObject({
      estado: 'nao_vamos',
      motivo: 'fora do perfil',
      alterado_por: 'local',
    });
    expect(ids(await f.listar({}))).toEqual(['pncp~perto', 'pncp~limite']);
    expect(ids(await f.listar({naoVamos: true}))).toContain('pncp~longe');
    expect(ids(await f.listar({triagens: ['nao_vamos']}))).toEqual(['pncp~longe']);
    expect((await f.obter('pncp~longe'))?.triagem).toEqual(gravada);
    await f.limparTriagem('pncp~longe');
    expect(ids(await f.listar({}))).toContain('pncp~longe');
    expect(ids(await f.listar({triagens: ['sem']}))).toHaveLength(3);
  });
  it('triar segue a regra do motivo do back: aparado, vazio vira nulo, só Não vamos, até 200', async () => {
    const f = criarFonteExemplo(() => agora, dados);
    expect((await f.triar('pncp~perto', 'nao_vamos', '  fora do perfil ')).motivo).toBe(
      'fora do perfil',
    );
    expect((await f.triar('pncp~perto', 'nao_vamos', '   ')).motivo).toBeNull();
    expect((await f.triar('pncp~perto', 'avaliando', '  ')).motivo).toBeNull();
    expect((await f.triar('pncp~perto', 'nao_vamos', 'x'.repeat(200))).motivo).toHaveLength(200);
    await expect(f.triar('pncp~perto', 'nao_vamos', 'x'.repeat(201))).rejects.toMatchObject({
      status: 422,
    });
    await expect(f.triar('pncp~perto', 'participar', 'porque sim')).rejects.toMatchObject({
      status: 422,
    });
    expect((await f.obter('pncp~perto'))?.triagem?.motivo).toHaveLength(200);
  });
  it('triar e limparTriagem de id inexistente rejeitam com 404', async () => {
    const f = criarFonteExemplo(() => agora, dados);
    await expect(f.triar('pncp~nada', 'avaliando')).rejects.toMatchObject({status: 404});
    await expect(f.limparTriagem('pncp~nada')).rejects.toMatchObject({status: 404});
  });
  it('painel põe o triado na Reta final e o Não vamos nos recentes', async () => {
    const f = criarFonteExemplo(() => agora, {
      ...dados,
      editais: [
        pronto('perto', {data_encerramento_proposta: '2026-12-03T08:00:00'}),
        ...dados.editais.slice(1),
      ],
    });
    await f.triar('pncp~perto', 'participar');
    await f.triar('pncp~longe', 'avaliando');
    await f.triar('pncp~limite', 'nao_vamos');
    const painel = await f.painel();
    const [reta, decidir, acompanhando, adiante, naoVamos] = painel.secoes;
    expect([ids(reta), ids(decidir), ids(acompanhando), ids(adiante)]).toEqual([
      ['pncp~perto'],
      [],
      ['pncp~longe'],
      [],
    ]);
    expect([naoVamos.total, ids(naoVamos)]).toEqual([1, ['pncp~limite']]);
    expect(painel.contadores).toEqual({abertos: 2, decidir: 0, novos: 0, reta_final: 1});
  });
  it('o exemplo.json ganha veredito nulo e primeiro_visto_em = data_publicacao', async () => {
    const {editais} = await fonteExemplo.listar({todos: true});
    expect(
      editais.every(e => e.veredito === null && e.motivo_verificar === null && e.triagem === null),
    ).toBe(true);
    const detalhes = await Promise.all(editais.map(e => fonteExemplo.obter(e.id_publico)));
    expect(detalhes.every(e => e !== null && e.primeiro_visto_em === e.data_publicacao)).toBe(true);
  });
});

describe('fonteExemplo com as três fontes', () => {
  const pronto = (
    fonte: EditalDetalhe['fonte'],
    id: string,
    parcial: Partial<EditalDetalhe> = {},
  ) =>
    edital({
      fonte,
      id_publico: `${fonte}~${id}`,
      data_encerramento_proposta: '2026-12-10T08:00:00',
      ...parcial,
    });
  const dados = {
    atualizado_em: null,
    editais: [
      pronto('pncp', '1-1-1/2026'),
      pronto('sanepar', 'OE-345/26'),
      pronto('compesa', '2026LC213CEL-1'),
      pronto('sanepar', 'OE-1/26', {situacao_normalizada: 'encerrada'}),
      pronto('compesa', 'JULG-1', {situacao_normalizada: 'em_julgamento'}),
      pronto('sanepar', 'OE-2/26', {data_encerramento_proposta: '2026-11-01T08:00:00'}),
      pronto('compesa', 'SEM-PRAZO', {data_encerramento_proposta: null}),
      pronto('dae_jundiai', 'MDF-2026/00017', {
        data_encerramento_proposta: null,
        prazo_a_confirmar: true,
      }),
      pronto('dae_jundiai', 'MDF-2026/00018', {
        data_encerramento_proposta: null,
        prazo_a_confirmar: true,
        situacao_normalizada: 'encerrada',
      }),
    ],
  };
  const fonte = criarFonteExemplo(() => agora, dados);

  it('aberto = situação aberta e prazo futuro, nas três fontes, mais o "data a confirmar"', async () => {
    const {editais} = await fonte.listar({});
    expect(editais.map(e => e.id_publico)).toEqual([
      // Mesmo prazo nos três: o desempate é pela fonte.
      'compesa~2026LC213CEL-1',
      'pncp~1-1-1/2026',
      'sanepar~OE-345/26',
      'dae_jundiai~MDF-2026/00017', // sem prazo: por último
    ]);
  });
  it('o "data a confirmar" vai para Mais adiante e conta nos abertos como na Lista', async () => {
    const painel = await fonte.painel();
    const adiante = painel.secoes.find(s => s.chave === 'mais_adiante');
    expect(adiante?.editais.map(e => e.id_publico)).toContain('dae_jundiai~MDF-2026/00017');
    const naoAdiante = painel.secoes.filter(s => s.chave !== 'mais_adiante');
    expect(naoAdiante.flatMap(s => s.editais.map(e => e.id_publico))).not.toContain(
      'dae_jundiai~MDF-2026/00017',
    );
    expect(painel.contadores.abertos).toBe((await fonte.listar({})).editais.length);
  });
  it('com "todos" traz também os que não estão abertos', async () => {
    expect((await fonte.listar({todos: true})).editais).toHaveLength(9);
  });
  it('obter acha o edital da Sanepar pelo id público', async () => {
    expect((await fonte.obter('sanepar~OE-345/26'))?.fonte).toBe('sanepar');
    expect(await fonte.obter('OE-345/26')).toBeNull();
  });
});

describe('fonteApi', () => {
  const resposta = (corpo: unknown, status = 200) =>
    new Response(JSON.stringify(corpo), {status, headers: {'Content-Type': 'application/json'}});
  const simular = (r: Response) => {
    const mock = vi.fn().mockResolvedValue(r);
    vi.stubGlobal('fetch', mock);
    return mock;
  };
  afterEach(() => vi.unstubAllGlobals());

  it('obter com 404 devolve null', async () => {
    simular(resposta({detail: 'edital não encontrado'}, 404));
    expect(await fonteApi.obter('pncp~1-1-1/2025')).toBeNull();
  });
  it('obter mantém a barra do id como separador de caminho', async () => {
    const mock = simular(resposta(edital()));
    await fonteApi.obter('pncp~13127340000120-1-000036/2025');
    expect(mock).toHaveBeenCalledWith('/api/editais/pncp~13127340000120-1-000036/2025');
  });
  it('obter da Sanepar monta fonte~id com a barra preservada', async () => {
    const mock = simular(resposta(edital()));
    await fonteApi.obter('sanepar~OE-345/26');
    expect(mock).toHaveBeenCalledWith('/api/editais/sanepar~OE-345/26');
  });
  it('obter codifica caracteres especiais dentro de cada trecho', async () => {
    const mock = simular(resposta({}));
    await fonteApi.obter('a b/c?d');
    expect(mock).toHaveBeenCalledWith('/api/editais/a%20b/c%3Fd');
  });
  it('outros status viram ErroFonte com o status', async () => {
    simular(resposta({detail: 'x'}, 500));
    const erro = await fonteApi.obter('pncp~1-1-1/2025').catch((e: unknown) => e);
    expect(erro).toBeInstanceOf(ErroFonte);
    expect((erro as ErroFonte).status).toBe(500);
  });
  it('analise lê /api/analises com a barra do id preservada', async () => {
    const mock = simular(resposta({veredito: 'apto'}));
    expect(await fonteApi.analise('pncp~13127340000120-1-000036/2025')).toEqual({
      veredito: 'apto',
    });
    expect(mock).toHaveBeenCalledWith('/api/analises/pncp~13127340000120-1-000036/2025');
  });
  it.each([404, 503])('analise com %i (sem análise ou IA desligada) devolve null', async st => {
    simular(resposta({detail: 'x'}, st));
    expect(await fonteApi.analise('pncp~1-1-1/2025')).toBeNull();
  });
  it('analise com 500 vira ErroFonte', async () => {
    simular(resposta({detail: 'x'}, 500));
    const erro = await fonteApi.analise('pncp~1-1-1/2025').catch((e: unknown) => e);
    expect((erro as ErroFonte).status).toBe(500);
  });
  it('historico lê /api/historicos com a barra do id preservada', async () => {
    const mock = simular(resposta({total: 0}));
    expect(await fonteApi.historico('pncp~13127340000120-1-000036/2025')).toEqual({total: 0});
    expect(mock).toHaveBeenCalledWith('/api/historicos/pncp~13127340000120-1-000036/2025');
  });
  it('historico com 404 (edital não encontrado) devolve null', async () => {
    simular(resposta({detail: 'edital não encontrado'}, 404));
    expect(await fonteApi.historico('pncp~1-1-1/2025')).toBeNull();
  });
  it('historico com 500 vira ErroFonte', async () => {
    simular(resposta({detail: 'x'}, 500));
    const erro = await fonteApi.historico('pncp~1-1-1/2025').catch((e: unknown) => e);
    expect((erro as ErroFonte).status).toBe(500);
  });
  it('precos lê /api/precos com a barra do id preservada', async () => {
    const mock = simular(resposta({uf: 'PE', referencias: []}));
    expect(await fonteApi.precos('pncp~13127340000120-1-000036/2025')).toEqual({
      uf: 'PE',
      referencias: [],
    });
    expect(mock).toHaveBeenCalledWith('/api/precos/pncp~13127340000120-1-000036/2025');
  });
  it('precos com 404 (edital não encontrado) devolve null', async () => {
    simular(resposta({detail: 'edital não encontrado'}, 404));
    expect(await fonteApi.precos('pncp~1-1-1/2025')).toBeNull();
  });
  it('precos com 500 vira ErroFonte', async () => {
    simular(resposta({detail: 'x'}, 500));
    const erro = await fonteApi.precos('pncp~1-1-1/2025').catch((e: unknown) => e);
    expect((erro as ErroFonte).status).toBe(500);
  });
  it('fonteExemplo não traz preços', async () => {
    expect(await fonteExemplo.precos('pncp~1-1-1/2025')).toBeNull();
  });
  it('fonteExemplo não traz histórico', async () => {
    expect(await fonteExemplo.historico('pncp~1-1-1/2025')).toBeNull();
  });
  it('fonteExemplo não traz análise', async () => {
    expect(await fonteExemplo.analise('pncp~1-1-1/2025')).toBeNull();
  });
  it('listar monta a consulta com uf repetido, linha e todos', async () => {
    const mock = simular(resposta({atualizado_em: null, editais: []}));
    await fonteApi.listar({linha: 'redes', ufs: ['SP', 'MG'], todos: true});
    expect(mock).toHaveBeenCalledWith('/api/editais?linha=redes&uf=SP&uf=MG&todos=true');
  });
  it('listar sem filtros não leva consulta', async () => {
    const mock = simular(resposta({atualizado_em: null, editais: []}));
    await fonteApi.listar({});
    expect(mock).toHaveBeenCalledWith('/api/editais');
  });
  it('listar manda encerra_em_dias, novos e veredito repetido', async () => {
    const mock = simular(resposta({atualizado_em: null, editais: [], perfil_exemplo: false}));
    await fonteApi.listar({encerraEmDias: 20, novos: true, vereditos: ['apto', 'sem_analise']});
    expect(mock).toHaveBeenCalledWith(
      '/api/editais?encerra_em_dias=20&novos=true&veredito=apto&veredito=sem_analise',
    );
  });
  it('listar não manda novos=false', async () => {
    const mock = simular(resposta({atualizado_em: null, editais: [], perfil_exemplo: false}));
    await fonteApi.listar({novos: false});
    expect(mock).toHaveBeenCalledWith('/api/editais');
  });
  it('painel lê /api/painel', async () => {
    const mock = simular(resposta({secoes: []}));
    expect(await fonteApi.painel()).toEqual({secoes: []});
    expect(mock).toHaveBeenCalledWith('/api/painel');
  });
  it('talvezInteresse lê /api/talvez-interesse (a janela é a do servidor)', async () => {
    const mock = simular(resposta({itens: []}));
    expect(await fonteApi.talvezInteresse()).toEqual({itens: []});
    expect(mock).toHaveBeenCalledWith('/api/talvez-interesse');
  });
  it('status lê /api/status', async () => {
    const mock = simular(resposta({atualizado_em: '2026-11-26T13:09:37-03:00'}));
    expect((await fonteApi.status()).atualizado_em).toBe('2026-11-26T13:09:37-03:00');
    expect(mock).toHaveBeenCalledWith('/api/status');
  });
  it('listar manda triagem repetido e nao_vamos=true', async () => {
    const mock = simular(resposta({}));
    mock.mockImplementation(async () => resposta({atualizado_em: null, editais: []}));
    await fonteApi.listar({triagens: ['participar', 'avaliando'], naoVamos: true});
    expect(mock).toHaveBeenCalledWith(
      '/api/editais?triagem=participar&triagem=avaliando&nao_vamos=true',
    );
    mock.mockClear();
    await fonteApi.listar({naoVamos: false});
    expect(mock).toHaveBeenCalledWith('/api/editais');
  });
  it('triar faz PUT com o token, corpo JSON e a barra do id preservada', async () => {
    sessao.token = 'tok';
    const gravada = {estado: 'participar', motivo: null, alterado_por: 'ana', alterado_em: 'x'};
    const mock = simular(resposta(gravada));
    mock.mockImplementation(async () => resposta(gravada));
    expect(await fonteApi.triar('sanepar~OE-345/26', 'participar')).toEqual(gravada);
    expect(mock).toHaveBeenCalledWith('/api/triagem/sanepar~OE-345/26', {
      method: 'PUT',
      headers: {Authorization: 'Bearer tok', 'Content-Type': 'application/json'},
      body: '{"estado":"participar"}',
    });
    await fonteApi.triar('sanepar~OE-345/26', 'nao_vamos', 'fora do perfil');
    expect((mock.mock.calls[1][1] as RequestInit).body).toBe(
      '{"estado":"nao_vamos","motivo":"fora do perfil"}',
    );
    sessao.token = null;
  });
  it('limparTriagem faz DELETE e aceita 204', async () => {
    const mock = simular(new Response(null, {status: 204}));
    await expect(fonteApi.limparTriagem('sanepar~OE-345/26')).resolves.toBeUndefined();
    expect(mock).toHaveBeenCalledWith('/api/triagem/sanepar~OE-345/26', {method: 'DELETE'});
  });
  it('401 na escrita encerra a sessão e vai para #/entrar', async () => {
    sessao.sair.mockClear();
    simular(resposta({detail: 'não autorizado'}, 401));
    const erro = await fonteApi.triar('pncp~1-1-1/2025', 'avaliando').catch((e: unknown) => e);
    expect((erro as ErroFonte).status).toBe(401);
    expect(sessao.sair).toHaveBeenCalledOnce();
    expect(window.location.hash).toBe('#/entrar');
  });
  it('429 na escrita vira ErroFonte com status 429', async () => {
    simular(resposta({detail: 'limite'}, 429));
    const erro = await fonteApi.limparTriagem('pncp~1-1-1/2025').catch((e: unknown) => e);
    expect(erro).toBeInstanceOf(ErroFonte);
    expect((erro as ErroFonte).status).toBe(429);
  });
  it('falha de rede vira ErroFonte sem status', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    const erro = await fonteApi.status().catch((e: unknown) => e);
    expect(erro).toBeInstanceOf(ErroFonte);
    expect((erro as ErroFonte).status).toBeUndefined();
  });
});

describe('limite da lista', () => {
  it('LIMITE_DA_LISTA é o padrão de `limite` de GET /api/editais no contrato', () => {
    type Parametro = {name: string; schema: {default?: number}};
    const contrato = JSON.parse(
      readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), '../../openapi.json'), 'utf8'),
    ) as {paths: Record<string, {get: {parameters: Parametro[]}}>};
    const limite = contrato.paths['/api/editais'].get.parameters.find(p => p.name === 'limite');
    expect(limite?.schema.default).toBe(LIMITE_DA_LISTA);
  });
});

describe('fonteApi: prioridade', () => {
  const resposta = (corpo: unknown, status = 200) =>
    new Response(JSON.stringify(corpo), {status, headers: {'Content-Type': 'application/json'}});
  const simular = (r: Response) => {
    const mock = vi.fn().mockImplementation(async () => r.clone());
    vi.stubGlobal('fetch', mock);
    return mock;
  };
  afterEach(() => vi.unstubAllGlobals());

  it('listar e painel mandam ordem repetida', async () => {
    const mock = simular(resposta({}));
    await fonteApi.painel(['local', 'prazo']);
    expect(mock).toHaveBeenCalledWith('/api/painel?ordem=local&ordem=prazo');
    await fonteApi.listar({ordem: ['valor', 'prazo']});
    expect(mock).toHaveBeenCalledWith('/api/editais?ordem=valor&ordem=prazo');
    await fonteApi.painel();
    expect(mock).toHaveBeenLastCalledWith('/api/painel');
  });
  it('preferencias lê /api/preferencias', async () => {
    const corpo = {prioridade: ['prazo'], disponiveis: ['prazo']};
    const mock = simular(resposta(corpo));
    expect(await fonteApi.preferencias()).toEqual(corpo);
    expect(mock).toHaveBeenCalledWith('/api/preferencias');
  });
  it('salvarPrioridade faz PUT com o token e o corpo {prioridade}', async () => {
    sessao.token = 'tok';
    const corpo = {prioridade: ['valor', 'prazo', 'aderencia', 'local'], disponiveis: ['prazo']};
    const mock = simular(resposta(corpo));
    expect(await fonteApi.salvarPrioridade(['valor', 'prazo', 'aderencia', 'local'])).toEqual(
      corpo,
    );
    expect(mock).toHaveBeenCalledWith('/api/preferencias', {
      method: 'PUT',
      headers: {Authorization: 'Bearer tok', 'Content-Type': 'application/json'},
      body: '{"prioridade":["valor","prazo","aderencia","local"]}',
      signal: expect.any(AbortSignal),
    });
    sessao.token = null;
  });
  it('PUT da prioridade pendurado é abortado no prazo e vira ErroFonte', async () => {
    vi.useFakeTimers();
    try {
      // O fetch só termina quando o sinal aborta, como um fetch de verdade.
      vi.stubGlobal(
        'fetch',
        vi.fn(
          (_: string, init: RequestInit) =>
            new Promise((_ok, falhar) =>
              init.signal?.addEventListener('abort', () => falhar(init.signal?.reason)),
            ),
        ),
      );
      const erro = fonteApi.salvarPrioridade(ORDEM).catch((e: unknown) => e);
      await vi.advanceTimersByTimeAsync(PRAZO_PRIORIDADE_MS - 1);
      expect(vi.mocked(fetch).mock.calls[0]?.[1]?.signal?.aborted).toBe(false);
      await vi.advanceTimersByTimeAsync(1);
      expect(await erro).toBeInstanceOf(ErroFonte);
    } finally {
      vi.useRealTimers();
    }
  });
  it('429 ao salvar vira ErroFonte com status 429', async () => {
    simular(resposta({detail: 'limite'}, 429));
    const erro = await fonteApi.salvarPrioridade(ORDEM).catch((e: unknown) => e);
    expect(erro).toBeInstanceOf(ErroFonte);
    expect((erro as ErroFonte).status).toBe(429);
  });
  it('401 ao salvar encerra a sessão', async () => {
    sessao.sair.mockClear();
    simular(resposta({detail: 'não autorizado'}, 401));
    const erro = await fonteApi.salvarPrioridade(ORDEM).catch((e: unknown) => e);
    expect((erro as ErroFonte).status).toBe(401);
    expect(sessao.sair).toHaveBeenCalledOnce();
  });
});

const ORDEM: Criterio[] = ['prazo', 'aderencia', 'valor', 'local'];

type Caso = {
  sem_teto?: boolean;
  nome: string;
  ordem: Criterio[] | null;
  considerar_veredito: boolean;
  esperado: string[];
};
type CasoValidacao = {
  nome: string;
  ordem: string[] | null;
  disponiveis: Criterio[];
  erro: string | null;
  resolvida: Criterio[] | null;
};
const casos = casosPrioridade as unknown as {
  agora: string;
  perfil: {uf_sede: string; valor_maximo_obra: string};
  editais: {
    id: string;
    encerramento: string | null;
    veredito: EditalDetalhe['veredito'];
    valor: string | null;
    uf: string | null;
  }[];
  ordenacao: Caso[];
  validacao: CasoValidacao[];
};

const capturar = (chamar: () => unknown): unknown => {
  try {
    return chamar();
  } catch (e) {
    return e;
  }
};

describe('casos de prioridade compartilhados com o back', () => {
  const editaisDosCasos = casos.editais.map(e =>
    edital({
      id_publico: `pncp~${e.id}`,
      data_encerramento_proposta: e.encerramento,
      veredito: e.veredito,
      valor_estimado: e.valor,
      uf: e.uf,
    }),
  );
  it.each(casos.ordenacao)('ordenação: $nome', c => {
    const perfil = {
      considerarVeredito: c.considerar_veredito,
      ufSede: casos.perfil.uf_sede,
      valorMaximoObra: c.sem_teto ? null : Number(casos.perfil.valor_maximo_obra),
    };
    const ordem = resolverOrdem(c.ordem ?? undefined, disponiveisDe(perfil));
    const ordenados = ordenarPorPrioridade([...editaisDosCasos].reverse(), ordem, perfil);
    expect(ordenados.map(e => e.id_publico.replace('pncp~', ''))).toEqual(c.esperado);
  });
  it.each(casos.validacao)('validação: $nome', c => {
    const resultado = capturar(() =>
      resolverOrdem((c.ordem ?? undefined) as Criterio[] | undefined, c.disponiveis),
    );
    if (c.erro === null) {
      expect(resultado).toEqual(c.resolvida);
    } else {
      expect(resultado).toBeInstanceOf(ErroFonte);
      expect((resultado as ErroFonte).status).toBe(422);
    }
  });
});

describe('fonteExemplo: prioridade', () => {
  it('Aderência não está disponível e a ordem com ela dá 422', async () => {
    const f = criarFonteExemplo(() => agora);
    expect((await f.preferencias()).disponiveis).toEqual(['prazo', 'valor', 'local']);
    await expect(f.listar({ordem: ['aderencia']})).rejects.toMatchObject({status: 422});
    await expect(f.painel(['valor', 'valor'])).rejects.toMatchObject({status: 422});
  });
  it('a Lista e o Painel seguem a ordem pedida (Local primeiro põe a UF do perfil na frente)', async () => {
    const f = criarFonteExemplo(() => agora);
    const lista = await f.listar({ordem: ['local']});
    expect(lista.editais[0].uf).toBe(PERFIL_EXEMPLO.ufSede);
    const painel = await f.painel(['local']);
    const decidir = painel.secoes.find(s => s.chave === 'decidir');
    expect(decidir?.editais[0].uf).toBe(PERFIL_EXEMPLO.ufSede);
    const semOrdem = await f.painel();
    expect(semOrdem.secoes.find(s => s.chave === 'decidir')?.editais[0].uf).not.toBe(
      PERFIL_EXEMPLO.ufSede,
    );
  });
  it('salvarPrioridade guarda em memória e recusa o que não é permutação', async () => {
    const f = criarFonteExemplo(() => agora);
    expect((await f.preferencias()).prioridade).toEqual(ORDEM);
    const nova: Criterio[] = ['local', 'valor', 'prazo', 'aderencia'];
    expect((await f.salvarPrioridade(nova)).prioridade).toEqual(nova);
    expect((await f.preferencias()).prioridade).toEqual(nova);
    for (const ruim of [['prazo'], ['prazo', 'prazo', 'valor', 'local'], [...ORDEM, 'prazo']]) {
      await expect(f.salvarPrioridade(ruim as Criterio[])).rejects.toMatchObject({status: 422});
    }
    expect((await f.preferencias()).prioridade).toEqual(nova);
  });
});

describe('fonteExemplo: ações da fase 2', () => {
  // Vistos na véspera: os abertos contam como novos.
  const com = (id: string, encerra: string | null) =>
    edital({
      id_publico: `pncp~${id}`,
      data_encerramento_proposta: encerra,
      primeiro_visto_em: '2026-11-25T10:00:00-03:00',
    });
  const base = {
    atualizado_em: '2026-11-26T09:00:00-03:00',
    editais: [
      com('reta', '2026-12-02T08:00:00'),
      com('perto', '2026-12-10T08:00:00'),
      com('longe', '2026-12-17T08:00:00'),
      com('encerrado', '2026-11-20T08:00:00'),
    ],
  };
  const nova = (em: () => Date = () => agora) => criarFonteExemplo(em, base);
  const ids = (editais: {id_publico: string}[]) => editais.map(e => e.id_publico);
  const fila = async (f: ReturnType<typeof nova>) => ids((await f.listar({triagens: ['sem']})).editais);
  const coluna = async (f: ReturnType<typeof nova>, chave: string) =>
    ids((await f.acompanhamento()).etapas.find(e => e.chave === chave)?.editais ?? []);
  const recusa = (promessa: Promise<unknown>, status: number) =>
    expect(promessa).rejects.toMatchObject({status});

  it('adiar tira o edital da fila, do Decidir e dos novos, e ele aparece nos adiados', async () => {
    const f = nova();
    expect(await f.adiar('pncp~perto', '2026-12-03')).toEqual({
      ate: '2026-12-03',
      por: 'local',
      em: agora.toISOString(),
    });
    expect(await fila(f)).toEqual(['pncp~reta', 'pncp~longe']);
    expect(ids((await f.listar({adiados: true})).editais)).toEqual(['pncp~perto']);
    // A lista sem recorte continua mostrando o adiado, com a data de volta.
    const perto = (await f.listar({})).editais.find(e => e.id_publico === 'pncp~perto');
    expect(perto?.adiado_ate).toBe('2026-12-03');
    expect((await f.obter('pncp~perto'))?.adiado_ate).toBe('2026-12-03');
    const painel = await f.painel();
    expect(painel.secoes.map(s => ids(s.editais))).toEqual([[], ['pncp~reta'], [], ['pncp~longe'], []]);
    expect(painel.contadores).toEqual({abertos: 3, decidir: 1, novos: 2, reta_final: 0});
  });

  it('o adiado que encerra em até 7 dias não sai da fila, e o adiamento vence no dia de volta', async () => {
    const f = nova();
    await f.adiar('pncp~reta', '2026-12-01');
    expect(await fila(f)).toContain('pncp~reta');
    expect(ids((await f.listar({adiados: true})).editais)).toEqual(['pncp~reta']);
    // O "longe" some até 30/11; no dia 30 já voltou e não conta mais como adiado.
    let dia = agora;
    const g = nova(() => dia);
    await g.adiar('pncp~longe', '2026-11-30');
    expect(await fila(g)).not.toContain('pncp~longe');
    dia = new Date('2026-11-30T08:00:00-03:00');
    expect(await fila(g)).toContain('pncp~longe');
    expect((await g.listar({adiados: true})).editais).toEqual([]);
    expect((await g.obter('pncp~longe'))?.adiado_ate).toBeNull();
  });

  it('adiar recusa data fora de amanhã a 60 dias, edital triado e id inexistente; triar apaga o adiamento', async () => {
    const f = nova();
    await recusa(f.adiar('pncp~perto', '2026-11-26'), 422);
    await recusa(f.adiar('pncp~perto', '2027-01-26'), 422);
    await recusa(f.adiar('pncp~perto', 'amanhã'), 422);
    await recusa(f.adiar('pncp~nada', '2026-12-03'), 404);
    await recusa(f.desfazerAdiar('pncp~nada'), 404);
    expect((await f.adiar('pncp~perto', '2027-01-25')).ate).toBe('2027-01-25');
    await f.triar('pncp~perto', 'avaliando');
    await recusa(f.adiar('pncp~perto', '2026-12-03'), 409);
    await f.limparTriagem('pncp~perto');
    expect(await fila(f)).toContain('pncp~perto');
    await f.adiar('pncp~longe', '2026-12-03');
    await f.desfazerAdiar('pncp~longe');
    expect(await fila(f)).toContain('pncp~longe');
  });

  it('a etapa só entra com "Vamos participar", trava a triagem e é lida de volta', async () => {
    const f = nova();
    await recusa(f.marcarEtapa('pncp~perto', {etapa: 'proposta_enviada'}), 409);
    await f.triar('pncp~perto', 'avaliando');
    await recusa(f.marcarEtapa('pncp~perto', {etapa: 'proposta_enviada'}), 409);
    await recusa(f.marcarEtapa('pncp~nada', {etapa: 'proposta_enviada'}), 404);
    await f.triar('pncp~perto', 'participar');
    const gravada = await f.marcarEtapa('pncp~perto', {
      etapa: 'resultado',
      resultado: 'perdemos',
      motivo: 'preco',
      observacao: '  por pouco ',
    });
    expect(gravada).toMatchObject({motivo: 'preco', observacao: 'por pouco', alterado_por: 'local'});
    expect((await f.obter('pncp~perto'))?.acompanhamento).toEqual(gravada);
    await recusa(f.triar('pncp~perto', 'nao_vamos'), 409);
    await recusa(f.limparTriagem('pncp~perto'), 409);
    expect((await f.triar('pncp~perto', 'participar')).estado).toBe('participar');
    await f.limparEtapa('pncp~perto');
    expect((await f.obter('pncp~perto'))?.acompanhamento).toBeNull();
    await f.limparTriagem('pncp~perto');
    expect((await f.obter('pncp~perto'))?.triagem).toBeNull();
  });

  it('o resumo diz a etapa na lista, no painel e no quadro; sem etapa, nulo', async () => {
    const f = nova();
    await f.triar('pncp~perto', 'participar');
    const naLista = async () =>
      (await f.listar({})).editais.find(e => e.id_publico === 'pncp~perto')?.etapa;
    const noPainel = async () =>
      (await f.painel()).secoes
        .flatMap(s => s.editais)
        .filter(e => e.id_publico === 'pncp~perto')
        .map(e => e.etapa);
    expect(await naLista()).toBeNull();
    await f.marcarEtapa('pncp~perto', {etapa: 'proposta_enviada'});
    expect(await naLista()).toBe('proposta_enviada');
    expect(await noPainel()).toEqual(['proposta_enviada']);
    expect((await f.obter('pncp~perto'))?.etapa).toBe('proposta_enviada');
    expect((await f.acompanhamento()).etapas[2].editais[0].etapa).toBe('proposta_enviada');
    await f.limparEtapa('pncp~perto');
    expect(await naLista()).toBeNull();
  });

  it.each([
    {etapa: 'resultado'},
    {etapa: 'proposta_enviada', resultado: 'vencemos'},
    {etapa: 'resultado', resultado: 'vencemos', motivo: 'preco'},
    {etapa: 'proposta_enviada', observacao: 'x'},
    {etapa: 'resultado', resultado: 'vencemos', observacao: 'x'.repeat(201)},
  ] as const)('etapa incoerente dá 422: %o', async etapa => {
    const f = nova();
    await f.triar('pncp~perto', 'participar');
    await recusa(f.marcarEtapa('pncp~perto', etapa), 422);
  });

  it('o quadro põe cada edital numa etapa só e mantém o encerrado com proposta enviada', async () => {
    let dia = new Date('2026-11-19T12:00:00-03:00');
    const f = nova(() => dia);
    await f.triar('pncp~encerrado', 'participar');
    await f.marcarEtapa('pncp~encerrado', {etapa: 'proposta_enviada'});
    dia = agora;
    await f.triar('pncp~longe', 'avaliando');
    await f.triar('pncp~reta', 'participar');
    await f.triar('pncp~perto', 'nao_vamos');
    await f.marcarItem('pncp~reta', 'Certidão negativa', true);
    await f.marcarItem('pncp~reta', 'Atestado', false);
    const quadro = await f.acompanhamento();
    expect(quadro.etapas.map(e => [e.chave, ids(e.editais)])).toEqual([
      ['avaliando', ['pncp~longe']],
      ['participar', ['pncp~reta']],
      ['proposta_enviada', ['pncp~encerrado']],
      ['resultado', []],
    ]);
    expect(quadro.etapas[1].editais[0]).toMatchObject({
      checklist_feitos: 1,
      checklist_total: 2,
      alterado: false,
      acompanhamento: null,
    });
    expect(quadro.etapas[2].editais[0].acompanhamento?.etapa).toBe('proposta_enviada');
    // Só o que encerra em até 7 dias, e ainda não encerrou, entra na semana.
    expect(quadro.semana).toEqual([
      {
        id_publico: 'pncp~reta',
        objeto: base.editais[0].objeto,
        orgao_nome: base.editais[0].orgao_nome,
        tipo: 'encerramento',
        quando: '2026-12-02T08:00:00',
        ate: null,
        dia_inteiro: false,
        a_conferir: false,
      },
    ]);
  });

  it('o resultado sai do quadro depois de 90 dias e o "Vamos participar" encerrado, depois de uma semana', async () => {
    let dia = new Date('2026-11-19T12:00:00-03:00');
    const f = nova(() => dia);
    await f.triar('pncp~encerrado', 'participar');
    await f.triar('pncp~reta', 'participar');
    await f.marcarEtapa('pncp~reta', {etapa: 'resultado', resultado: 'vencemos'});
    dia = agora;
    expect(await coluna(f, 'participar')).toEqual(['pncp~encerrado']);
    expect(await coluna(f, 'resultado')).toEqual(['pncp~reta']);
    dia = new Date('2026-11-28T12:00:00-03:00');
    expect(await coluna(f, 'participar')).toEqual([]);
    dia = new Date('2027-02-20T12:00:00-03:00');
    expect(await coluna(f, 'resultado')).toEqual([]);
  });

  it('checklist: põe, marca, tira e lê de volta; as sugestões da análise são objetos', async () => {
    const f = nova();
    const {sugestoes} = (await f.checklist('pncp~reta')) ?? {sugestoes: []};
    expect(sugestoes[0]).toEqual({
      campo: 'capital_social_minimo',
      exigido: 'R$ 150.000,00',
      texto: 'Capital social mínimo: R$ 150.000,00',
    });
    expect((await f.checklist('pncp~perto'))?.sugestoes).toEqual([]);
    expect(await f.checklist('pncp~nada')).toBeNull();
    await f.marcarItem('pncp~reta', `  ${sugestoes[0].texto} `, false);
    await f.marcarItem('pncp~reta', 'Atestado', false);
    expect(await f.marcarItem('pncp~reta', sugestoes[0].texto, true)).toMatchObject({
      feito: true,
      por: 'local',
    });
    const lido = await f.checklist('pncp~reta');
    expect(lido?.itens.map(i => [i.item, i.feito])).toEqual([
      [sugestoes[0].texto, true],
      ['Atestado', false],
    ]);
    expect(lido?.sugestoes).toHaveLength(sugestoes.length - 1);
    await f.tirarItem('pncp~reta', ' Atestado ');
    await f.tirarItem('pncp~reta', 'não está na lista');
    expect((await f.checklist('pncp~reta'))?.itens).toHaveLength(1);
    await recusa(f.marcarItem('pncp~reta', '   ', true), 422);
    await recusa(f.marcarItem('pncp~reta', 'x'.repeat(121), true), 422);
    await recusa(f.marcarItem('pncp~nada', 'Atestado', true), 404);
    await recusa(f.tirarItem('pncp~nada', 'Atestado'), 404);
  });

  it('o checklist recusa o item 101 mas ainda troca a marca de um que já está lá', async () => {
    const f = nova();
    for (let n = 1; n <= 100; n += 1) await f.marcarItem('pncp~perto', `item ${n}`, false);
    await recusa(f.marcarItem('pncp~perto', 'item 101', false), 409);
    expect((await f.marcarItem('pncp~perto', 'item 7', true)).feito).toBe(true);
  });

  it('anotações: escreve, lista na ordem, apaga e respeita os limites', async () => {
    const f = nova();
    expect(await f.anotacoes('pncp~nada')).toBeNull();
    const primeira = await f.anotar('pncp~perto', '  ligar para o órgão ');
    expect(primeira).toMatchObject({texto: 'ligar para o órgão', por: 'local', minha: true});
    const segunda = await f.anotar('pncp~perto', 'visita marcada');
    expect(segunda.id).not.toBe(primeira.id);
    expect(await f.anotacoes('pncp~perto')).toEqual([primeira, segunda]);
    expect(await f.anotacoes('pncp~longe')).toEqual([]);
    await f.apagarAnotacao('pncp~perto', primeira.id);
    await f.apagarAnotacao('pncp~perto', 9999);
    expect(await f.anotacoes('pncp~perto')).toEqual([segunda]);
    await recusa(f.anotar('pncp~perto', ' '), 422);
    await recusa(f.anotar('pncp~perto', 'x'.repeat(1001)), 422);
    await recusa(f.anotar('pncp~nada', 'oi'), 404);
    await recusa(f.apagarAnotacao('pncp~nada', 1), 404);
    for (let n = 2; n <= 50; n += 1) await f.anotar('pncp~perto', `nota ${n}`);
    await recusa(f.anotar('pncp~perto', 'a 51ª'), 409);
  });

  it('a contestação aparece na análise e, repetida no mesmo ponto, só troca o texto', async () => {
    const f = nova();
    const ponto = {campo: 'consorcio', trecho: 'será admitida', tipo: 'errado'} as const;
    expect(await f.contestar('pncp~reta', {...ponto, texto: ' é vedado '})).toMatchObject({
      ...ponto,
      texto: 'é vedado',
      por: 'local',
    });
    await f.contestar('pncp~reta', {campo: 'atestados', tipo: 'faltou', texto: 'faltou o atestado'});
    await f.contestar('pncp~reta', {...ponto, texto: 'na verdade é vedado'});
    expect((await f.analise('pncp~reta'))?.contestacoes?.map(c => [c.campo, c.trecho, c.texto])).toEqual([
      ['consorcio', 'será admitida', 'na verdade é vedado'],
      ['atestados', '', 'faltou o atestado'],
    ]);
    await recusa(f.contestar('pncp~reta', {campo: 'atestados', tipo: 'faltou'}), 422);
    await recusa(f.contestar('pncp~reta', {campo: ' ', tipo: 'errado'}), 422);
    await recusa(f.contestar('pncp~reta', {...ponto, texto: 'x'.repeat(501)}), 422);
    await recusa(f.contestar('pncp~nada', ponto), 404);
  });

  it('agendaDoEdital devolve um .ics com o encerramento', async () => {
    const f = nova();
    const agenda = await f.agendaDoEdital('pncp~reta');
    expect(agenda.type).toContain('text/calendar');
    const texto = await agenda.text();
    expect(texto).toContain('BEGIN:VCALENDAR');
    expect(texto).toContain('DTSTART;TZID=America/Sao_Paulo:20261202T080000');
    await recusa(f.agendaDoEdital('pncp~nada'), 404);
    const semPrazo = criarFonteExemplo(() => agora, {atualizado_em: null, editais: [com('x', null)]});
    expect(await (await semPrazo.agendaDoEdital('pncp~x')).text()).not.toContain('VEVENT');
  });

  it('visões: salva com a consulta normalizada, troca a de mesmo nome e apaga', async () => {
    const f = nova();
    expect(await f.salvarVisao('  Obras   SP ', '?triagem=sem&uf=PR&uf=SP&uf=PR&novos=false')).toEqual({
      nome: 'Obras SP',
      consulta: 'uf=SP&uf=PR&triagem=sem',
    });
    await f.salvarVisao('Adiados', 'adiados=true&encerra_em_dias=007');
    await f.salvarVisao('obras sp', '');
    expect(await f.visoes()).toEqual([
      {nome: 'obras sp', consulta: ''},
      {nome: 'Adiados', consulta: 'encerra_em_dias=7&adiados=true'},
    ]);
    await f.apagarVisao('ADIADOS');
    await f.apagarVisao('não existe');
    expect((await f.visoes()).map(v => v.nome)).toEqual(['obras sp']);
  });

  it.each([
    ['', 'uf=SP'],
    ['x'.repeat(41), 'uf=SP'],
    ['com\u0007controle', 'uf=SP'],
    ['.', 'uf=SP'],
    [' .. ', 'uf=SP'],
    ['Visão', 'ordem=prazo'],
    ['Visão', 'uf=RJ'],
    ['Visão', 'linha=redes&linha=perdas'],
    ['Visão', 'encerra_em_dias=366'],
    ['Visão', 'novos=talvez'],
  ])('visão recusada com 422: nome %j, consulta %j', async (nome, consulta) => {
    await recusa(nova().salvarVisao(nome, consulta), 422);
  });

  it('a 11ª visão é recusada, mas regravar uma das dez não', async () => {
    const f = nova();
    for (let n = 1; n <= 10; n += 1) await f.salvarVisao(`Visão ${n}`, 'uf=SP');
    await recusa(f.salvarVisao('Visão 11', 'uf=SP'), 409);
    expect(await f.salvarVisao('visão 3', 'uf=PR')).toEqual({nome: 'visão 3', consulta: 'uf=PR'});
  });

  it('saúde das coletas do exemplo: toda fonte em dia com a data do arquivo; sem data, sem leitura', async () => {
    const {fontes} = await nova().saudeColetas();
    expect(fontes.map(s => s.fonte)).toEqual(['pncp', 'sanepar', 'compesa', 'dae_jundiai', 'caesb']);
    expect(fontes[0]).toEqual({
      fonte: 'pncp',
      situacao: 'em_dia',
      dados_de: base.atualizado_em,
      ultima_execucao: base.atualizado_em,
      ultimo_status: 'concluida',
      problema: null,
      registros: 4,
      pendentes: 0,
    });
    const vazia = criarFonteExemplo(() => agora, {atualizado_em: null, editais: []});
    expect((await vazia.saudeColetas()).fontes.every(s => s.situacao === 'sem_leitura')).toBe(true);
  });

  it('saúde da IA do exemplo traz as duas janelas com a fonte do edital analisado', async () => {
    const saude = await nova().saudeIa();
    expect(saude?.janelas.map(j => [j.dias, j.fontes.map(m => m.fonte)])).toEqual([
      [7, ['todas', 'pncp']],
      [30, ['todas', 'pncp']],
    ]);
  });
});

describe('fonteApi: fase 2', () => {
  afterEach(() => vi.unstubAllGlobals());
  const ID = 'sanepar~OE-345/26';
  const JSON_TIPO = {'Content-Type': 'application/json'};

  it.each([
    ['saudeColetas', () => fonteApi.saudeColetas(), '/api/saude-coletas'],
    ['saudeIa', () => fonteApi.saudeIa(), '/api/saude-ia'],
    ['acompanhamento', () => fonteApi.acompanhamento(), '/api/acompanhamento'],
    ['checklist', () => fonteApi.checklist(ID), `/api/checklist/${ID}`],
    ['anotacoes', () => fonteApi.anotacoes(ID), `/api/anotacoes/${ID}`],
    ['visoes', () => fonteApi.visoes(), '/api/visoes'],
    ['perfil', () => fonteApi.perfil(), '/api/perfil'],
    ['pendenciasDoPerfil', () => fonteApi.pendenciasDoPerfil(), '/api/perfil/pendencias'],
    ['historicoDoPerfil', () => fonteApi.historicoDoPerfil(), '/api/perfil/historico'],
    ['listar adiados', () => fonteApi.listar({adiados: true}), '/api/editais?adiados=true'],
  ] as const)('%s lê %s', async (_nome, chamar, caminho) => {
    const mock = simularFetch(respostaJson({ok: true}));
    expect(await chamar()).toEqual({ok: true});
    expect(mock).toHaveBeenCalledWith(caminho);
  });

  it.each([
    ['saudeIa', 503, () => fonteApi.saudeIa()],
    ['checklist', 404, () => fonteApi.checklist(ID)],
    ['anotacoes', 404, () => fonteApi.anotacoes(ID)],
  ] as const)('%s com %i devolve null', async (_nome, status, chamar) => {
    simularFetch(respostaJson({detail: 'x'}, status));
    expect(await chamar()).toBeNull();
  });

  it.each([
    [
      'marcarEtapa',
      () => fonteApi.marcarEtapa(ID, {etapa: 'resultado', resultado: 'vencemos'}),
      `/api/acompanhamento/${ID}`,
      'PUT',
      '{"etapa":"resultado","resultado":"vencemos"}',
    ],
    [
      'marcarItem',
      () => fonteApi.marcarItem(ID, 'Atestado', true),
      `/api/checklist/${ID}`,
      'PUT',
      '{"item":"Atestado","feito":true}',
    ],
    ['adiar', () => fonteApi.adiar(ID, '2026-12-03'), `/api/adiar/${ID}`, 'PUT', '{"ate":"2026-12-03"}'],
    ['anotar', () => fonteApi.anotar(ID, 'oi'), `/api/anotacoes/${ID}`, 'POST', '{"texto":"oi"}'],
    [
      'contestar',
      () => fonteApi.contestar(ID, {campo: 'consorcio', tipo: 'errado'}),
      `/api/contestacoes/${ID}`,
      'POST',
      '{"campo":"consorcio","tipo":"errado"}',
    ],
    [
      'salvarVisao',
      () => fonteApi.salvarVisao('Obras/SP 1', 'uf=SP'),
      '/api/visoes/Obras%2FSP%201',
      'PUT',
      '{"consulta":"uf=SP"}',
    ],
  ] as const)('%s grava com corpo JSON e devolve o que a API gravou', async (_nome, chamar, caminho, method, body) => {
    const mock = simularFetch(respostaJson({gravado: true}));
    expect(await chamar()).toEqual({gravado: true});
    expect(mock).toHaveBeenCalledWith(caminho, {method, headers: JSON_TIPO, body});
  });

  it.each([
    ['limparEtapa', () => fonteApi.limparEtapa(ID), `/api/acompanhamento/${ID}`],
    ['tirarItem', () => fonteApi.tirarItem(ID, 'Certidão & CND'), `/api/checklist/${ID}?item=Certid%C3%A3o+%26+CND`],
    ['desfazerAdiar', () => fonteApi.desfazerAdiar(ID), `/api/adiar/${ID}`],
    ['apagarAnotacao', () => fonteApi.apagarAnotacao(ID, 12), `/api/anotacoes/${ID}/12`],
    ['apagarVisao', () => fonteApi.apagarVisao('Obras SP'), '/api/visoes/Obras%20SP'],
  ] as const)('%s faz DELETE e aceita 204', async (_nome, chamar, caminho) => {
    const mock = simularFetch(new Response(null, {status: 204}));
    await expect(chamar()).resolves.toBeUndefined();
    expect(mock).toHaveBeenCalledWith(caminho, {method: 'DELETE'});
  });

  it('409 na etapa vira ErroFonte com o status', async () => {
    simularFetch(respostaJson({detail: 'a etapa só pode ser registrada...'}, 409));
    await expect(fonteApi.marcarEtapa(ID, {etapa: 'proposta_enviada'})).rejects.toMatchObject({
      name: 'ErroFonte',
      status: 409,
    });
  });

  it('a recusa de uma escrita leva o detalhe da API, que vira a frase da tela', async () => {
    const detalhe = 'você já tem 50 anotações neste edital: apague alguma das suas antes de escrever outra';
    simularFetch(respostaJson({detail: detalhe}, 409));
    const erro: unknown = await fonteApi.anotar(ID, 'mais uma').catch((e: unknown) => e);
    expect(erro).toMatchObject({name: 'ErroFonte', status: 409, detalhe});
    expect(statusDoErro(erro)).toBe(409);
    expect(mensagemDoErro(erro, 'padrão')).toBe(
      'Você já tem 50 anotações neste edital: apague alguma das suas antes de escrever outra.',
    );
  });

  it('sem detalhe em texto (422 do FastAPI, corpo vazio, erro de fora) vale a frase padrão', async () => {
    simularFetch(
      respostaJson({detail: [{loc: ['body', 'texto'], msg: 'String should have at most 1000'}]}, 422),
      new Response('', {status: 500}),
    );
    const invalido: unknown = await fonteApi.anotar(ID, 'x').catch((e: unknown) => e);
    expect(invalido).toMatchObject({status: 422, detalhe: undefined});
    expect(mensagemDoErro(invalido, 'padrão')).toBe('padrão');
    const semCorpo: unknown = await fonteApi.anotar(ID, 'x').catch((e: unknown) => e);
    expect(semCorpo).toMatchObject({status: 500, detalhe: undefined});
    expect(mensagemDoErro(new Error('sem rede'), 'padrão')).toBe('padrão');
    expect(statusDoErro(new Error('sem rede'))).toBeUndefined();
    // Frase que já termina com pontuação não ganha outro ponto.
    expect(mensagemDoErro(new ErroFonte('x', 409, 'já existe!'), 'padrão')).toBe('Já existe!');
  });

  it('agendaDoEdital busca o .ics com o token e devolve o arquivo', async () => {
    sessao.token = 'tok';
    const ics = 'BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n';
    const mock = simularFetch(new Response(ics, {headers: {'Content-Type': 'text/calendar'}}));
    const arquivo = await fonteApi.agendaDoEdital(ID);
    sessao.token = null;
    expect(await arquivo.text()).toBe(ics);
    expect(mock).toHaveBeenCalledWith(`/api/agenda/${ID}.ics`, {
      headers: {Authorization: 'Bearer tok'},
    });
  });

  it('agendaDoEdital com 404 vira ErroFonte', async () => {
    simularFetch(respostaJson({detail: 'edital não encontrado'}, 404));
    await expect(fonteApi.agendaDoEdital(ID)).rejects.toMatchObject({status: 404});
  });
});

describe('fonteExemplo: perfil da empresa', () => {
  const com = (id: string, encerra: string) =>
    edital({id_publico: `pncp~${id}`, data_encerramento_proposta: encerra});
  const abertos = {
    atualizado_em: '2026-11-26T09:00:00-03:00',
    editais: [com('analisado', '2026-12-10T08:00:00'), com('outro', '2026-12-12T08:00:00')],
  };
  const nova = () => criarFonteExemplo(() => agora, abertos);

  it('traz um perfil de exemplo, editável e sem recálculo pendente', async () => {
    const perfil = await nova().perfil();
    expect(perfil).toMatchObject({
      alterado_por: 'exemplo',
      recalculo_pendente: false,
      pode_editar: true,
    });
    expect(perfil.dados?.porte).toBe('demais');
    // Tudo fictício: as bases e os atestados dizem que são de exemplo.
    expect(perfil.dados?.aderencia?.bases.every(b => b.nome.includes('exemplo'))).toBe(true);
    expect(perfil.dados?.atestados.length).toBeGreaterThan(0);
  });

  it('as pendências saem da análise dos editais abertos: o que o perfil de exemplo não informa', async () => {
    expect(await nova().pendenciasDoPerfil()).toEqual([
      {campo: 'subcontratacao', rotulo: 'Subcontratação', editais: 1},
    ]);
    // Com o único edital analisado já encerrado, não há o que pedir.
    const encerrado = criarFonteExemplo(() => agora, {
      ...abertos,
      editais: [com('analisado', '2026-11-20T08:00:00')],
    });
    expect(await encerrado.pendenciasDoPerfil()).toEqual([]);
  });

  it('salvarPerfil guarda em memória, com os decimais em texto, e pede o recálculo', async () => {
    const f = nova();
    const antes = await f.perfil();
    if (antes.dados === null) throw new Error('o exemplo tem perfil');
    const salvo = await f.salvarPerfil(
      {...antes.dados, capital_social: 2500000.5, uf_sede: 'SC'},
      antes.alterado_em,
    );
    expect(salvo).toMatchObject({
      alterado_por: 'local',
      alterado_em: agora.toISOString(),
      recalculo_pendente: true,
      pode_editar: true,
    });
    expect(salvo.dados?.capital_social).toBe('2500000.5');
    expect(await f.perfil()).toEqual(salvo);
    // O que não foi mexido continua igual, inclusive o bloco de aderência.
    expect(salvo.dados?.aderencia).toEqual(antes.dados.aderencia);
    // Outra fonte de exemplo não vê a gravação (cada uma tem a sua memória).
    expect((await nova().perfil()).dados?.uf_sede).toBe(antes.dados.uf_sede);
  });

  it('com o `alterado_em` de um perfil que já mudou, recusa com 409 e não grava', async () => {
    const relogio = {agora};
    const f = criarFonteExemplo(() => relogio.agora, abertos);
    const visto = await f.perfil();
    if (visto.dados === null) throw new Error('o exemplo tem perfil');
    // Outra pessoa grava no meio (aqui, a mesma fonte, um minuto depois).
    relogio.agora = new Date(agora.getTime() + 60_000);
    const dela = await f.salvarPerfil({...visto.dados, uf_sede: 'PR'}, visto.alterado_em);
    await expect(
      f.salvarPerfil({...visto.dados, uf_sede: 'SC'}, visto.alterado_em),
    ).rejects.toMatchObject({
      status: 409,
      detalhe: 'o perfil foi alterado por outra pessoa; recarregue a página antes de salvar',
    });
    expect((await f.perfil()).dados?.uf_sede).toBe('PR');
    // Com o `alterado_em` novo, grava; sem ele (nulo), vale o último a gravar.
    await f.salvarPerfil({...visto.dados, uf_sede: 'SC'}, dela.alterado_em);
    await f.salvarPerfil({...visto.dados, uf_sede: 'RS'}, null);
    expect((await f.perfil()).dados?.uf_sede).toBe('RS');
  });

  it('o histórico começa com a carga do exemplo e ganha quem salvou, do mais novo para o mais velho', async () => {
    const f = nova();
    const {dados} = await f.perfil();
    if (dados === null) throw new Error('o exemplo tem perfil');
    expect((await f.historicoDoPerfil()).map(a => a.por)).toEqual(['exemplo']);
    await f.salvarPerfil({...dados, uf_sede: 'PR'}, null);
    expect(await f.historicoDoPerfil()).toEqual([
      {por: 'local', em: agora.toISOString()},
      {por: 'exemplo', em: expect.any(String)},
    ]);
  });

  it.each([
    [{capital_social: '-1'}, 'capital_social: tem de ser maior ou igual a 0'],
    [{subcontratacao_percentual: '100.5'}, 'subcontratacao_percentual: tem de ser menor ou igual a 100'],
    [
      {atestados: [{descricao: '  ', termos: [], quantidade: '1', unidade: 'km'}]},
      'atestados.0.descricao: diga qual é o serviço do atestado',
    ],
  ])('recusa %j com 422 e a frase da API', async (mudanca, detalhe) => {
    const f = nova();
    const {dados} = await f.perfil();
    if (dados === null) throw new Error('o exemplo tem perfil');
    await expect(f.salvarPerfil({...dados, ...mudanca}, null)).rejects.toMatchObject({
      status: 422,
      detalhe,
    });
    expect((await f.perfil()).recalculo_pendente).toBe(false);
  });
});

describe('fonteApi: perfil da empresa', () => {
  afterEach(() => vi.unstubAllGlobals());

  const DADOS = {
    porte: 'me' as const,
    garantia_maxima_percentual: '5',
    faz_visita_tecnica: true,
    depende_de_consorcio: false,
    documentos: [],
    atestados: [],
    indices_contabeis: {},
    capital_social: '123456789012345.67',
  };

  it('salvarPerfil manda o perfil inteiro em `dados`, com o decimal em texto, por PUT', async () => {
    const mock = simularFetch(respostaJson({gravado: true}), respostaJson({gravado: true}));
    // Perfil ainda vazio: não há `alterado_em` para conferir, e o campo não vai.
    expect(await fonteApi.salvarPerfil(DADOS, null)).toEqual({gravado: true});
    expect(mock).toHaveBeenCalledWith('/api/perfil', {
      method: 'PUT',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({dados: DADOS}),
    });
    // Com perfil carregado, vai o `alterado_em` dele: a API recusa se já for outro.
    const VISTO = '2026-11-26T12:00:00-03:00';
    await fonteApi.salvarPerfil(DADOS, VISTO);
    expect(mock).toHaveBeenLastCalledWith('/api/perfil', {
      method: 'PUT',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({dados: DADOS, alterado_em: VISTO}),
    });
    expect(JSON.stringify({dados: DADOS})).toContain('"capital_social":"123456789012345.67"');
  });

  it.each([
    [422, 'capital_social: tem de ser maior ou igual a 0'],
    [403, 'você não tem permissão para editar o perfil da empresa'],
    [409, 'o perfil foi alterado por outra pessoa; recarregue a página antes de salvar'],
  ])('a recusa %i do PUT leva o detalhe em texto', async (status, detalhe) => {
    simularFetch(respostaJson({detail: detalhe}, status));
    await expect(fonteApi.salvarPerfil(DADOS, null)).rejects.toMatchObject({status, detalhe});
  });
});
