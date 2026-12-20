// @vitest-environment jsdom
import {fireEvent, screen, waitFor} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import type {Fonte} from '../dados/fonte';
import {criarFonteExemplo} from '../dados/fonteExemplo';
import type {ContratoAVencer, ContratosAVencer as Lista} from '../dados/tipos';
import {fixarRelogio, fonteFalsa, renderizar} from '../testes/apoio';
import {ContratosAVencer} from './ContratosAVencer';

const AGORA = new Date('2026-11-26T12:00:00-03:00');
fixarRelogio(AGORA);

const endereco = () => screen.getByRole('status', {name: 'endereço'}).textContent;

function contrato(parcial: Partial<ContratoAVencer> = {}): ContratoAVencer {
  return {
    id_pncp: '48971139000109-2-000016/2025',
    orgao_cnpj: '48971139000109',
    orgao_nome: 'SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO',
    unidade_nome: null,
    uf: 'SP',
    municipio: 'Capivari',
    fornecedor_cnpj: '11222333000144',
    fornecedor_nome: 'LEITURAS LTDA',
    objeto: 'Leitura de hidrômetros; entrega de contas',
    valor_original: '879496.00',
    valor_atual: null,
    vigencia_inicio: '2025-08-11',
    vigencia_fim: '2026-08-11',
    vigencia_fim_efetiva: '2027-08-11',
    rescindido_em: null,
    aditivos: 1,
    termos_consultados: true,
    linhas: ['comercial'],
    link_pncp: 'https://pncp.gov.br/app/contratos/48971139000109/2025/16',
    fonte: 'PNCP',
    vencido_na_fonte: false,
    suspenso: false,
    ...parcial,
  };
}

const lista = (contratos: ContratoAVencer[], total = contratos.length) =>
  vi.fn<Fonte['contratosAVencer']>(
    async ({meses}): Promise<Lista> => ({hoje: '2026-11-26', meses, total, limite: 1000, contratos}),
  );

