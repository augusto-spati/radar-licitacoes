// @vitest-environment jsdom
import {act, fireEvent, screen, within} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {ErroFonte} from '../dados/fonteApi';
import type {Fonte} from '../dados/fonte';
import type {Acompanhamento as Etapa, CartaoAcompanhamento, Quadro} from '../dados/tipos';
import {
  abrirMenuDoCartao as abrirMenu,
  cartaoAcompanhamento as cartao,
  escolherNoMenuDoCartao as escolher,
  fixarRelogio,
  fonteFalsa,
  renderizar,
  simularDialogo,
} from '../testes/apoio';
import {Acompanhamento} from './Acompanhamento';

fixarRelogio(new Date('2026-11-26T12:00:00-03:00'));
simularDialogo();

const etapa = (parcial: Partial<Etapa> = {}): Etapa => ({
  etapa: 'proposta_enviada',
  resultado: null,
  motivo: null,
  observacao: null,
  alterado_por: 'ana',
  alterado_em: '2026-11-25T10:15:00-03:00',
  ...parcial,
});


const REDE = cartao('Rede de esgoto', {checklist_feitos: 4, checklist_total: 6, alterado: true});
// Encerrou há uma semana e a proposta foi enviada: continua no quadro.
const ADUTORA = cartao('Adutora', {
  acompanhamento: etapa(),
  data_encerramento_proposta: '2026-11-19T08:00:00',
});
const POCO = cartao('Poço', {
  acompanhamento: etapa({etapa: 'resultado', resultado: 'perdemos', motivo: 'preco'}),
});

const quadro = (parcial: Partial<Record<'avaliando' | 'participar' | 'proposta_enviada' | 'resultado', CartaoAcompanhamento[]>> = {}): Quadro => ({
  etapas: (['avaliando', 'participar', 'proposta_enviada', 'resultado'] as const).map(chave => ({
    chave,
    editais: parcial[chave] ?? [],
  })),
  semana: [],
});
const CHEIO = quadro({
  avaliando: [cartao('Reservatório')],
  participar: [REDE],
  proposta_enviada: [ADUTORA],
  resultado: [POCO],
});

async function abrir(dados: Quadro, parcial: Partial<Fonte> = {}, consulta = '') {
  const fonte = fonteFalsa({acompanhamento: async () => dados, ...parcial});
  renderizar(<Acompanhamento />, {
    fonte,
    endereco: `/acompanhamento${consulta}`,
    padrao: '/acompanhamento',
  });
  await screen.findByRole('region', {name: 'Próximos 7 dias'});
  return fonte;
}

const coluna = (nome: string) => within(screen.getByRole('region', {name: nome}));
const cartoesDa = (nome: string) =>
  coluna(nome)
    .queryAllByRole('listitem')
    .map(c => within(c).getByRole('link').textContent);
const contadorDa = (nome: string) =>
  coluna(nome).getByRole('heading', {level: 2}).parentElement?.parentElement?.lastElementChild
    ?.textContent;

const aviso = () => within(screen.getByRole('region', {hidden: true, name: ''}));
const endereco = () => screen.getByRole('status', {name: 'endereço'}).textContent;

