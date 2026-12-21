// @vitest-environment jsdom
import {useState} from 'react';
import {act, cleanup, fireEvent, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {Button} from '@astryxdesign/core/Button';
import {VStack} from '@astryxdesign/core/Stack';
import type {Fonte} from '../dados/fonte';
import type {Analise, EditalResumo, Historico, ItemAnalise} from '../dados/tipos';
import {useTriagem} from '../dados/useTriagem';
import {edital, fixarRelogio, fonteFalsa, pendente, renderizar, vemAntes} from '../testes/apoio';
import {PreviaEdital} from './PreviaEdital';

// 26/11/2026 12:00 em Brasília.
fixarRelogio(new Date('2026-11-26T12:00:00-03:00'));

const ID = 'pncp~7/2026';
const adutora = edital({id_publico: ID, objeto: 'Adutora em Jundiaí', valor_estimado: '1000000'});

const item = (situacao: ItemAnalise['situacao'], exigido: string, onde: Partial<ItemAnalise> = {}) =>
  ({situacao, exigido, documento: null, pagina: null, ...onde}) as ItemAnalise;
const analise = (veredito: Analise['veredito'], itens: ItemAnalise[]) =>
  ({id_publico: ID, veredito, itens}) as Analise;
const regua = (linha: string, mediana: string | null, poucos_casos = false) => ({
  linha,
  mediana,
  poucos_casos,
  uf: null,
  faixa: null,
  casos: poucos_casos ? 2 : 12,
  p25: mediana,
  p75: mediana,
});
const historico = (total: number, reguas: Historico['reguas'] = []) =>
  ({total, reguas}) as Historico;

// A prévia com a triagem de verdade (useTriagem sobre a fonte falsa).
const aoAdiar = vi.fn<(ate: string | null) => void>();
function Previa({e}: {e: EditalResumo | null}) {
  const triagem = useTriagem();
  const href = e === null ? '/editais' : `/edital/${encodeURIComponent(e.id_publico)}`;
  return (
    <PreviaEdital
      edital={e}
      agora={new Date()}
      triagem={triagem}
      hrefCompleto={href}
      adiamento={{ate: e?.adiado_ate ?? null, aoMudar: aoAdiar}}
    />
  );
}

const montar = (e: EditalResumo | null, parcial: Partial<Fonte> = {}) =>
  renderizar(<Previa e={e} />, {fonte: fonteFalsa(parcial)});
const pronta = () => screen.findByRole('group', {name: 'Triagem'});
const NAO_ANALISADO = 'Este edital ainda não foi analisado.';

describe('PreviaEdital', () => {
  it('a triagem e o "Ver depois" vêm antes do resumo da análise', async () => {
    montar(adutora, {
      analise: async () => analise('verificar', [item('verificar', 'Atestado de rede')]),
    });
    const triagem = await pronta();
    const resumo = await screen.findByRole('heading', {name: 'Análise: A verificar'});
    const verDepois = screen.getByRole('button', {name: 'Ver depois'});
    expect(vemAntes(triagem, verDepois)).toBe(true);
    expect(vemAntes(verDepois, resumo)).toBe(true);
  });

  it('sem edital mostra "Nada selecionado" e não busca nada', () => {
    const chamada = vi.fn<Fonte['analise']>(async () => null);
    montar(null, {analise: chamada, historico: chamada as Fonte['historico']});
    expect(screen.getByText('Nada selecionado')).toBeTruthy();
    expect(screen.getByText('Escolha um edital da fila para ver o resumo e decidir.')).toBeTruthy();
    expect(screen.queryByRole('group', {name: 'Triagem'})).toBeNull();
    expect(chamada).not.toHaveBeenCalled();
  });

  it('mostra de onde é, o objeto e o link do edital completo', async () => {
    montar(adutora);
    await pronta();
    expect(screen.getByRole('heading', {level: 3, name: 'Adutora em Jundiaí'})).toBeTruthy();
    expect(
      screen.getByText(
        'SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO · Holambra/SP · Concorrência - Eletrônica · PNCP',
      ),
    ).toBeTruthy();
    expect(screen.getByRole('link', {name: 'Abrir edital completo'}).getAttribute('href')).toBe(
      '/edital/pncp~7%2F2026',
    );
  });

  it('fatos: prazo com a data, valor e, sem encaixe nem régua, mais nada', async () => {
    montar(adutora);
    await pronta();
    expect(screen.getByText('Propostas até')).toBeTruthy();
    // O prazo cabe numa linha: a data inteira fica só na linha de apoio.
    expect(screen.getByText('encerra em 14 dias')).toBeTruthy();
    expect(screen.queryByText(/· 10\/12$/)).toBeNull();
    expect(screen.getByText('10/12/2026 08:00')).toBeTruthy();
    expect(screen.getByText('Valor estimado')).toBeTruthy();
    expect(screen.getByText('R$ 1,00 mi')).toBeTruthy();
    expect(screen.queryByText('Encaixe com a FR')).toBeNull();
    expect(screen.queryByRole('progressbar')).toBeNull();
    expect(screen.queryByText('Corte provável')).toBeNull();
  });

  it('edital com etapa registrada: a triagem fica desabilitada, com a frase que diz o que fazer', async () => {
    const triagem = {estado: 'participar', motivo: null, alterado_por: 'ana', alterado_em: ''} as const;
    const triar = vi.fn<Fonte['triar']>();
    montar({...adutora, triagem, etapa: 'proposta_enviada'}, {triar});
    await pronta();
    for (const rotulo of ['Avaliando', 'Vamos participar', 'Não vamos']) {
      const opcao = screen.getByRole('button', {name: rotulo}) as HTMLButtonElement;
      expect(opcao.disabled || opcao.getAttribute('aria-disabled') === 'true').toBe(true);
      fireEvent.click(opcao);
    }
    expect(triar).not.toHaveBeenCalled();
    expect(screen.getByText('Desfaça a etapa antes de mudar a triagem')).toBeTruthy();
    cleanup();

    // Sem etapa, nada disso.
    montar({...adutora, triagem, etapa: null});
    await pronta();
    expect(screen.queryByText('Desfaça a etapa antes de mudar a triagem')).toBeNull();
  });

  it('"Ver depois" aparece no edital sem triagem e adia pelo atalho', async () => {
    aoAdiar.mockClear();
    montar(adutora);
    await pronta();
    fireEvent.click(screen.getByRole('button', {name: 'Ver depois'}));
    fireEvent.click(screen.getByRole('button', {name: '14 dias'}));
    expect(aoAdiar).toHaveBeenCalledExactlyOnceWith('2026-12-10');
  });

  it('edital adiado mostra até quando e "Desfazer"', async () => {
    aoAdiar.mockClear();
    montar({...adutora, adiado_ate: '2026-12-09'});
    await pronta();
    expect(screen.getByText('Adiado até 09/12')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Desfazer'}));
    expect(aoAdiar).toHaveBeenCalledExactlyOnceWith(null);
  });

  it('com triagem o "Ver depois" não aparece; ao triar, ele some', async () => {
    const triagem = {estado: 'avaliando', motivo: null, alterado_por: 'ana', alterado_em: ''} as const;
    montar({...adutora, triagem});
    await pronta();
    expect(screen.queryByRole('button', {name: 'Ver depois'})).toBeNull();
    cleanup();

    montar(adutora);
    await pronta();
    expect(screen.getByRole('button', {name: 'Ver depois'})).toBeTruthy();
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Avaliando'})));
    expect(screen.queryByRole('button', {name: 'Ver depois'})).toBeNull();
  });

  it('sem data de encerramento o prazo fica sem a linha de apoio', async () => {
    montar({...adutora, data_encerramento_proposta: null, prazo_a_confirmar: true});
    await pronta();
    expect(screen.getByText('data a confirmar')).toBeTruthy();
    expect(screen.queryByText('—')).toBeNull();
  });

  it('com encaixe mostra a nota e a barra', async () => {
    const aderencia = {pontos: 35, estimados: 0, baixa_confianca: false, criterios: [], portas: []};
    montar({...adutora, aderencia});
    await pronta();
    expect(screen.getByText('35 de 100')).toBeTruthy();
    const barra = screen.getByRole('progressbar', {name: 'Encaixe com a FR'});
    expect(barra.getAttribute('aria-valuenow')).toBe('35');
  });

  it('edital sem análise avisa que ainda não foi analisado', async () => {
    montar(adutora);
    expect(await screen.findByText(NAO_ANALISADO)).toBeTruthy();
    expect(screen.queryByRole('heading', {name: /^Análise/})).toBeNull();
  });

  it('enquanto a análise carrega mostra o esqueleto, e a triagem já está na tela', async () => {
    const espera = pendente<Analise | null>();
    montar(adutora, {analise: () => espera.promessa});
    expect(await screen.findByRole('status', {name: 'Carregando a análise'})).toBeTruthy();
    expect(screen.getByRole('button', {name: 'Não vamos'})).toBeTruthy();
    await act(async () => espera.resolver(null));
    expect(screen.getByText(NAO_ANALISADO)).toBeTruthy();
    expect(screen.queryByRole('status', {name: 'Carregando a análise'})).toBeNull();
  });

  it('erro ao carregar a análise avisa sem derrubar a prévia', async () => {
    montar(adutora, {
      analise: async () => {
        throw new Error('rede');
      },
    });
    expect(await screen.findByText('Não foi possível carregar a análise.')).toBeTruthy();
    expect(screen.queryByText(NAO_ANALISADO)).toBeNull();
    expect(screen.getByRole('heading', {level: 3, name: 'Adutora em Jundiaí'})).toBeTruthy();
  });

  it('resumo da análise: veredito e até 4 itens, primeiro o que pede atenção, sem os informativos', async () => {
    const itens = [
      item('informativo', 'Visita técnica facultativa'),
      item('atende', 'Capital de R$ 100 mil', {documento: 'Edital', pagina: 12}),
      item('nao_atende', 'Atestado de adutora de 600 mm', {documento: 'Termo de referência'}),
      item('verificar', 'Atestado de rede de esgoto'),
      item('atende', 'Índice de liquidez'),
      item('atende', 'Certidão do CREA'),
    ];
    montar(adutora, {analise: async () => analise('verificar', itens)});
    expect(await screen.findByRole('heading', {level: 4, name: 'Análise: A verificar'})).toBeTruthy();
    const mostrados = screen.getAllByText(/^(Atestado|Capital|Índice|Certidão|Visita)/);
    expect(mostrados.map(m => m.textContent)).toEqual([
      'Atestado de rede de esgoto',
      'Atestado de adutora de 600 mm',
      'Capital de R$ 100 mil',
      'Índice de liquidez',
    ]);
    expect(screen.getByText('Conferir')).toBeTruthy();
    expect(screen.getByText('Não atende')).toBeTruthy();
    expect(screen.getAllByText('Atende')).toHaveLength(2);
    expect(screen.getByText('Edital, pág. 12')).toBeTruthy();
    expect(screen.getByText('Termo de referência')).toBeTruthy();
  });

  it.each([
    ['apto', 'Análise: Apto'],
    ['inapto', 'Análise: Fora do perfil'],
  ] as const)('veredito %s vira "%s"', async (veredito, titulo) => {
    montar(adutora, {analise: async () => analise(veredito, [])});
    expect(await screen.findByRole('heading', {level: 4, name: titulo})).toBeTruthy();
  });

  it('histórico com régua da linha: corte provável e a frase com o desconto mediano', async () => {
    montar(adutora, {historico: async () => historico(12, [regua('redes', '0.11')])});
    expect(
      await screen.findByText(
        'O órgão tem 12 contratações parecidas no histórico. Desconto mediano de quem venceu: 11%.',
      ),
    ).toBeTruthy();
    expect(screen.getByText('Corte provável')).toBeTruthy();
    expect(screen.getByText('R$ 890 mil')).toBeTruthy();
    expect(screen.getByText('pelo desconto mediano do órgão')).toBeTruthy();
  });

  it('histórico sem régua que sirva: só a contagem, sem corte', async () => {
    montar(adutora, {historico: async () => historico(12, [regua('redes', '0.30', true)])});
    expect(
      await screen.findByText('O órgão tem 12 contratações parecidas no histórico.'),
    ).toBeTruthy();
    expect(screen.queryByText('Corte provável')).toBeNull();
  });

  it('histórico sem contratação parecida não gera a frase do órgão', async () => {
    montar(adutora, {historico: async () => historico(0, [regua('redes', '0.11')])});
    await screen.findByText('Corte provável');
    expect(screen.queryByText(/^O órgão tem/)).toBeNull();
  });

  it('a triagem mostra o estado do edital e "Não vamos" grava pela fonte', async () => {
    const triar = vi.fn<Fonte['triar']>(async (_id, estado) => ({
      estado,
      motivo: null,
      alterado_por: 'ana',
      alterado_em: '2026-11-26T12:00:00-03:00',
    }));
    montar(adutora, {triar});
    await pronta();
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Não vamos'})));
    expect(triar).toHaveBeenCalledWith(ID, 'nao_vamos', undefined);
    expect(screen.getByRole('button', {name: 'Não vamos'}).getAttribute('aria-pressed')).toBe(
      'true',
    );
    expect(screen.getByText(/^Não vamos \(ana\)/)).toBeTruthy();
  });

  it('trocar de edital busca a análise do novo e não mostra a do anterior', async () => {
    const outro = edital({id_publico: 'pncp~8/2026', objeto: 'Reservatório em Recife'});
    const buscar = vi.fn<Fonte['analise']>(async id =>
      id === ID ? analise('apto', [item('atende', 'Capital de R$ 100 mil')]) : null,
    );
    function Troca() {
      const [atual, setAtual] = useState(adutora);
      return (
        <VStack gap={2}>
          <Button label="Ir para o outro" onClick={() => setAtual(outro)} />
          <Previa e={atual} />
        </VStack>
      );
    }
    renderizar(<Troca />, {fonte: fonteFalsa({analise: buscar})});
    expect(await screen.findByText('Capital de R$ 100 mil')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Ir para o outro'}));
    // Na mesma renderização da troca o resumo do anterior já saiu.
    expect(screen.queryByText('Capital de R$ 100 mil')).toBeNull();
    expect(screen.getByRole('heading', {level: 3, name: 'Reservatório em Recife'})).toBeTruthy();
    expect(await screen.findByText(NAO_ANALISADO)).toBeTruthy();
    expect(buscar).toHaveBeenLastCalledWith('pncp~8/2026');
  });
});