describe('ContratosAVencer', () => {
  it('mostra a tabela com vigência efetiva, fornecedor e link do PNCP', async () => {
    const contratosAVencer = lista([
      contrato(),
      contrato({id_pncp: 'b', valor_atual: '1099370.00', aditivos: 2}),
    ]);
    renderizar(<ContratosAVencer />, {fonte: fonteFalsa({contratosAVencer})});

    expect(await screen.findByText('2 contratos')).toBeTruthy();
    expect(contratosAVencer).toHaveBeenLastCalledWith({meses: 24, ufs: []});
    expect(screen.getAllByText('11/08/2027')).toHaveLength(2);
    expect(screen.getAllByText('Capivari/SP')).toHaveLength(2);
    expect(screen.getAllByText('11.222.333/0001-44')).toHaveLength(2);
    // Valor atual (com os aditivos) e o original como referência.
    expect(screen.getByText('R$ 1,10 mi')).toBeTruthy();
    expect(screen.getByText('original R$ 879 mil')).toBeTruthy();
    expect(screen.getByText('R$ 879 mil')).toBeTruthy();
    const [link] = screen.getAllByRole('link', {name: 'Abrir no PNCP'});
    expect(link.getAttribute('href')).toBe(
      'https://pncp.gov.br/app/contratos/48971139000109/2025/16',
    );
    expect(screen.queryByText(/a confirmar/)).toBeNull();
  });

  it('data sem os termos lidos fica "a confirmar" e o rescindido vem em destaque', async () => {
    renderizar(<ContratosAVencer />, {
      fonte: fonteFalsa({
        contratosAVencer: lista([
          contrato({id_pncp: 'r', rescindido_em: '2026-10-20', vigencia_fim_efetiva: '2026-10-20'}),
          contrato({id_pncp: 'n', termos_consultados: false, aditivos: 0}),
        ]),
      }),
    });
    expect(await screen.findByText('Rescindido em 20/10/2026')).toBeTruthy();
    expect(screen.getByText('oportunidade: o órgão precisa contratar de novo')).toBeTruthy();
    expect(screen.getByText('a confirmar (aditivos não lidos)')).toBeTruthy();
    expect(screen.getByText('não lidos')).toBeTruthy();
  });

  it('contrato da Compesa mostra a fonte TCE-PE no link', async () => {
    const tcepe =
      'https://sistemas.tcepe.tc.br/DadosAbertos/Remessa_InstrumentoJuridico!json?unidadeJurisdicionadaId=802';
    renderizar(<ContratosAVencer />, {
      fonte: fonteFalsa({
        contratosAVencer: lista([
          contrato(),
          contrato({id_pncp: 'tcepe:1', fonte: 'TCE-PE', link_pncp: tcepe, termos_consultados: false}),
          contrato({id_pncp: 'tcepe:2', fonte: 'TCE-PE', link_pncp: '', termos_consultados: false}),
        ]),
      }),
    });
    expect(await screen.findByText('3 contratos')).toBeTruthy();
    expect(screen.getByRole('columnheader', {name: 'Fonte'})).toBeTruthy();
    expect(screen.getByRole('link', {name: 'Abrir no PNCP'})).toBeTruthy();
    expect(screen.getByRole('link', {name: 'Abrir no TCE-PE'}).getAttribute('href')).toBe(tcepe);
    // Sem link (processo não informado ao tribunal): só o nome da fonte.
    expect(screen.getByText('TCE-PE')).toBeTruthy();
  });

  it('TCE-PE vencido em execução vira "provável prorrogação" e o suspenso ganha selo', async () => {
    renderizar(<ContratosAVencer />, {
      fonte: fonteFalsa({
        contratosAVencer: lista([
          contrato({
            id_pncp: 'tcepe:1',
            fonte: 'TCE-PE',
            vencido_na_fonte: true,
            vigencia_fim_efetiva: '2026-10-01',
          }),
          contrato({id_pncp: 'tcepe:2', fonte: 'TCE-PE', suspenso: true}),
        ]),
      }),
    });
    expect(await screen.findByText('Vencido no TCE-PE em 01/10/2026')).toBeTruthy();
    expect(screen.getByText('provável prorrogação, confirmar')).toBeTruthy();
    expect(screen.getByText('suspenso')).toBeTruthy();
  });

  it('avisa quando a lista veio cortada', async () => {
    renderizar(<ContratosAVencer />, {
      fonte: fonteFalsa({contratosAVencer: lista([contrato()], 1500)}),
    });
    expect(
      await screen.findByText(
        'Mostrando 1 de 1.500 contratos: filtre por UF ou diminua a janela para ver todos',
      ),
    ).toBeTruthy();
  });

  it('lê janela e UF da URL e troca a janela pela consulta', async () => {
    const contratosAVencer = lista([]);
    renderizar(<ContratosAVencer />, {
      fonte: fonteFalsa({contratosAVencer}),
      endereco: '/contratos?meses=12&uf=SP&uf=XX',
      padrao: '/contratos',
    });

    expect(await screen.findByText('Nenhum contrato vence nessa janela')).toBeTruthy();
    expect(contratosAVencer).toHaveBeenLastCalledWith({meses: 12, ufs: ['SP']});
    const exportar = screen.getByRole('button', {name: 'Exportar CSV'});
    expect(
      exportar.hasAttribute('disabled') || exportar.getAttribute('aria-disabled') === 'true',
    ).toBe(true);

    fireEvent.click(screen.getByRole('button', {name: '6 meses'}));
    await waitFor(() => expect(contratosAVencer).toHaveBeenLastCalledWith({meses: 6, ufs: ['SP']}));
    expect(endereco()).toBe('/contratos?uf=SP&uf=XX&meses=6');
  });

  it('janela fora da lista volta a 24 meses', async () => {
    const contratosAVencer = lista([]);
    renderizar(<ContratosAVencer />, {
      fonte: fonteFalsa({contratosAVencer}),
      endereco: '/contratos?meses=7',
      padrao: '/contratos',
    });
    await screen.findByText('Nenhum contrato vence nessa janela');
    expect(contratosAVencer).toHaveBeenLastCalledWith({meses: 24, ufs: []});
  });

  it('exporta CSV com ponto e vírgula, BOM, aspas e sem fórmula', async () => {
    const criar = vi.fn(() => 'blob:contratos');
    const revogar = vi.fn();
    vi.stubGlobal('URL', Object.assign(URL, {createObjectURL: criar, revokeObjectURL: revogar}));
    const clique = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    renderizar(<ContratosAVencer />, {
      fonte: fonteFalsa({
        contratosAVencer: lista([
          contrato({orgao_nome: '=HYPERLINK("http://x";"clique")', valor_atual: '-12.50'}),
        ]),
      }),
    });

    fireEvent.click(await screen.findByRole('button', {name: 'Exportar CSV'}));

    expect(clique).toHaveBeenCalledOnce();
    const blob = (criar.mock.calls[0] as unknown as [Blob])[0];
    // O text() do Blob tira o BOM: confere os bytes (EF BB BF) antes do texto.
    const bytes = new Uint8Array(await blob.arrayBuffer());
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    const texto = new TextDecoder('utf-8', {ignoreBOM: true}).decode(bytes);
    expect(texto.startsWith('﻿Vence em;Vigência a confirmar;Rescindido em;')).toBe(true);
    const [, linha] = texto.split('\r\n');
    expect(linha).toContain('11/08/2027;não;;11/08/2026;"\'=HYPERLINK(""http://x"";""clique"")";');
    // Valor fica numérico (o negativo não vira texto); o objeto com ";" vai entre aspas.
    expect(linha).toContain(';"Leitura de hidrômetros; entrega de contas";879496,00;-12,50;1;');
    await waitFor(() => expect(revogar).toHaveBeenCalledWith('blob:contratos'));
    clique.mockRestore();
    vi.unstubAllGlobals();
  });

  it('erro mostra "Tentar de novo"', async () => {
    renderizar(<ContratosAVencer />, {
      fonte: fonteFalsa({contratosAVencer: async () => Promise.reject(new Error('rede'))}),
    });
    expect(await screen.findByText('Não foi possível carregar os contratos')).toBeTruthy();
    expect(screen.getByRole('button', {name: 'Tentar de novo'})).toBeTruthy();
  });

  it('a aba "Contratos a vencer" vem marcada entre as de prospecção', () => {
    renderizar(<ContratosAVencer />, {fonte: fonteFalsa()});
    const aba = screen.getByRole('link', {name: 'Contratos a vencer', current: true});
    expect(aba.getAttribute('href')).toBe('/contratos');
  });
});

describe('fonte de exemplo: contratos a vencer', () => {
  it('rescindido primeiro, depois a janela pela vigência efetiva, e filtra UF', async () => {
    const fonte = criarFonteExemplo(() => AGORA);
    const doze = await fonte.contratosAVencer({meses: 12});
    expect(doze.hoje).toBe('2026-11-26');
    expect(doze.contratos.map(c => c.rescindido_em ?? c.vigencia_fim_efetiva)).toEqual([
      '2026-10-20',
      '2027-01-15',
      '2027-06-30',
    ]);
    expect(doze.total).toBe(3);
    const sp = await fonte.contratosAVencer({meses: 24, ufs: ['SP']});
    expect(sp.contratos.map(c => c.uf)).toEqual(['SP', 'SP']);
  });
});