describe('Acompanhamento', () => {
  it('mostra o título, as quatro colunas com contador e os cartões de cada etapa', async () => {
    await abrir(CHEIO);
    expect(screen.getByRole('heading', {level: 1, name: 'Acompanhamento'})).toBeTruthy();
    expect(screen.getByText('Os editais que você marcou, da avaliação ao resultado.')).toBeTruthy();
    expect(screen.getAllByRole('heading', {level: 2}).map(h => h.textContent)).toEqual([
      'Próximos 7 dias',
      'Avaliando',
      'Vamos participar',
      'Proposta enviada',
      'Resultado',
    ]);
    expect(cartoesDa('Avaliando')).toEqual(['Reservatório']);
    expect(cartoesDa('Vamos participar')).toEqual(['Rede de esgoto']);
    expect(cartoesDa('Proposta enviada')).toEqual(['Adutora']);
    expect(cartoesDa('Resultado')).toEqual(['Poço']);
    expect(contadorDa('Vamos participar')).toBe('1');
  });

  it('o cartão mostra prazo, órgão, local e valor, o checklist e o selo de edital alterado', async () => {
    await abrir(CHEIO);
    const rede = coluna('Vamos participar');
    expect(rede.getByText('encerra em 14 dias · 10/12')).toBeTruthy();
    expect(
      rede.getByText('SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO · Holambra/SP · R$ 845 mil'),
    ).toBeTruthy();
    expect(rede.getByText('4 de 6 documentos prontos')).toBeTruthy();
    const barra = rede.getByRole('progressbar');
    expect(barra.getAttribute('aria-valuenow')).toBe('4');
    expect(barra.getAttribute('aria-valuemax')).toBe('6');
    expect(rede.getByText('Edital alterado')).toBeTruthy();
    expect(rede.getByRole('link', {name: 'Rede de esgoto'}).getAttribute('href')).toBe(
      '/edital/pncp~Rede%20de%20esgoto',
    );
    // Sem checklist não há barra; o resultado vem com o motivo.
    expect(coluna('Avaliando').queryByRole('progressbar')).toBeNull();
    expect(coluna('Resultado').getByText('Perdemos: Preço')).toBeTruthy();
  });

  it('edital encerrado com proposta enviada aparece, com o prazo como encerrado', async () => {
    await abrir(CHEIO);
    expect(coluna('Proposta enviada').getByText('encerrado · 19/11')).toBeTruthy();
  });

  it('coluna vazia mostra o texto de vazio e o contador zero', async () => {
    await abrir(quadro({participar: [REDE]}));
    expect(coluna('Avaliando').getByText('Nenhum edital em avaliação.')).toBeTruthy();
    expect(coluna('Proposta enviada').getByText('Nenhuma proposta esperando resultado.')).toBeTruthy();
    expect(coluna('Resultado').getByText('Nenhum resultado nos últimos 90 dias.')).toBeTruthy();
    expect(contadorDa('Resultado')).toBe('0');
  });

  it('mover para "Proposta enviada" chama a fonte e o cartão muda de coluna', async () => {
    const fonte = await abrir(CHEIO);
    const marcarEtapa = vi.spyOn(fonte, 'marcarEtapa');
    await escolher('Rede de esgoto', 'Proposta enviada');
    expect(marcarEtapa).toHaveBeenCalledWith(REDE.id_publico, {etapa: 'proposta_enviada'});
    expect(cartoesDa('Vamos participar')).toEqual([]);
    expect(cartoesDa('Proposta enviada')).toEqual(['Adutora', 'Rede de esgoto']);
    expect(contadorDa('Proposta enviada')).toBe('2');
    expect(aviso().getByText('Movido para Proposta enviada.')).toBeTruthy();
  });

  it('o Desfazer do aviso devolve o cartão à coluna de antes', async () => {
    const fonte = await abrir(CHEIO);
    const limparEtapa = vi.spyOn(fonte, 'limparEtapa');
    await escolher('Rede de esgoto', 'Proposta enviada');
    await act(async () =>
      fireEvent.click(aviso().getByText('Desfazer').closest('button') as HTMLElement),
    );
    expect(limparEtapa).toHaveBeenCalledWith(REDE.id_publico);
    expect(cartoesDa('Vamos participar')).toEqual(['Rede de esgoto']);
    expect(cartoesDa('Proposta enviada')).toEqual(['Adutora']);
  });

  it('falha ao gravar volta o cartão e avisa', async () => {
    const marcarEtapa = async () => {
      throw new ErroFonte('A API respondeu 500', 500);
    };
    await abrir(CHEIO, {marcarEtapa});
    await escolher('Rede de esgoto', 'Proposta enviada');
    expect(
      await aviso().findByText('Não foi possível salvar a etapa. Ela voltou ao que era.'),
    ).toBeTruthy();
    expect(cartoesDa('Vamos participar')).toEqual(['Rede de esgoto']);
    expect(cartoesDa('Proposta enviada')).toEqual(['Adutora']);
  });

  it('de "Proposta enviada": vencemos vai para Resultado; voltar vai para Vamos participar', async () => {
    const fonte = await abrir(CHEIO);
    const marcarEtapa = vi.spyOn(fonte, 'marcarEtapa');
    await escolher('Adutora', 'Resultado: vencemos');
    expect(marcarEtapa).toHaveBeenCalledWith(ADUTORA.id_publico, {
      etapa: 'resultado',
      resultado: 'vencemos',
    });
    expect(cartoesDa('Resultado')).toEqual(['Poço', 'Adutora']);
    expect(coluna('Resultado').getByText('Vencemos')).toBeTruthy();

    await escolher('Adutora', 'Desfazer o resultado');
    expect(cartoesDa('Proposta enviada')).toEqual(['Adutora']);
    await escolher('Adutora', 'Voltar para Vamos participar');
    expect(cartoesDa('Vamos participar')).toEqual(['Rede de esgoto', 'Adutora']);
  });

  it('"perdemos" sem motivo não envia; com motivo grava e o cartão vai para Resultado', async () => {
    const fonte = await abrir(CHEIO);
    const marcarEtapa = vi.spyOn(fonte, 'marcarEtapa');
    await escolher('Adutora', 'Resultado: perdemos…');
    const dialogo = within(screen.getByRole('dialog', {hidden: true}));
    const registrar = dialogo.getByText('Registrar resultado').closest('button') as HTMLElement;
    await act(async () => fireEvent.click(registrar));
    expect(marcarEtapa).not.toHaveBeenCalled();
    expect(dialogo.getByText('Escolha o motivo.')).toBeTruthy();
    expect(cartoesDa('Proposta enviada')).toEqual(['Adutora']);

    await act(async () => fireEvent.click(dialogo.getByLabelText('Inabilitação')));
    await act(async () => fireEvent.click(registrar));
    expect(marcarEtapa).toHaveBeenCalledWith(ADUTORA.id_publico, {
      etapa: 'resultado',
      resultado: 'perdemos',
      motivo: 'inabilitacao',
      observacao: null,
    });
    expect(cartoesDa('Resultado')).toEqual(['Poço', 'Adutora']);
    expect(coluna('Resultado').getByText('Perdemos: Inabilitação')).toBeTruthy();
  });

  it('o cartão em Avaliando só oferece abrir o edital e o checklist', async () => {
    await abrir(CHEIO);
    const itens = async (objeto: string) =>
      (await abrirMenu(objeto)).getAllByRole('menuitem', {hidden: true}).map(i => i.textContent);
    expect(await itens('Reservatório')).toEqual(['Abrir o edital', 'Abrir o checklist']);
    expect(await itens('Rede de esgoto')).toEqual([
      'Abrir o edital',
      'Abrir o checklist',
      'Proposta enviada',
    ]);
  });

  it('"Lista" vai para a URL e mostra a mesma informação numa tabela agrupada por etapa', async () => {
    await abrir(CHEIO);
    fireEvent.click(screen.getByRole('radio', {name: 'Lista'}));
    const tabela = within(await screen.findByRole('table', {name: 'Editais acompanhados'}));
    expect(endereco()).toBe('/acompanhamento?visao=lista');
    expect(tabela.getAllByRole('columnheader').map(c => c.textContent)).toEqual([
      'Edital',
      'Prazo',
      'Valor',
      'O que falta',
      'Ações',
    ]);
    expect(tabela.getAllByRole('row').map(l => l.textContent)).toEqual([
      expect.stringContaining('Edital'),
      expect.stringMatching(/^Avaliando/),
      expect.stringContaining('Reservatório'),
      expect.stringMatching(/^Vamos participar/),
      expect.stringContaining('4 de 6 documentos prontos'),
      expect.stringMatching(/^Proposta enviada/),
      expect.stringContaining('Adutora'),
      expect.stringMatching(/^Resultado/),
      expect.stringContaining('Perdemos: Preço'),
    ]);
    expect(screen.queryByRole('region', {name: 'Avaliando'})).toBeNull();

    fireEvent.click(screen.getByRole('radio', {name: 'Quadro'}));
    expect(endereco()).toBe('/acompanhamento');
    expect(cartoesDa('Avaliando')).toEqual(['Reservatório']);
  });

  it('`?visao=lista` abre na lista e o menu da linha move de etapa', async () => {
    const fonte = await abrir(CHEIO, {}, '?visao=lista');
    const marcarEtapa = vi.spyOn(fonte, 'marcarEtapa');
    expect(screen.getByRole('radio', {name: 'Lista'}).getAttribute('aria-checked')).toBe('true');
    await escolher('Rede de esgoto', 'Proposta enviada');
    expect(marcarEtapa).toHaveBeenCalledWith(REDE.id_publico, {etapa: 'proposta_enviada'});
    const linhas = within(screen.getByRole('table')).getAllByRole('row').map(l => l.textContent);
    expect(linhas.some(l => /^Vamos participar/.test(l ?? ''))).toBe(false);
  });

  it('no fim diz onde ficam os descartados, com o link, sem prometer número nem pedir a lista', async () => {
    const listar = vi.fn<Fonte['listar']>();
    await abrir(CHEIO, {listar});
    const link = screen.getByRole('link', {name: 'aba Descartados da lista de editais'});
    expect(link.getAttribute('href')).toBe('/editais?triagem=nao_vamos');
    expect(link.parentElement?.textContent).toBe(
      'Os descartados ficam na aba Descartados da lista de editais.',
    );
    expect(screen.queryByText(/^Não vamos:/)).toBeNull();
    expect(listar).not.toHaveBeenCalled();
  });

  it('sem nenhum edital acompanhado mostra o vazio com o caminho para o Hoje', async () => {
    renderizar(<Acompanhamento />, {fonte: fonteFalsa({acompanhamento: async () => quadro()})});
    expect(await screen.findByText('Nenhum edital em acompanhamento')).toBeTruthy();
    expect(screen.getByRole('link', {name: 'Ir para o Hoje'}).getAttribute('href')).toBe('/');
    expect(screen.queryByRole('region', {name: 'Próximos 7 dias'})).toBeNull();
    // A frase dos descartados não fica solta embaixo do aviso de vazio.
    expect(screen.queryByText(/Os descartados ficam na/)).toBeNull();
  });

  it('mostra o esqueleto enquanto carrega e, se falhar, deixa tentar de novo', async () => {
    const acompanhamento = vi
      .fn<Fonte['acompanhamento']>()
      .mockRejectedValueOnce(new Error('A API respondeu 500'))
      .mockResolvedValue(CHEIO);
    renderizar(<Acompanhamento />, {fonte: fonteFalsa({acompanhamento})});
    expect(screen.getByRole('status', {name: 'Carregando o acompanhamento'})).toBeTruthy();
    expect(await screen.findByText('Não foi possível carregar o acompanhamento')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Tentar de novo'}));
    expect(await screen.findByRole('region', {name: 'Vamos participar'})).toBeTruthy();
  });

  it('os prazos da semana vêm do quadro', async () => {
    await abrir({
      ...CHEIO,
      semana: [
        {
          id_publico: REDE.id_publico,
          objeto: REDE.objeto,
          orgao_nome: REDE.orgao_nome,
          tipo: 'sessao',
          quando: '2026-11-27T09:00:00',
          ate: null,
          dia_inteiro: false,
          a_conferir: false,
        },
      ],
    });
    const semana = within(screen.getByRole('region', {name: 'Próximos 7 dias'}));
    expect(semana.getByText('09:00 · Sessão')).toBeTruthy();
  });

  const prazoDa = (c: CartaoAcompanhamento): Quadro['semana'][number] => ({
    id_publico: c.id_publico,
    objeto: c.objeto,
    orgao_nome: c.orgao_nome,
    tipo: 'sessao',
    quando: '2026-11-27T09:00:00',
    ate: null,
    dia_inteiro: false,
    a_conferir: false,
  });
  const faixa = () => within(screen.getByRole('region', {name: 'Próximos 7 dias'}));

  it('registrar o resultado tira o prazo do edital da faixa na hora, e o Desfazer devolve', async () => {
    const acompanhamento = vi.fn(async () => ({...CHEIO, semana: [prazoDa(ADUTORA), prazoDa(REDE)]}));
    await abrir(CHEIO, {acompanhamento});
    expect(faixa().getAllByText('09:00 · Sessão')).toHaveLength(2);

    await escolher('Adutora', 'Resultado: vencemos');
    expect(faixa().getAllByText('09:00 · Sessão')).toHaveLength(1);
    expect(faixa().getByRole('link', {name: 'Rede de esgoto'})).toBeTruthy();
    expect(faixa().queryByRole('link', {name: 'Adutora'})).toBeNull();
    // Registrar não recarrega: o prazo continua guardado para o "Desfazer".
    expect(acompanhamento).toHaveBeenCalledTimes(1);

    await act(async () =>
      fireEvent.click(aviso().getByText('Desfazer').closest('button') as HTMLElement),
    );
    expect(faixa().getAllByText('09:00 · Sessão')).toHaveLength(2);
  });

  it('tirar um edital de "Resultado" recarrega o quadro sem tirá-lo da tela, para os prazos dele voltarem', async () => {
    // Na primeira carga a API não manda os prazos do Poço (ele tem resultado); na segunda, manda.
    const acompanhamento = vi
      .fn<Fonte['acompanhamento']>()
      .mockResolvedValueOnce(CHEIO)
      .mockResolvedValue({...CHEIO, semana: [prazoDa(POCO)]});
    await abrir(CHEIO, {acompanhamento});
    expect(faixa().queryByText('09:00 · Sessão')).toBeNull();

    await escolher('Poço', 'Desfazer o resultado');
    expect(await faixa().findByText('09:00 · Sessão')).toBeTruthy();
    expect(acompanhamento).toHaveBeenCalledTimes(2);
    // O toque vale sobre a carga nova (que ainda traz o Poço em "Resultado").
    expect(cartoesDa('Proposta enviada')).toEqual(['Adutora', 'Poço']);
    expect(screen.queryByRole('status', {name: 'Carregando o acompanhamento'})).toBeNull();
  });
});
