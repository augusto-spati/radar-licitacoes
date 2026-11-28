// @vitest-environment jsdom
import {afterEach, describe, expect, it, vi} from 'vitest';
import {ErroFonte, PRAZO_PRIORIDADE_MS, fonteApi} from './fonteApi';
import casosPrioridade from './casos-prioridade.json';
import {
  PERFIL_EXEMPLO,
  criarFonteExemplo,
  disponiveisDe,
  ordenarPorPrioridade,
  resolverOrdem,
} from './fonteExemplo';
import {edital} from '../testes/apoio';
import type {Criterio, EditalDetalhe, Linha} from './tipos';

// Sem sessão por padrão; os testes da escrita põem um token.
const sessao = vi.hoisted(() => ({token: null as string | null, sair: vi.fn()}));
vi.mock('./sessao', () => ({obterToken: async () => sessao.token, sair: sessao.sair}));

const agora = new Date('2026-11-26T12:00:00-03:00');
// Só o Prazo vale: a ordem é a do encerramento crescente, sem as faixas de Valor e Local.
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
  it('sem "todos" só traz encerramento no futuro, em ordem crescente', async () => {
    const {editais} = await fonteExemplo.listar({});
    const datas = editais.map(e => e.data_encerramento_proposta);
    expect(datas.every(d => d !== null && new Date(`${d}-03:00`) > agora)).toBe(true);
    expect(datas).toEqual([...datas].sort());
  });
  it('com "todos" traz também os encerrados e os sem data, nulos por último', async () => {
    const depois = criarFonteExemplo(
      () => new Date('2026-12-05T12:00:00-03:00'),
      undefined,
      SO_PRAZO,
    );
    const abertos = await depois.listar({});
    const todos = await depois.listar({todos: true});
    expect(todos.editais.length).toBeGreaterThan(abertos.editais.length);
    const datas = todos.editais.map(e => e.data_encerramento_proposta);
    const comData = datas.filter(d => d !== null);
    expect(comData).toEqual([...comData].sort());
    expect(datas.slice(comData.length).every(d => d === null)).toBe(true);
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
      valorMaximoObra: Number(casos.perfil.valor_maximo_obra),
    };
    const ordem = resolverOrdem(c.ordem ?? undefined, disponiveisDe(perfil));
    const ordenados = ordenarPorPrioridade(
      [...editaisDosCasos].reverse(),
      ordem,
      perfil,
      new Date(casos.agora),
    );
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
