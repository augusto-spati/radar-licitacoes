// @vitest-environment jsdom
import {act, cleanup, fireEvent, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {Fonte} from '../dados/fonte';
import type {Analise, EditalDetalhe, Historico, ReferenciaPreco} from '../dados/tipos';
import {
  analiseSemItens,
  edital,
  fonteFalsa,
  municipioMercado,
  prepararDownload,
  renderizar,
  simularDialogo,
} from '../testes/apoio';
import {Detalhe} from './Detalhe';

afterEach(cleanup);

const ID = 'pncp~13127340000120-1-000036/2025';
// A lista navega com o id codificado num segmento só (%2F no lugar da barra).
// `consulta` leva os filtros da lista e a aba (`?aba=precos`); `id` troca o edital pedido.
const abrirFonte = (parcial: Partial<Fonte>, consulta = '', id = ID) =>
  renderizar(<Detalhe />, {
    fonte: fonteFalsa(parcial),
    endereco: `/edital/${encodeURIComponent(id)}${consulta}`,
    padrao: '/edital/:id',
  });
const abrir = (obter: Fonte['obter'], consulta = '') => abrirFonte({obter}, consulta);

// O objeto é o título da página (e aparece de novo na aba Análise): o título diz que carregou.
const ORGAO = 'SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO';
const OBJETO = 'Execução de rede de esgoto no bairro Centro';
const tituloVisivel = () => screen.getByRole('heading', {level: 1, name: OBJETO});
const titulo = () => screen.findByRole('heading', {level: 1, name: OBJETO});
const linkEditais = () => screen.getByRole('link', {name: 'Editais'}).getAttribute('href');
// As abas são botões; a aberta leva `aria-current`.
const abaAberta = (rotulo: string) => screen.getByRole('button', {name: rotulo, current: true});
const PRECOS = '?aba=precos';

const valorDe = (rotulo: string) =>
  screen.getByText(rotulo, {selector: 'dt'}).nextElementSibling?.textContent;

// Fonte que grava e devolve a triagem pedida.
const ecoar = () =>
  vi.fn<Fonte['triar']>(async (_id, estado, motivo) => ({
    estado,
    motivo: motivo ?? null,
    alterado_por: 'ana',
    alterado_em: '2026-11-28T10:15:00-03:00',
  }));

// Detalhe de um edital já em "Não vamos", com o motivo dado.
const abrirDescartado = (motivo: string | null, triar: Fonte['triar']) => {
  const descartado = edital({
    triagem: {
      estado: 'nao_vamos',
      motivo,
      alterado_por: 'ana',
      alterado_em: '2026-11-28T10:00:00-03:00',
    },
  });
  abrirFonte({obter: async () => descartado, triar});
};

const valorDoMotivo = async () =>
  ((await screen.findByLabelText('Motivo (opcional)')) as HTMLTextAreaElement).value;

describe('Detalhe', () => {
  it('detalhe_com_barra_no_id_abre', async () => {
    const obter = vi.fn(async () => edital());
    abrir(obter, '?linha=redes&uf=SP');

    expect(await titulo()).toBeTruthy();
    expect(obter).toHaveBeenCalledWith(ID);
    // O órgão fecha a trilha e segue nos dados do edital.
    expect(within(screen.getByRole('navigation', {name: 'Caminho'})).getByText(ORGAO)).toBeTruthy();
    expect(valorDe('Órgão')).toBe(ORGAO);
    expect(valorDe('CNPJ do órgão')).toBe('13.127.340/0001-20');
    expect(valorDe('Município/UF')).toBe('Holambra/SP');
    expect(valorDe('Modalidade')).toBe('Concorrência - Eletrônica');
    expect(valorDe('Fonte')).toBe('PNCP');
    expect(valorDe('Identificador na fonte')).toBe('13127340000120-1-000036/2025');
    expect(valorDe('Situação')).toBe('Divulgada no PNCP');
    expect(valorDe('Valor estimado')).toBe('R$ 845 mil');
    expect(valorDe('Publicação')).toBe('20/11/2026 10:16');
    expect(valorDe('Abertura das propostas')).toBe('21/11/2026 08:00');
    expect(valorDe('Encerramento das propostas')).toBe('10/12/2026 08:00');
    expect(screen.getByText('Redes')).toBeTruthy();

    const origem = screen.getByRole('link', {
      name: /Abrir no sistema de origem/,
    });
    expect(origem.getAttribute('href')).toBe('https://compras.exemplo.gov.br/edital/36');
    expect(origem.getAttribute('target')).toBe('_blank');
    expect(origem.getAttribute('rel')).toContain('noopener');

    expect(screen.getByRole('heading', {level: 2, name: 'Aderência à FR'})).toBeTruthy();
    // "Editais", na trilha, leva os filtros de volta para a lista.
    expect(linkEditais()).toBe('/editais?linha=redes&uf=SP');
  });

  it('detalhe_campos_nulos_mostram_traco', async () => {
    abrir(async () =>
      edital({
        uf: null,
        municipio: null,
        valor_estimado: null,
        data_abertura_proposta: null,
        data_encerramento_proposta: null,
        link_origem: null,
        linhas: [],
      }),
    );

    await titulo();
    expect(valorDe('Município/UF')).toBe('—');
    expect(valorDe('Valor estimado')).toBe('—');
    expect(valorDe('Abertura das propostas')).toBe('—');
    expect(valorDe('Encerramento das propostas')).toBe('—');
    // Sem linha de serviço, o cabeçalho não mostra token nenhum.
    expect(screen.queryByText('Redes')).toBeNull();
    // Sem link (a API já manda o de reserva): o front não monta um por conta própria.
    expect(screen.queryByRole('link', {name: /Abrir no/})).toBeNull();
    expect(linkEditais()).toBe('/editais');
  });

  it('detalhe_valor_e_municipio_tirados_do_edital', async () => {
    abrir(async () =>
      edital({uf: 'PR', municipio: 'Curitiba', municipio_do_edital: true, valor_do_edital: true}),
    );

    await titulo();
    expect(valorDe('Município/UF')).toBe('Curitiba/PR (lido pela IA no edital, a conferir)');
    expect(valorDe('Valor estimado')).toBe('R$ 845 mil (lido pela IA no edital, a conferir)');
  });

  it('detalhe_orcamento_sigiloso', async () => {
    abrir(async () => edital({valor_estimado: null, orcamento_sigiloso: true}));

    await titulo();
    expect(valorDe('Valor estimado')).toBe('sigiloso');
  });

  it('detalhe_propostas_da_licitacao_so_com_dados', async () => {
    const proposta = {
      lote: '1',
      posicao: 1,
      proponente: 'CONSTRUTORA MOGNO LTDA',
      cnpj: null,
      valor: '1645353.68',
      situacao: 'vencedora' as const,
      valor_estimado: '1925516.30',
      estimado_do_processo: false,
      desconto: '0.1455',
    };
    abrir(async () => edital({proponentes: [proposta]}), PRECOS);
    expect(await screen.findByRole('heading', {name: 'Propostas desta licitação'})).toBeTruthy();
    expect(screen.getByText('CONSTRUTORA MOGNO LTDA')).toBeTruthy();
    cleanup();

    abrir(async () => edital(), PRECOS);
    await titulo();
    expect(abaAberta('Preços e concorrência')).toBeTruthy();
    expect(screen.queryByRole('heading', {name: 'Propostas desta licitação'})).toBeNull();
  });

  it.each(['', '   ', 'javascript:alert(1)', 'www.compras.gov.br/36'])(
    'link %j (vazio ou sem http) não vira botão: o front não monta link por conta própria',
    async link => {
      abrir(async () => edital({link_origem: link}));
      await titulo();
      expect(screen.queryByRole('link', {name: /Abrir no/})).toBeNull();
    },
  );

  it('detalhe_sanepar_com_barra_no_id_abre', async () => {
    const obter = vi.fn(async () =>
      edital({
        fonte: 'sanepar',
        id_publico: 'sanepar~OE-345/26',
        link_origem: 'https://www.sanepar.com.br/licitacao/detalhe/345/26',
      }),
    );
    abrirFonte({obter}, '', 'sanepar~OE-345/26');

    expect(await titulo()).toBeTruthy();
    expect(obter).toHaveBeenCalledWith('sanepar~OE-345/26');
    expect(valorDe('Fonte')).toBe('Sanepar');
    expect(valorDe('Identificador na fonte')).toBe('OE-345/26');
    expect(
      screen.getByRole('link', {name: /Abrir no sistema de origem/}).getAttribute('href'),
    ).toBe('https://www.sanepar.com.br/licitacao/detalhe/345/26');
  });

  it('detalhe_inexistente_mostra_nao_encontrado', async () => {
    abrir(async () => null);
    expect(await screen.findByText('Edital não encontrado')).toBeTruthy();
    // Sem edital, a trilha continua levando de volta à lista.
    expect(linkEditais()).toBe('/editais');
    expect(screen.queryByRole('heading', {level: 1})).toBeNull();
    expect(screen.queryByRole('button', {name: 'Análise'})).toBeNull();
  });

  it('erro ao carregar oferece tentar de novo, que repete a chamada', async () => {
    const obter = vi
      .fn()
      .mockRejectedValueOnce(new Error('A API respondeu 500'))
      .mockResolvedValueOnce(edital());
    abrir(obter);
    expect(await screen.findByText('Não foi possível carregar o edital')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', {name: 'Tentar de novo'}));

    expect(await titulo()).toBeTruthy();
    expect(obter).toHaveBeenCalledTimes(2);
    expect(obter).toHaveBeenLastCalledWith(ID);
    // O título visível some (a região viva do Astryx pode guardar o anúncio).
    expect(
      screen.queryByRole('heading', {
        name: 'Não foi possível carregar o edital',
      }),
    ).toBeNull();
  });

  it('mostra o esqueleto enquanto carrega', () => {
    abrir(() => new Promise(() => {}));
    expect(screen.getByRole('status', {name: 'Carregando edital'})).toBeTruthy();
  });

  it('detalhe_triagem_e_motivo_so_em_nao_vamos', async () => {
    abrir(async () => edital());
    expect(await screen.findByRole('heading', {level: 2, name: 'Triagem'})).toBeTruthy();
    expect(screen.getByRole('group', {name: 'Triagem'})).toBeTruthy();
    expect(screen.queryByLabelText('Motivo (opcional)')).toBeNull();
    cleanup();

    const triar = ecoar();
    abrirDescartado(null, triar);
    const campo = await screen.findByLabelText('Motivo (opcional)');
    expect(campo.getAttribute('maxlength')).toBe('200');
    fireEvent.change(campo, {target: {value: '  Fora da capacidade '}});
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Salvar motivo'})));
    expect(triar).toHaveBeenCalledWith(ID, 'nao_vamos', 'Fora da capacidade');
    // O motivo gravado aparece no lugar.
    expect(await screen.findByText('Motivo: Fora da capacidade')).toBeTruthy();
  });

  it('detalhe_motivo_nao_volta_velho_depois_de_sair_de_nao_vamos', async () => {
    abrirDescartado('Prazo curto', ecoar());
    expect(await valorDoMotivo()).toBe('Prazo curto');
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Avaliando'})));
    expect(screen.queryByLabelText('Motivo (opcional)')).toBeNull();
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Não vamos'})));
    // O toque grava "Não vamos" sem motivo: o campo começa vazio, não com o texto de antes.
    expect(await valorDoMotivo()).toBe('');
    expect(screen.queryByText('Motivo: Prazo curto')).toBeNull();
  });

  it('detalhe_motivo_que_falha_avisa', async () => {
    abrirDescartado('Prazo curto', async () => {
      throw new Error('rede');
    });
    expect(await valorDoMotivo()).toBe('Prazo curto');
    await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Salvar motivo'})));
    // O Astryx mantém o texto do aviso também no tooltip do campo.
    expect(
      (await screen.findAllByText('Não foi possível salvar o motivo. Tente de novo.')).length,
    ).toBeGreaterThan(0);
    // Voltou ao que estava gravado.
    expect(screen.getByText('Motivo: Prazo curto')).toBeTruthy();
  });
});

const analise = (parcial: Partial<Analise> = {}): Analise => ({
  ...analiseSemItens(ID),
  itens: [
    {
      campo: 'capital_social_minimo',
      situacao: 'atende',
      exigido: 'R$ 100.000,00',
      perfil: 'R$ 500.000,00',
      motivo: 'perfil ≥ exigido',
      trecho: 'capital social mínimo de R$ 100.000,00',
      documento: 'Edital',
      pagina: 12,
      verificacao: 'confirmada',
      medido: true,
    },
    {
      campo: 'atestados',
      situacao: 'verificar',
      exigido: 'rede de esgoto (500 m)',
      perfil: 'nenhum atestado do perfil casa',
      motivo: 'casamento por termo é aproximado: confira',
      trecho: null,
      documento: null,
      pagina: null,
      verificacao: '',
      medido: true,
    },
  ],
  riscos: [],
  prazos_processo: [],
  documentos: [
    {
      titulo: 'Edital',
      url: 'https://pncp.gov.br/pncp-api/v1/arquivo/1',
      paginas: 40,
      paginas_total: null,
      status: 'extraido',
      baixado: true,
      zip_sem_edital: false,
    },
    {
      titulo: 'Projeto',
      url: 'https://pncp.gov.br/pncp-api/v1/arquivo/2',
      paginas: null,
      paginas_total: null,
      status: 'sem_texto',
      baixado: true,
      zip_sem_edital: false,
    },
  ],
  ...parcial,
});

describe('Detalhe: aderência (análise por IA)', () => {
  const abrirCom = (analiseFn: Fonte['analise']) =>
    abrirFonte({obter: async () => edital(), analise: analiseFn});

  it('sem análise diz que ainda não foi analisado', async () => {
    const pedir = vi.fn(async () => null);
    abrirCom(pedir);
    expect(await screen.findByText(/Este edital ainda não foi analisado/)).toBeTruthy();
    expect(pedir).toHaveBeenCalledWith(ID);
  });

  it('com análise mostra veredito, exigências com trecho e página, e documentos', async () => {
    abrirCom(async () => analise());
    expect(await screen.findByText('Verificar antes de participar')).toBeTruthy();
    expect(screen.getByText('Capital social mínimo')).toBeTruthy();
    expect(screen.getByText('Atende')).toBeTruthy();
    expect(screen.getByText('Exigido: R$ 100.000,00')).toBeTruthy();
    expect(
      screen.getByText('“capital social mínimo de R$ 100.000,00” (Edital, página 12)'),
    ).toBeTruthy();
    expect(screen.getByText('Atestado técnico')).toBeTruthy();
    expect(screen.getByText('Verificar')).toBeTruthy();
    const doc = screen.getByRole('link', {name: 'Edital (40 páginas)'});
    expect(doc.getAttribute('href')).toBe('https://pncp.gov.br/pncp-api/v1/arquivo/1');
    expect(doc.getAttribute('target')).toBe('_blank');
    expect(screen.getByText('sem texto (PDF escaneado)')).toBeTruthy();
    expect(
      screen.getByText(/Analisado em 27\/11\/2026 09:05 por amazon.nova-lite-v1:0/),
    ).toBeTruthy();
  });

  it('selo da verificação cruzada: conferido, divergência e nada sem verificação', async () => {
    const [capital, atestado] = analise().itens;
    abrirCom(async () =>
      analise({
        itens: [
          capital,
          {...capital, campo: 'consorcio', situacao: 'verificar', verificacao: 'divergente'},
          atestado,
        ],
      }),
    );
    expect(await screen.findByText('Conferido por um 2º modelo')).toBeTruthy();
    expect(screen.getByText('Divergência entre modelos — verificar')).toBeTruthy();
    expect(screen.getAllByText(/2º modelo|entre modelos/)).toHaveLength(2);
  });

  it('documento não lido mostra o motivo real: parcial, sem extração, download e ZIP', async () => {
    const [edital] = analise().documentos;
    const doc = (titulo: string, mudanca: Partial<typeof edital>) => ({...edital, titulo, ...mudanca});
    abrirCom(async () =>
      analise({
        incompleta: true,
        documentos: [
          doc('Parte 2', {status: 'parcial', paginas: 300, paginas_total: 835}),
          doc('Parte 3', {status: 'falha', paginas: null}),
          doc('Aviso', {status: 'falha', paginas: null, baixado: false}),
          doc('Anexos', {status: 'nao_pdf', paginas: null, zip_sem_edital: true}),
        ],
      }),
    );
    expect(await screen.findByText('texto extraído em parte: 300 de 835 páginas')).toBeTruthy();
    expect(screen.getByRole('link', {name: 'Parte 2 (835 páginas)'})).toBeTruthy();
    expect(screen.getByText('baixado, mas o texto não foi extraído')).toBeTruthy();
    expect(screen.getByText('falhou ao baixar')).toBeTruthy();
    expect(screen.getByText('ZIP sem edital, termo de referência ou habilitação')).toBeTruthy();
    expect(screen.getByText(/Análise incompleta/)).toBeTruthy();
  });

  it('veredito inapto e análise incompleta aparecem no aviso', async () => {
    abrirCom(async () =>
      analise({
        veredito: 'inapto',
        incompleta: true,
        documentos_lidos: 1,
        documentos_disponiveis: 2,
        itens: [],
      }),
    );
    expect(await screen.findByText('Não atende ao perfil da FR')).toBeTruthy();
    expect(screen.getByText(/Análise incompleta/)).toBeTruthy();
    expect(screen.getByText(/Lidos 1 de 2 documentos./)).toBeTruthy();
    expect(screen.getByText(/A IA não achou exigência/)).toBeTruthy();
  });

  it.each([
    [true, 2, 2, /parte do texto não foi analisada\.$/],
    [true, null, null, /algum documento não pôde ser lido\.$/],
    [false, 1, 1, /extraído do edital por IA\.$/],
  ])(
    'aviso com incompleta=%s e %s de %s documentos lidos',
    async (incompleta, lidos, disponiveis, fim) => {
      abrirCom(async () =>
        analise({
          incompleta,
          documentos_lidos: lidos,
          documentos_disponiveis: disponiveis,
        }),
      );
      expect(await screen.findByText(fim)).toBeTruthy();
      expect(screen.queryByText(/Lidos \d+ de/)).toBeNull();
    },
  );

  it('campo desconhecido aparece com o nome da API', async () => {
    const [item] = analise().itens;
    abrirCom(async () => analise({veredito: 'apto', itens: [{...item, campo: 'campo_novo'}]}));
    expect(await screen.findByText('Atende ao perfil da FR')).toBeTruthy();
    expect(screen.getByText('campo_novo')).toBeTruthy();
  });

  it('itens de habilitação novos entram na lista de exigências com nome legível', async () => {
    const [item] = analise().itens;
    abrirCom(async () =>
      analise({
        itens: [
          {...item, campo: 'indice_eg', situacao: 'nao_atende', exigido: 'EG ≤ 0.5'},
          {...item, campo: 'subcontratacao', exigido: 'até 30%'},
          {...item, campo: 'qualificacao_pessoal', exigido: 'registro_crea'},
        ],
      }),
    );
    expect(await screen.findByText('Endividamento geral (EG)')).toBeTruthy();
    expect(screen.getByText('Exigido: EG ≤ 0.5')).toBeTruthy();
    expect(screen.getByText('Não atende')).toBeTruthy();
    expect(screen.getByText('Subcontratação')).toBeTruthy();
    expect(screen.getByText('Qualificação do profissional')).toBeTruthy();
  });

  it('seção Riscos e pagamento mostra prazos e condições com trecho e página', async () => {
    const local = {documento: 'Minuta do contrato', pagina: 3};
    const risco = {
      tipo: '',
      numero: null,
      unidade: '',
      conflito: false,
      numero_a_conferir: false,
      medido: true,
    };
    const prazo = {
      data: null,
      hora: null,
      data_hora: null,
      data_fim: null,
      dias_antes: null,
      medido: true,
    };
    abrirCom(async () =>
      analise({
        riscos: [
          {
            ...risco,
            ...local,
            campo: 'penalidade',
            tipo: 'multa',
            texto: 'multa por dia de atraso: 0,5%',
            trecho: 'Multa de 0,5% por dia de atraso',
          },
          {
            ...risco,
            ...local,
            campo: 'pagamento',
            texto: 'medição mensal; prazo de 30 dias',
            trecho: 'pagamento em até 30 dias após a medição',
          },
          {
            ...risco,
            campo: 'bdi_referencia',
            texto: 'BDI de referência',
            numero_a_conferir: true,
            trecho: 'BDI de 24,18%',
            documento: null,
            pagina: null,
          },
        ],
        prazos_processo: [
          {
            ...prazo,
            tipo: 'sessao',
            data: '2026-12-10',
            hora: '09:30',
            data_hora: '2026-12-10T09:30:00-03:00',
            dias_uteis: false,
            trecho: 'A sessão pública será aberta às 09h30 do dia 10/12/2026',
            documento: 'Edital',
            pagina: 2,
          },
          {
            ...prazo,
            tipo: 'impugnacao',
            dias_antes: 3,
            dias_uteis: true,
            trecho: 'até 3 (três) dias úteis antes da data de abertura',
            documento: 'Edital',
            pagina: 4,
          },
        ],
      }),
    );
    expect(await screen.findByRole('heading', {name: 'Riscos e pagamento'})).toBeTruthy();
    expect(screen.getByText(/Informativo: não muda o veredito/)).toBeTruthy();
    // Os prazos lidos aparecem na análise e, ao lado, na lista de prazos do edital.
    expect(screen.getAllByText('Sessão pública')).toHaveLength(2);
    expect(screen.getAllByText('10/12/2026 às 09:30')).toHaveLength(2);
    expect(valorDe('Sessão pública')).toBe('10/12/2026 às 09:30');
    expect(screen.getByText('Limite para impugnação')).toBeTruthy();
    expect(screen.getAllByText('até 3 dias úteis antes da abertura')).toHaveLength(2);
    expect(valorDe('Impugnação')).toBe('até 3 dias úteis antes da abertura');
    // Pagamento vem antes de penalidade, qualquer que seja a ordem da API.
    const grupos = screen.getAllByText(/^(Pagamento|Penalidade|BDI do orçamento do órgão)$/);
    expect(grupos.map(g => g.textContent)).toEqual([
      'Pagamento',
      'BDI do orçamento do órgão',
      'Penalidade',
    ]);
    expect(screen.getByText('medição mensal; prazo de 30 dias')).toBeTruthy();
    expect(
      screen.getByText('“pagamento em até 30 dias após a medição” (Minuta do contrato, página 3)'),
    ).toBeTruthy();
    expect(screen.getByText('“BDI de 24,18%”')).toBeTruthy();
    expect(screen.getByText('Conferir')).toBeTruthy();
    expect(screen.getByText(/O número que a IA citou não está no trecho/)).toBeTruthy();
    // O veredito continua o da análise: a ficha é só leitura.
    expect(screen.getByText('Verificar antes de participar')).toBeTruthy();
  });

  it('seção Riscos e pagamento vazia diz que nada foi achado', async () => {
    abrirCom(async () => analise());
    expect(await screen.findByRole('heading', {name: 'Riscos e pagamento'})).toBeTruthy();
    expect(screen.getByText(/A IA não achou prazos do processo/)).toBeTruthy();
  });

  it('campos sem acerto medido ficam recolhidos em "Lido pela IA, ainda não conferido"', async () => {
    const [medido, outro] = analise().itens;
    abrirCom(async () =>
      analise({
        itens: [medido, {...outro, campo: 'subcontratacao', situacao: 'atende', medido: false}],
        riscos: [
          {
            campo: 'pagamento',
            tipo: '',
            texto: 'medição mensal; prazo de 30 dias',
            numero: '30',
            unidade: 'dias',
            conflito: false,
            numero_a_conferir: false,
            trecho: 'pagamento em até 30 dias',
            documento: null,
            pagina: null,
            medido: false,
          },
        ],
      }),
    );
    expect(
      await screen.findByRole('heading', {name: 'Lido pela IA, ainda não conferido (pode ter erros)'}),
    ).toBeTruthy();
    // O medido continua como dado firme; o não medido nunca aparece com "Atende".
    expect(screen.getByText('Capital social mínimo')).toBeTruthy();
    expect(screen.getAllByText('Atende')).toHaveLength(1);
    // Riscos e pagamento sem nada conferido aponta para a seção recolhida.
    expect(screen.getByText(/Nenhum item conferido ainda/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: /2 itens a conferir/}));
    expect(await screen.findByText('Subcontratação')).toBeTruthy();
    expect(screen.getByText('Leitura da IA: atende')).toBeTruthy();
    expect(screen.getByText('medição mensal; prazo de 30 dias')).toBeTruthy();
    expect(screen.getAllByText('A conferir')).toHaveLength(2);
  });

  it('sem análise a seção Riscos e pagamento não aparece', async () => {
    abrirCom(async () => null);
    expect(await screen.findByText(/Este edital ainda não foi analisado/)).toBeTruthy();
    expect(screen.queryByRole('heading', {name: 'Riscos e pagamento'})).toBeNull();
  });

  it('erro na análise não derruba o edital e oferece tentar de novo', async () => {
    const pedir = vi
      .fn<Fonte['analise']>()
      .mockRejectedValueOnce(new Error('A API respondeu 500'))
      .mockResolvedValueOnce(null);
    abrirCom(pedir);
    expect(await screen.findByText('Não foi possível carregar a análise')).toBeTruthy();
    expect(tituloVisivel()).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Tentar de novo'}));
    expect(await screen.findByText(/Este edital ainda não foi analisado/)).toBeTruthy();
    expect(pedir).toHaveBeenCalledTimes(2);
  });
});

const historico = (parcial: Partial<Historico> = {}): Historico => ({
  orgao_cnpj: '13127340000120',
  orgao_nome: 'SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO',
  contagens: {
    homologada: 7,
    parcial: 1,
    fracassada: 2,
    deserta: 1,
    em_andamento: 1,
  },
  total: 12,
  ultimas: [
    {
      id_publico: 'pncp~13127340000120-1-000010/2025',
      objeto: 'Rede de água no bairro Norte',
      data: '2026-05-10T08:00:00',
      situacao: 'homologada',
      valor_estimado: '2000000',
      valor_homologado: '1520000',
      desconto: '0.24',
      parcial: false,
      vencedor_nome: 'Construtora X',
      vencedor_porte: 'ME',
      origem: 'PNCP',
    },
    {
      id_publico: 'pncp~13127340000120-1-000011/2025',
      objeto: 'Ligações prediais de esgoto',
      data: null,
      situacao: 'parcial',
      valor_estimado: '500000',
      valor_homologado: null,
      desconto: null,
      parcial: true,
      vencedor_nome: null,
      vencedor_porte: null,
      origem: 'PNCP',
    },
  ],
  vencedores: [
    {
      nome: 'Construtora X',
      porte: 'ME',
      vitorias: 3,
      desconto_mediano: '0.2415',
      descontos: 3,
    },
    {nome: 'Y Engenharia', porte: null, vitorias: 1, desconto_mediano: null, descontos: 1},
  ],
  reguas: [
    {
      linha: 'redes',
      uf: 'SP',
      faixa: '1m_a_5m',
      casos: 14,
      p25: '0.18',
      mediana: '0.24',
      p75: '0.31',
      poucos_casos: false,
    },
  ],
  regime: 'lei_14133',
  limite_inexequivel: '0.75',
  concorrencia: null,
  ...parcial,
});

const regua = (parcial: Partial<Historico['reguas'][number]>) => ({
  linha: 'perdas',
  uf: null,
  faixa: null,
  casos: 0,
  p25: null,
  mediana: null,
  p75: null,
  poucos_casos: true,
  ...parcial,
});

describe('Detalhe: histórico do órgão', () => {
  // O histórico fica na aba "Preços e concorrência".
  const abrirCom = (historicoFn: Fonte['historico']) =>
    abrirFonte({obter: async () => edital(), historico: historicoFn}, PRECOS);

  it('com histórico mostra contagens, quem vence, últimas, régua e limite', async () => {
    const pedir = vi.fn(async () => historico());
    abrirCom(pedir);
    expect(
      await screen.findByText(
        '12 licitações · 7 homologadas · 3 fracassadas ou desertas · 2 em andamento',
      ),
    ).toBeTruthy();
    expect(pedir).toHaveBeenCalledWith(ID);
    expect(screen.getByRole('heading', {level: 2, name: 'Histórico do órgão'})).toBeTruthy();
    expect(screen.getByRole('heading', {level: 3, name: 'Quem vence'})).toBeTruthy();
    expect(screen.getByText('ME · 3 vitórias · desconto mediano 24% (3 casos)')).toBeTruthy();
    expect(screen.getByText('Y Engenharia')).toBeTruthy();
    expect(screen.getByText('1 vitória')).toBeTruthy();
    expect(screen.getByText('Rede de água no bairro Norte')).toBeTruthy();
    expect(
      screen.getByText('10/05/2026 · estimado R$ 2,00 mi · homologado R$ 1,52 mi · desconto 24%'),
    ).toBeTruthy();
    expect(screen.getByText('Vencedor: Construtora X (ME)')).toBeTruthy();
    // Sem data, homologado nem desconto: só o que veio, sem pares de travessão.
    expect(screen.getByText('estimado R$ 500 mil')).toBeTruthy();
    expect(screen.getByText('parcial')).toBeTruthy();
    expect(
      screen.getByText(
        'Faixa de referência do desconto dos vencedores (Redes, SP, R$ 1–5 mi): ' +
          '18% a 31% (mediana 24%), 14 casos',
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        'É o que os vencedores deram em licitações parecidas, não o preço que ganha.',
      ),
    ).toBeTruthy();
    expect(screen.queryByText('poucos casos')).toBeNull();
    expect(
      screen.getByText(
        'Lei 14.133 art. 59 §4º: em obras e serviços de engenharia, propostas abaixo de 75% do ' +
          'estimado serão consideradas inexequíveis (presunção relativa, segundo o TCU).',
      ),
    ).toBeTruthy();
  });

  it('poucos casos é marcado, a régua de todas as UFs vem junto e o limite de estatal', async () => {
    abrirCom(async () =>
      historico({
        reguas: [
          regua({
            uf: 'PR',
            faixa: 'acima_5m',
            casos: 3,
            p25: '0.1',
            mediana: '0.12',
            p75: '0.2',
          }),
          regua({}),
        ],
        regime: 'lei_13303',
        limite_inexequivel: '0.70',
      }),
    );
    expect(
      await screen.findByText(
        'Faixa de referência do desconto dos vencedores (Perdas, PR, acima de R$ 5 mi): ' +
          '10% a 20% (mediana 12%), 3 casos',
      ),
    ).toBeTruthy();
    expect(screen.getAllByText('poucos casos')).toHaveLength(1);
    expect(
      screen.getByText(
        'Faixa de referência do desconto dos vencedores ' +
          '(Perdas, todas as UFs, qualquer valor): nenhum caso',
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(/^Estatal: Lei 13\.303 art\. 56 §3º: em obras e serviços de engenharia, 70% do menor valor/),
    ).toBeTruthy();
  });

  it('fracassada mostra só data e estimado; régua sem quartis não mostra "— a —"', async () => {
    const [primeira] = historico().ultimas;
    abrirCom(async () =>
      historico({
        ultimas: [
          {
            ...primeira,
            situacao: 'fracassada',
            data: '2026-05-20T08:00:00',
            valor_estimado: '450000',
            valor_homologado: null,
            desconto: null,
            vencedor_nome: null,
            vencedor_porte: null,
          },
        ],
        reguas: [regua({casos: 6, poucos_casos: false})],
      }),
    );
    expect(await screen.findByText('20/05/2026 · estimado R$ 450 mil')).toBeTruthy();
    expect(screen.getByText('fracassada')).toBeTruthy();
    expect(
      screen.getByText(
        'Faixa de referência do desconto dos vencedores ' +
          '(Perdas, todas as UFs, qualquer valor): 6 casos, sem desconto calculável',
      ),
    ).toBeTruthy();
    expect(screen.queryByText(/— a —/)).toBeNull();
  });

  it('contratação vinda do TCE-PE (Compesa) diz a fonte; a do PNCP não', async () => {
    const [primeira] = historico().ultimas;
    const tcepe = {...primeira, id_publico: 'tce_pe~60120073', objeto: 'Adutora do Agreste'};
    abrirCom(async () => historico({ultimas: [primeira, {...tcepe, origem: 'TCE-PE'}]}));
    expect(await screen.findByText('Adutora do Agreste')).toBeTruthy();
    expect(screen.getAllByText('Fonte: TCE-PE (dados abertos)')).toHaveLength(1);
    expect(screen.queryByText(/Fonte: PNCP/)).toBeNull();
  });

  it('com contagens mas sem últimas nem vencedores, mostra as contagens sem listas vazias', async () => {
    abrirCom(async () => historico({ultimas: [], vencedores: []}));
    expect(
      await screen.findByText(
        '12 licitações · 7 homologadas · 3 fracassadas ou desertas · 2 em andamento',
      ),
    ).toBeTruthy();
    expect(screen.queryByRole('heading', {name: 'Quem vence'})).toBeNull();
    expect(screen.queryByRole('heading', {name: 'Últimas contratações'})).toBeNull();
    expect(screen.getByText(/^Lei 14.133 art. 59 §4º: em obras/)).toBeTruthy();
  });

  it('o dossiê de concorrência aparece dentro do histórico', async () => {
    abrirCom(async () =>
      historico({
        concorrencia: {
          linhas: ['redes'],
          uf: 'SP',
          valor_minimo: null,
          valor_maximo: null,
          amostras: 0,
          pessoas_fisicas: 0,
          poucas_amostras: true,
          concorrentes: [],
          incumbente: null,
          concentracao: {
            amostras: 0,
            pessoas_fisicas: 0,
            maiores: [],
            maior_participacao: null,
            hhi: null,
            poucas_amostras: true,
          },
        },
      }),
    );
    expect(
      await screen.findByRole('heading', {level: 3, name: 'Concorrentes prováveis'}),
    ).toBeTruthy();
    expect(screen.getByText('Nenhuma empresa venceu no recorte.')).toBeTruthy();
  });

  it('mais de um vencedor "Pessoa física" aparece sem chave repetida', async () => {
    const erro = vi.spyOn(console, 'error').mockImplementation(() => {});
    abrirCom(async () =>
      historico({
        vencedores: [
          {nome: 'Pessoa física', porte: null, vitorias: 1, desconto_mediano: null, descontos: 1},
          {nome: 'Pessoa física', porte: null, vitorias: 1, desconto_mediano: null, descontos: 0},
        ],
      }),
    );
    // Sem mediana (menos de 3 descontos): só as vitórias.
    expect(await screen.findAllByText('1 vitória')).toHaveLength(2);
    expect(screen.getAllByText('Pessoa física')).toHaveLength(2);
    const chaves = erro.mock.calls.filter(chamada => String(chamada[0]).includes('same key'));
    erro.mockRestore();
    expect(chaves).toEqual([]);
  });

  it('órgão sem contratações mostra a frase de vazio', async () => {
    abrirCom(async () =>
      historico({
        contagens: {},
        total: 0,
        ultimas: [],
        vencedores: [],
        reguas: [],
      }),
    );
    expect(await screen.findByText('Sem histórico deste órgão no recorte.')).toBeTruthy();
    expect(screen.queryByText('Quem vence')).toBeNull();
  });

  it('erro no histórico não derruba o edital e oferece tentar de novo', async () => {
    const pedir = vi
      .fn<Fonte['historico']>()
      .mockRejectedValueOnce(new Error('A API respondeu 500'))
      .mockResolvedValueOnce(historico());
    abrirCom(pedir);
    expect(await screen.findByText('Não foi possível carregar o histórico')).toBeTruthy();
    expect(tituloVisivel()).toBeTruthy();
    expect(screen.getByRole('heading', {level: 2, name: 'Dados do edital'})).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Tentar de novo'}));
    expect(await screen.findByText(/^12 licitações/)).toBeTruthy();
    expect(pedir).toHaveBeenCalledTimes(2);
  });
});

const referencia = (parcial: Partial<ReferenciaPreco> = {}): ReferenciaPreco => ({
  servico: 'rede_agua',
  rotulo: 'Rede de água',
  linha: 'redes',
  material: 'pvc',
  dn: 150,
  escopo: 'completo',
  faixa: null,
  unidade: 'm',
  abrangencia: 'uf',
  ufs: ['PE'],
  origens: ['tce_pe'],
  processos_estimado: 14,
  itens_estimado: 37,
  mediana_estimado: '182.40',
  minimo_estimado: '120.00',
  p25_estimado: '160.50',
  p75_estimado: '210.00',
  maximo_estimado: '320.00',
  processos_contratado: 9,
  itens_contratado: 9,
  mediana_contratado: '151.10',
  mediana_estimado_contratados: '190.00',
  desconto_mediano: '0.1700',
  poucos_casos: false,
  data_base_inicio: '2025-05-01',
  data_base_fim: '2025-06-01',
  ...parcial,
});

describe('Detalhe: preços de referência', () => {
  const abrirCom = (
    precos: Fonte['precos'],
    extra: {historico?: Fonte['historico']; valor?: string | null; valorDoEdital?: boolean} = {},
  ) =>
    abrirFonte(
      {
        obter: async () =>
          edital({
            uf: 'PE',
            valor_do_edital: extra.valorDoEdital ?? false,
            ...(extra.valor === undefined ? {} : {valor_estimado: extra.valor}),
          }),
        precos,
        ...(extra.historico ? {historico: extra.historico} : {}),
      },
      PRECOS,
    );
  // Célula com o texto curto à vista e o detalhe no tooltip.
  const comTooltip = (celula: HTMLElement, curto: string, detalhe: string) => {
    expect(within(celula).getByText(curto)).toBeTruthy();
    expect(within(celula).getByText(detalhe)).toBeTruthy();
    expect(celula.textContent).toBe(curto + detalhe);
  };

  it('mostra a tabela por serviço: amostras, quartis, desconto e data-base/fonte', async () => {
    const pedir = vi.fn(async () => ({uf: 'PE', referencias: [referencia()]}));
    abrirCom(pedir);
    expect(
      await screen.findByText('Rede de água · PVC DN 150 · fornecimento e assentamento'),
    ).toBeTruthy();
    expect(pedir).toHaveBeenCalledWith(ID);
    expect(screen.getByRole('heading', {level: 2, name: 'Preços de referência'})).toBeTruthy();
    const tabela = within(screen.getByRole('table'));
    expect(tabela.getAllByRole('columnheader').map(c => c.textContent)).toEqual([
      'Serviço',
      'Un.',
      'Amostras',
      'Mín.',
      'P25',
      'Mediana',
      'P75',
      'Máx.',
      'Desconto por item (TCE-PE)',
      'Data-base e fonte',
    ]);
    const [, linha] = tabela.getAllByRole('row');
    const celulas = within(linha!).getAllByRole('cell');
    expect(celulas.slice(0, 8).map(c => c.textContent)).toEqual([
      'Rede de água · PVC DN 150 · fornecimento e assentamento',
      'm',
      '14',
      '120,00',
      '160,50',
      '182,40',
      '210,00',
      '320,00',
    ]);
    // O detalhe do desconto e a fonte ficam no tooltip, que o Astryx mantém na própria célula.
    comTooltip(
      celulas[8]!,
      '17% · 9 proc.',
      'contratado R$ 151,10 sobre estimado R$ 190,00 dos mesmos itens, 9 processos',
    );
    comTooltip(celulas[9]!, '05/2025–06/2025 · PE', 'preços de 05/2025 a 06/2025, PE (TCE-PE)');
    expect(screen.queryByText(/na UF do edital/)).toBeNull();
    expect(screen.getByText(/^Estimado é o preço do órgão, com BDI, por unidade/)).toBeTruthy();
    expect(screen.queryByText('menos de 3')).toBeNull();
    expect(screen.queryByText(/Com menos de 3 amostras/)).toBeNull();
    expect(screen.queryByText(/Brasil/)).toBeNull();
  });

  it('menos de 3 amostras: selo e aviso; sem contratado, travessão; fora da UF diz de onde', async () => {
    abrirCom(async () => ({
      uf: 'SP',
      referencias: [
        referencia({
          servico: 'escavacao_vala',
          rotulo: 'Escavação mecânica de vala',
          material: null,
          dn: null,
          escopo: null,
          faixa: '1_5_a_3m',
          unidade: 'm3',
          abrangencia: 'outras_ufs',
          ufs: ['MG', 'PE'],
          origens: ['pncp_planilha', 'tce_pe'],
          processos_estimado: 1,
          itens_estimado: 1,
          mediana_estimado: '1234.5',
          minimo_estimado: '1234.5',
          p25_estimado: '1234.5',
          p75_estimado: '1234.5',
          maximo_estimado: '1234.5',
          processos_contratado: 0,
          itens_contratado: 0,
          mediana_contratado: null,
          mediana_estimado_contratados: null,
          desconto_mediano: null,
          poucos_casos: true,
          data_base_inicio: null,
          data_base_fim: null,
        }),
        referencia({
          material: 'ceramico',
          escopo: 'material',
          data_base_inicio: '2025-03-01',
          data_base_fim: '2025-03-20',
        }),
      ],
    }));
    expect(await screen.findByText('Escavação mecânica de vala · 1,5 a 3 m')).toBeTruthy();
    const [, primeira, segunda] = screen.getAllByRole('row');
    const celulas = within(primeira!).getAllByRole('cell');
    expect(celulas[0]!.textContent).toBe('Escavação mecânica de vala · 1,5 a 3 mmenos de 3 amostras');
    expect([1, 2, 5, 8].map(i => celulas[i]!.textContent)).toEqual(['m³', '1', '1.234,50', '—']);
    comTooltip(
      celulas[9]!,
      'sem data-base · MG, PE*',
      'sem data-base, MG, PE (planilhas de editais do PNCP, TCE-PE)',
    );
    // O aviso de fora da UF sai das linhas e vira uma nota só, acima da tabela.
    expect(
      screen.getByText(
        '* 1 serviço sem dados na UF do edital (SP): o preço vem das UFs indicadas.',
      ),
    ).toBeTruthy();
    expect(screen.getAllByText('menos de 3 amostras')).toHaveLength(1);
    expect(screen.getByText(/^Com menos de 3 amostras a referência não basta sozinha/)).toBeTruthy();
    expect(within(segunda!).getByText('Rede de água · cerâmico DN 150 · só o tubo')).toBeTruthy();
    expect(within(segunda!).getByText('03/2025 · PE')).toBeTruthy();
  });

  const LEI_14133 =
    'Lei 14.133 art. 59 §4º: em obras e serviços de engenharia, propostas abaixo de 75% do ' +
    'estimado serão consideradas inexequíveis (presunção relativa, segundo o TCU).';
  const LEI_13303 =
    'Lei 13.303 art. 56 §3º: em obras e serviços de engenharia, 70% do menor valor entre o ' +
    'orçamento e a média das propostas acima de 50% do orçamento — depende das propostas; ' +
    'referência máxima: 70% do estimado = R$ 591.500,00.';
  const PISO_14133 =
    'Piso de inexequibilidade (estimativa): R$ 633.750,00, 75% do estimado de R$ 845.000,00. ' +
    LEI_14133;

  it('corte provável e piso de 75% (presunção relativa) no topo, como estimativa', async () => {
    abrirCom(async () => ({uf: 'PE', referencias: [referencia()]}), {
      historico: async () => historico(),
    });
    // 845 mil × (1 − 24%); a faixa usa o P75 (31%) e o P25 (18%) do desconto.
    expect(
      await screen.findByText(
        'Corte provável (estimativa): R$ 642.200,00, com o desconto mediano do vencedor por ' +
          'contratação de 24% (Redes, SP, R$ 1–5 mi; 14 casos; faixa R$ 583.050,00 a R$ 692.900,00).',
      ),
    ).toBeTruthy();
    expect(screen.getByText(PISO_14133)).toBeTruthy();
    // A faixa desce abaixo do piso (583 mil < 633 mil), o corte não.
    expect(
      screen.getByText(
        'Atenção: parte da faixa do corte fica abaixo do piso; proposta ali exige demonstrar ' +
          'exequibilidade.',
      ),
    ).toBeTruthy();
  });

  it('corte abaixo do piso avisa; régua de outra linha ou com menos de 3 casos não dá corte', async () => {
    const reguaRedes = (casos: number, mediana: string) => ({
      linha: 'redes',
      uf: null,
      faixa: null,
      casos,
      p25: mediana,
      mediana,
      p75: mediana,
      poucos_casos: casos < 5,
    });
    abrirCom(async () => ({uf: 'PE', referencias: []}), {
      historico: async () =>
        historico({reguas: [reguaRedes(3, '0.30'), {...reguaRedes(40, '0.10'), linha: 'perdas'}]}),
    });
    expect(
      await screen.findByText(
        'Atenção: o corte provável fica abaixo do piso; proposta nesse valor exige demonstrar ' +
          'exequibilidade.',
      ),
    ).toBeTruthy();
    expect(screen.getByText(/^Corte provável \(estimativa\): R\$ 591\.500,00/)).toBeTruthy();
    cleanup();

    abrirCom(async () => ({uf: 'PE', referencias: []}), {
      historico: async () => historico({reguas: [reguaRedes(2, '0.30'), {...reguaRedes(40, '0.10'), linha: 'perdas'}]}),
    });
    expect(
      await screen.findByText('Corte provável: poucos casos (2) na linha Redes para estimar.'),
    ).toBeTruthy();
    expect(screen.getByText(PISO_14133)).toBeTruthy();
    expect(screen.queryByText(/^Atenção/)).toBeNull();
  });

  it('estatal (13.303): sem número de piso, só a regra e a referência máxima', async () => {
    abrirCom(async () => ({uf: 'PE', referencias: []}), {
      historico: async () =>
        historico({regime: 'lei_13303', limite_inexequivel: '0.70'}),
    });
    expect(
      await screen.findByText(LEI_13303),
    ).toBeTruthy();
    expect(screen.queryByText(/^Piso de inexequibilidade/)).toBeNull();
    expect(screen.queryByText(/^Atenção/)).toBeNull();
  });

  it('regime não identificado mostra as duas regras, sem aviso de corte', async () => {
    abrirCom(async () => ({uf: 'PE', referencias: []}), {
      historico: async () => historico({regime: 'nao_identificado'}),
    });
    expect(
      await screen.findByText(
        'Regime do órgão não identificado: valem as duas regras abaixo, conforme o órgão.',
      ),
    ).toBeTruthy();
    expect(screen.getByText(PISO_14133)).toBeTruthy();
    expect(screen.getByText(LEI_13303)).toBeTruthy();
    expect(screen.queryByText(/^Atenção/)).toBeNull();
    // A régua do histórico também diz as duas.
    expect(screen.getByText(/^Regime do órgão não identificado\. Administração direta/)).toBeTruthy();
  });

  it('objeto sem como saber diz "se for obra"; fornecimento comum não tem piso', async () => {
    const abrirObjeto = (objeto: string) =>
      abrirFonte(
        {
          obter: async () => edital({objeto, linhas: ['perdas']}),
          historico: async () => historico(),
        },
        PRECOS,
      );
    abrirObjeto('Pesquisa de vazamentos não visíveis');
    expect(
      await screen.findByText(
        /^Se for obra\/serviço de engenharia: piso de inexequibilidade \(estimativa\): R\$ /,
      ),
    ).toBeTruthy();
    cleanup();
    abrirObjeto('Aquisição de hidrômetros');
    expect(
      await screen.findByText(
        'Fornecimento ou serviço comum: a lei não fixa piso percentual de inexequibilidade.',
      ),
    ).toBeTruthy();
    expect(screen.queryByText(/piso de inexequibilidade \(/i)).toBeNull();
  });

  it('sem histórico (carregando ou erro) não mostra piso nem regime', async () => {
    let soltar: (h: Historico) => void = () => undefined;
    abrirCom(async () => ({uf: 'PE', referencias: []}), {
      historico: () => new Promise<Historico>(ok => (soltar = ok)),
    });
    expect(
      await screen.findByText('Corte e piso: aguardando o histórico do órgão.'),
    ).toBeTruthy();
    expect(screen.queryByText(/Lei 14\.133|Lei 13\.303/)).toBeNull();
    await act(async () => soltar(historico({regime: 'lei_13303', limite_inexequivel: '0.70'})));
    expect(await screen.findByText(/referência máxima: 70% do estimado/)).toBeTruthy();
    cleanup();

    abrirCom(async () => ({uf: 'PE', referencias: []}), {
      historico: async () => {
        throw new Error('A API respondeu 500');
      },
    });
    expect(
      await screen.findByText('Sem histórico do órgão: não dá para estimar o corte nem o piso.'),
    ).toBeTruthy();
  });

  it('valor tirado do edital é marcado; sem valor estimado não estima corte nem piso', async () => {
    abrirCom(async () => ({uf: 'PE', referencias: []}), {
      historico: async () => historico(),
      valorDoEdital: true,
    });
    expect(await screen.findByText(/75% do estimado de R\$ 845\.000,00 \(valor lido pela IA no edital, a conferir\)\. Lei 14\.133/)).toBeTruthy();
    cleanup();

    abrirCom(async () => ({uf: 'PE', referencias: [referencia()]}), {
      historico: async () => historico(),
      valor: null,
    });
    expect(
      await screen.findByText(
        'Sem valor estimado no edital: não dá para estimar o corte nem o piso.',
      ),
    ).toBeTruthy();
    expect(screen.queryByText(/^Corte provável/)).toBeNull();
  });

  it.each([
    ['lista vazia', async () => ({uf: 'PE', referencias: []})],
    ['edital sem preços (null)', async () => null],
  ])('%s mostra a frase de vazio, sem rodapé', async (_, precos) => {
    abrirCom(precos);
    expect(
      await screen.findByText('Sem preços de referência para as linhas deste edital.'),
    ).toBeTruthy();
    expect(screen.queryByText(/Estimado é o preço do órgão/)).toBeNull();
  });

  it('erro nos preços não derruba o edital e oferece tentar de novo', async () => {
    const pedir = vi
      .fn<Fonte['precos']>()
      .mockRejectedValueOnce(new Error('A API respondeu 500'))
      .mockResolvedValueOnce({uf: 'PE', referencias: [referencia()]});
    abrirCom(pedir);
    expect(await screen.findByText('Não foi possível carregar os preços')).toBeTruthy();
    expect(tituloVisivel()).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Tentar de novo'}));
    expect(await screen.findByText('182,40')).toBeTruthy();
    expect(pedir).toHaveBeenCalledTimes(2);
  });
});

describe('Detalhe: mercado do município', () => {
  const abrirComMercado = (mercadoDoEdital: Fonte['mercadoDoEdital']) =>
    abrirFonte({obter: async () => edital(), mercadoDoEdital});

  it('mostra os indicadores do município numa linha dos dados do edital', async () => {
    const mercadoDoEdital = vi.fn<Fonte['mercadoDoEdital']>(async () => ({
      municipio: municipioMercado(),
      origem: 'edital',
    }));
    abrirComMercado(mercadoDoEdital);

    expect(
      await screen.findByText(
        'Perdas 49% (SINISA 2023) · 520 l/lig/dia · hidrometração 72% · delegação até 06/2028',
      ),
    ).toBeTruthy();
    expect(screen.getByText('potencial (Radar): 82')).toBeTruthy();
    expect(screen.getByText('Holambra (município do edital)')).toBeTruthy();
    expect(mercadoDoEdital).toHaveBeenCalledWith(ID);
  });

  it('data genérica do prestador e município do órgão aparecem como tal', async () => {
    abrirComMercado(async () => ({
      municipio: municipioMercado({termino_generico: true, potencial: null, hidrometracao: null}),
      origem: 'orgao',
    }));

    expect(
      await screen.findByText(
        'Perdas 49% (SINISA 2023) · 520 l/lig/dia · ' +
          'delegação: data do contrato do prestador (genérica)',
      ),
    ).toBeTruthy();
    expect(screen.getByText('potencial (Radar): dados insuficientes')).toBeTruthy();
    expect(screen.getByText('Holambra (município do órgão)')).toBeTruthy();
  });

  it('sem indicador para o município, a linha não aparece', async () => {
    abrirComMercado(async () => ({municipio: null, origem: null}));

    await titulo();
    expect(screen.queryByText(/^Mercado de /)).toBeNull();
  });
});

describe('Detalhe: pontos contestáveis', () => {
  it('pede os pontos do edital e mostra o bloco sem derrubar a página se falhar', async () => {
    const pedir = vi.fn<Fonte['contestaveis']>().mockRejectedValue(new Error('500'));
    abrirFonte({obter: async () => edital(), contestaveis: pedir}, '?aba=impugnacao');
    expect(
      await screen.findByText('Não foi possível carregar os pontos contestáveis'),
    ).toBeTruthy();
    expect(pedir).toHaveBeenCalledWith(ID);
    expect(screen.getByRole('heading', {level: 2, name: 'Pontos contestáveis'})).toBeTruthy();
    expect(tituloVisivel()).toBeTruthy();
  });
});

describe('Detalhe: cabeçalho, fatos e abas', () => {
  const ROTULOS_DAS_ABAS = ['Análise', 'Preços e concorrência', 'Planilha', 'Impugnação', 'Checklist'];
  const endereco = () => screen.getByRole('status', {name: 'endereço'}).textContent;
  // Fonte que conta o que cada parte da tela pediu.
  const espias = () => ({
    obter: vi.fn<Fonte['obter']>(async () => edital()),
    analise: vi.fn<Fonte['analise']>(async () => null),
    historico: vi.fn<Fonte['historico']>(async () => null),
    precos: vi.fn<Fonte['precos']>(async () => null),
    planilha: vi.fn<Fonte['planilha']>(async () => null),
    contestaveis: vi.fn<Fonte['contestaveis']>(async () => null),
  });
  const abrirEspiando = async (consulta = '') => {
    const fonte = espias();
    abrirFonte(fonte, consulta);
    await titulo();
    return fonte;
  };

  it('o título é o objeto do edital e a trilha volta à lista sem a aba', async () => {
    await abrirEspiando('?linha=redes&aba=precos&uf=SP');
    expect(screen.getByRole('heading', {level: 1}).textContent).toBe(OBJETO);
    expect(linkEditais()).toBe('/editais?linha=redes&uf=SP');
  });

  it('sem `aba` abre em Análise e não pede preços, planilha nem pontos contestáveis', async () => {
    const fonte = await abrirEspiando();
    const abas = within(screen.getByRole('navigation', {name: 'Tabs'}));
    expect(abas.getAllByRole('button')).toHaveLength(ROTULOS_DAS_ABAS.length);
    for (const rotulo of ROTULOS_DAS_ABAS) {
      expect(abas.getByRole('button', {name: rotulo})).toBeTruthy();
    }
    expect(abaAberta('Análise')).toBeTruthy();
    expect(screen.getByRole('heading', {level: 2, name: 'Aderência à FR'})).toBeTruthy();
    expect(screen.getByRole('heading', {level: 2, name: 'Objeto'})).toBeTruthy();
    // A análise e o histórico servem ao topo: carregam sempre, uma vez.
    expect(fonte.analise).toHaveBeenCalledTimes(1);
    expect(fonte.historico).toHaveBeenCalledTimes(1);
    expect(fonte.precos).not.toHaveBeenCalled();
    expect(fonte.planilha).not.toHaveBeenCalled();
    expect(fonte.contestaveis).not.toHaveBeenCalled();
  });

  it('`?aba=planilha` abre a Planilha e só então pede a planilha', async () => {
    const fonte = await abrirEspiando('?aba=planilha');
    expect(abaAberta('Planilha')).toBeTruthy();
    expect(await screen.findByRole('heading', {level: 2, name: 'Planilha do edital'})).toBeTruthy();
    expect(fonte.planilha).toHaveBeenCalledWith(ID);
    expect(fonte.precos).not.toHaveBeenCalled();
    expect(fonte.contestaveis).not.toHaveBeenCalled();
    // O que é da aba Análise sai da tela.
    expect(screen.queryByRole('heading', {level: 2, name: 'Aderência à FR'})).toBeNull();
  });

  it('`aba` desconhecida cai em Análise', async () => {
    const fonte = await abrirEspiando('?aba=xyz');
    expect(abaAberta('Análise')).toBeTruthy();
    expect(screen.getByRole('heading', {level: 2, name: 'Aderência à FR'})).toBeTruthy();
    expect(fonte.planilha).not.toHaveBeenCalled();
  });

  it('trocar de aba vai para a consulta, mantém os filtros e carrega o que a aba pede', async () => {
    const fonte = await abrirEspiando('?uf=SP');
    fireEvent.click(screen.getByRole('button', {name: 'Preços e concorrência'}));
    expect(await screen.findByRole('heading', {level: 2, name: 'Preços de referência'})).toBeTruthy();
    expect(endereco()).toBe(`/edital/${encodeURIComponent(ID)}?uf=SP&aba=precos`);
    expect(fonte.precos).toHaveBeenCalledWith(ID);
    fireEvent.click(screen.getByRole('button', {name: 'Impugnação'}));
    expect(await screen.findByRole('heading', {level: 2, name: 'Pontos contestáveis'})).toBeTruthy();
    expect(fonte.contestaveis).toHaveBeenCalledWith(ID);
    // Voltar à Análise tira a aba da consulta; o histórico não é pedido de novo.
    fireEvent.click(screen.getByRole('button', {name: 'Análise'}));
    expect(await screen.findByRole('heading', {level: 2, name: 'Aderência à FR'})).toBeTruthy();
    expect(endereco()).toBe(`/edital/${encodeURIComponent(ID)}?uf=SP`);
    expect(fonte.historico).toHaveBeenCalledTimes(1);
    expect(fonte.obter).toHaveBeenCalledTimes(1);
  });

  it('"O que mudou" só aparece quando o edital tem mudanças', async () => {
    abrir(async () => edital());
    await titulo();
    expect(screen.queryByRole('heading', {name: 'O que mudou'})).toBeNull();
    cleanup();

    abrir(async () =>
      edital({
        mudancas: [
          {
            momento: '2026-11-10T07:00:00-03:00',
            campo: 'situacao',
            valor_anterior: 'Divulgada no PNCP',
            valor_novo: 'Suspensa',
            tipo_documento: null,
            origem: 'coleta',
            relevante: true,
          },
        ],
      }),
    );
    expect(await screen.findByRole('heading', {level: 2, name: 'O que mudou'})).toBeTruthy();
    expect(screen.getByText('Situação: Divulgada no PNCP → Suspensa')).toBeTruthy();
  });

  it('a faixa de fatos mostra o corte provável só com régua aplicável no histórico', async () => {
    const abrirCom = (reguas: Historico['reguas'], consulta = '') =>
      abrirFonte(
        {obter: async () => edital(), historico: async () => historico({reguas})},
        consulta,
      );
    // 845 mil × (1 − 24%), pela régua da linha do edital (Redes).
    abrirCom(historico().reguas);
    expect(await screen.findByText('Corte provável')).toBeTruthy();
    expect(screen.getByText('R$ 642 mil')).toBeTruthy();
    expect(screen.getByText('pelo desconto mediano do órgão')).toBeTruthy();
    cleanup();

    // Régua de outra linha (Perdas): com o histórico já na tela, o fato não aparece.
    abrirCom([regua({casos: 40, mediana: '0.10', poucos_casos: false})], PRECOS);
    expect(await screen.findByText(/^12 licitações/)).toBeTruthy();
    expect(screen.getByText('Propostas até')).toBeTruthy();
    expect(screen.queryByText('Corte provável')).toBeNull();
  });
});

describe('Detalhe: etapa e checklist', () => {
  simularDialogo();
  const participando = (acompanhamento: EditalDetalhe['acompanhamento'] = null) =>
    edital({
      triagem: {
        estado: 'participar',
        motivo: null,
        alterado_por: 'ana',
        alterado_em: '2026-11-28T10:00:00-03:00',
      },
      acompanhamento,
    });
  const ENVIADA: NonNullable<EditalDetalhe['acompanhamento']> = {
    etapa: 'proposta_enviada',
    resultado: null,
    motivo: null,
    observacao: null,
    alterado_por: 'ana',
    alterado_em: '2026-11-29T09:00:00-03:00',
  };
  const BLOQUEIO = 'Desfaça a etapa antes de mudar a triagem';
  const botoesDaTriagem = () =>
    ['Avaliando', 'Vamos participar', 'Não vamos'].map(
      nome => screen.getByRole('button', {name: nome}) as HTMLButtonElement,
    );
  // O Astryx desabilita com `aria-disabled` (o botão continua alcançável pelo teclado).
  const bloqueado = (b: HTMLButtonElement) => b.disabled || b.getAttribute('aria-disabled') === 'true';
  const clicar = (nome: string) =>
    act(async () => fireEvent.click(screen.getByRole('button', {name: nome})));

  it('a etapa só aparece com a triagem em "Vamos participar"', async () => {
    abrir(async () => edital());
    await titulo();
    expect(screen.queryByRole('heading', {level: 2, name: 'Etapa'})).toBeNull();
    await clicar('Vamos participar');
    expect(screen.getByRole('heading', {level: 2, name: 'Etapa'})).toBeTruthy();
    expect(screen.getByRole('button', {name: 'Proposta enviada'})).toBeTruthy();
    // Sem etapa gravada a triagem continua livre.
    expect(botoesDaTriagem().some(bloqueado)).toBe(false);
    expect(screen.queryByText(BLOQUEIO)).toBeNull();
  });

  it('com etapa gravada mostra a etapa e a triagem fica desabilitada, com a explicação', async () => {
    const triar = ecoar();
    const limparTriagem = vi.fn<Fonte['limparTriagem']>(async () => undefined);
    abrirFonte({obter: async () => participando(ENVIADA), triar, limparTriagem});
    await titulo();
    expect(screen.getByText('Registrado por ana em 29/11/2026 09:00')).toBeTruthy();
    expect(botoesDaTriagem().every(bloqueado)).toBe(true);
    expect(screen.getByText(BLOQUEIO)).toBeTruthy();
    // Tocar num botão desabilitado não chama a API (que responderia 409).
    for (const nome of ['Avaliando', 'Vamos participar', 'Não vamos']) await clicar(nome);
    expect(triar).not.toHaveBeenCalled();
    expect(limparTriagem).not.toHaveBeenCalled();
  });

  it('marcar "Proposta enviada" grava, bloqueia a triagem e o Desfazer libera de novo', async () => {
    const marcarEtapa = vi.fn<Fonte['marcarEtapa']>(async () => ENVIADA);
    const limparEtapa = vi.fn<Fonte['limparEtapa']>(async () => undefined);
    abrirFonte({obter: async () => participando(), marcarEtapa, limparEtapa});
    await titulo();
    await clicar('Proposta enviada');
    expect(marcarEtapa).toHaveBeenCalledWith(ID, {etapa: 'proposta_enviada'});
    expect(screen.getByRole('button', {name: 'Resultado: vencemos'})).toBeTruthy();
    expect(botoesDaTriagem().every(bloqueado)).toBe(true);

    await clicar('Voltar para Vamos participar');
    expect(limparEtapa).toHaveBeenCalledWith(ID);
    expect(botoesDaTriagem().some(bloqueado)).toBe(false);
    expect(screen.queryByText(BLOQUEIO)).toBeNull();
  });

  it('"perdemos" pede o motivo e grava o resultado', async () => {
    const marcarEtapa = vi.fn<Fonte['marcarEtapa']>(async (_id, e) => ({...ENVIADA, ...e}) as never);
    abrirFonte({obter: async () => participando(ENVIADA), marcarEtapa});
    await titulo();
    await clicar('Resultado: perdemos…');
    const dialogo = within(screen.getByRole('dialog', {hidden: true}));
    await act(async () => fireEvent.click(dialogo.getByLabelText('Preço')));
    await act(async () =>
      fireEvent.click(dialogo.getByText('Registrar resultado').closest('button') as HTMLElement),
    );
    expect(marcarEtapa).toHaveBeenCalledWith(ID, {
      etapa: 'resultado',
      resultado: 'perdemos',
      motivo: 'preco',
      observacao: null,
    });
    expect(await screen.findByText('Motivo: Preço')).toBeTruthy();
    expect(screen.getByRole('button', {name: 'Desfazer o resultado'})).toBeTruthy();
  });

  it('a aba Checklist só pede o checklist quando é aberta', async () => {
    const checklist = vi.fn<Fonte['checklist']>(async () => ({
      itens: [{item: 'Certidão negativa', feito: false, por: 'ana', em: '2026-11-28T10:00:00-03:00'}],
      sugestoes: [],
    }));
    abrirFonte({obter: async () => edital(), checklist});
    await titulo();
    expect(checklist).not.toHaveBeenCalled();
    await clicar('Checklist');
    expect(screen.getByRole('status', {name: 'endereço'}).textContent).toContain('?aba=checklist');
    expect(await screen.findByRole('checkbox', {name: 'Certidão negativa'})).toBeTruthy();
    expect(checklist).toHaveBeenCalledWith(ID);
    expect(screen.getByText('0 de 1 pronto')).toBeTruthy();
  });

  it('`?aba=checklist` abre direto no checklist', async () => {
    abrirFonte({obter: async () => edital()}, '?aba=checklist');
    await titulo();
    expect(abaAberta('Checklist')).toBeTruthy();
    expect(await screen.findByLabelText('Novo item')).toBeTruthy();
  });
});

describe('Detalhe: ver depois, agenda e anotações', () => {
  simularDialogo();
  const noAviso = () => within(screen.getByRole('region', {hidden: true}));
  const clicar = (nome: string) =>
    act(async () => fireEvent.click(screen.getByRole('button', {name: nome})));

  it('edital sem triagem tem "Ver depois"; adiado mostra até quando e "Desfazer"', async () => {
    vi.useFakeTimers({toFake: ['Date']});
    vi.setSystemTime(new Date('2026-11-26T12:00:00-03:00'));
    try {
      const adiar = vi.fn<Fonte['adiar']>(async (_id, ate) => ({ate, por: 'ana', em: ''}));
      const desfazerAdiar = vi.fn<Fonte['desfazerAdiar']>(async () => undefined);
      abrirFonte({obter: async () => edital(), adiar, desfazerAdiar});
      await titulo();
      await clicar('Ver depois');
      await clicar('7 dias');
      expect(adiar).toHaveBeenCalledExactlyOnceWith(ID, '2026-12-03');
      expect(screen.getByText('Adiado até 03/12')).toBeTruthy();
      // O controle já diz e desfaz: no edital não há aviso de sucesso por cima.
      expect(screen.queryByText('Adiado até 03/12.')).toBeNull();
      await clicar('Desfazer');
      expect(desfazerAdiar).toHaveBeenCalledExactlyOnceWith(ID);
      expect(screen.getByRole('button', {name: 'Ver depois'})).toBeTruthy();
      cleanup();

      // A falha avisa.
      abrirFonte({
        obter: async () => edital(),
        adiar: async () => {
          throw new Error('A API respondeu 500');
        },
      });
      await titulo();
      await clicar('Ver depois');
      await clicar('3 dias');
      expect(
        await noAviso().findByText('Não foi possível salvar o "ver depois". Ele voltou ao que era.'),
      ).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
  });

  it('edital que já veio adiado mostra "Adiado até"', async () => {
    abrir(async () => edital({adiado_ate: '2026-12-09'}));
    await titulo();
    expect(screen.getByText('Adiado até 09/12')).toBeTruthy();
    expect(screen.queryByRole('button', {name: 'Ver depois'})).toBeNull();
  });

  it('com triagem o "Ver depois" não aparece (nem o "Adiado até"), e some ao triar', async () => {
    const triagem = {estado: 'avaliando', motivo: null, alterado_por: 'ana', alterado_em: ''} as const;
    abrir(async () => edital({triagem, adiado_ate: '2026-12-09'}));
    await titulo();
    expect(screen.queryByRole('button', {name: 'Ver depois'})).toBeNull();
    expect(screen.queryByText(/^Adiado até/)).toBeNull();
    cleanup();

    abrirFonte({obter: async () => edital(), triar: ecoar()});
    await titulo();
    expect(screen.getByRole('button', {name: 'Ver depois'})).toBeTruthy();
    await clicar('Avaliando');
    expect(screen.queryByRole('button', {name: 'Ver depois'})).toBeNull();
  });

  it('adiado que foi triado e voltou a "sem triagem" não diz mais "Adiado até" (triar apaga)', async () => {
    abrirFonte({obter: async () => edital({adiado_ate: '2026-12-09'}), triar: ecoar()});
    await titulo();
    expect(screen.getByText('Adiado até 09/12')).toBeTruthy();
    await clicar('Avaliando');
    expect(screen.queryByText(/^Adiado até/)).toBeNull();
    // Tocar de novo na opção marcada remove a triagem.
    await clicar('Avaliando');
    expect(screen.queryByText(/^Adiado até/)).toBeNull();
    expect(screen.getByRole('button', {name: 'Ver depois'})).toBeTruthy();
  });

  it('"Pôr na agenda" busca o .ics na fonte e baixa com o nome do edital', async () => {
    const {clique, blob, nome} = prepararDownload();
    const arquivo = new Blob(['BEGIN:VCALENDAR'], {type: 'text/calendar'});
    const agendaDoEdital = vi.fn<Fonte['agendaDoEdital']>(async () => arquivo);
    abrirFonte({obter: async () => edital(), agendaDoEdital});
    await titulo();
    await clicar('Pôr na agenda');
    expect(agendaDoEdital).toHaveBeenCalledExactlyOnceWith(ID);
    expect(clique).toHaveBeenCalledTimes(1);
    expect(blob()).toBe(arquivo);
    expect(nome()).toBe('prazos-13127340000120-1-000036-2025.ics');
    clique.mockRestore();
  });

  it('falha ao baixar a agenda avisa e não baixa nada', async () => {
    const {clique} = prepararDownload();
    abrirFonte({
      obter: async () => edital(),
      agendaDoEdital: async () => {
        throw new Error('A API respondeu 500');
      },
    });
    await titulo();
    await clicar('Pôr na agenda');
    expect(
      await noAviso().findByText('Não foi possível baixar a agenda. Tente de novo.'),
    ).toBeTruthy();
    expect(clique).not.toHaveBeenCalled();
    clique.mockRestore();
  });

  it('as anotações do edital aparecem na página e dá para anotar', async () => {
    const anotar = vi.fn<Fonte['anotar']>(async (_id, texto) => ({
      id: 7,
      texto,
      por: 'ana',
      em: '2026-11-28T10:15:00-03:00',
      minha: true,
    }));
    const anotacoes = vi.fn<Fonte['anotacoes']>(async () => []);
    abrirFonte({obter: async () => edital(), anotacoes, anotar});
    await titulo();
    expect(await screen.findByRole('heading', {level: 2, name: 'Anotações'})).toBeTruthy();
    expect(anotacoes).toHaveBeenCalledWith(ID);
    fireEvent.change(screen.getByLabelText('Nova anotação'), {target: {value: 'Ligar para o órgão'}});
    await clicar('Anotar');
    expect(anotar).toHaveBeenCalledExactlyOnceWith(ID, 'Ligar para o órgão');
    expect(screen.getByText('ana · 28/11/2026 10:15')).toBeTruthy();
  });

  it('na aba Análise, "Está errado" registra a contestação deste edital', async () => {
    const contestar = vi.fn<Fonte['contestar']>(async (_id, c) => ({
      campo: c.campo,
      trecho: c.trecho ?? '',
      tipo: c.tipo,
      texto: c.texto ?? null,
      por: 'ana',
      em: '2026-11-29T09:00:00-03:00',
    }));
    abrirFonte({obter: async () => edital(), analise: async () => analise(), contestar});
    await titulo();
    fireEvent.click(await screen.findByRole('button', {name: 'Está errado: Capital social mínimo'}));
    const dialogo = within(screen.getByRole('dialog', {hidden: true}));
    await act(async () =>
      fireEvent.click(dialogo.getByText('Registrar').closest('button') as HTMLElement),
    );
    expect(contestar).toHaveBeenCalledExactlyOnceWith(ID, {
      campo: 'capital_social_minimo',
      trecho: 'capital social mínimo de R$ 100.000,00',
      tipo: 'errado',
      texto: null,
    });
    // A contestação feita agora sobrevive à troca de aba (a análise é carregada uma vez só).
    const APONTADO = 'Apontado por ana, 29/11/2026 09:00: A leitura está errada';
    expect(screen.getByText(APONTADO)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Preços e concorrência'}));
    expect(screen.queryByText(APONTADO)).toBeNull();
    fireEvent.click(screen.getByRole('button', {name: 'Análise'}));
    expect(screen.getByText(APONTADO)).toBeTruthy();
  });
});
