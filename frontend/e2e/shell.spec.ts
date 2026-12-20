import {expect, type Locator, type Page, type TestInfo, test} from '@playwright/test';
import {congelarRelogio} from './relogio';

// Orçamento absoluto, não proporcional: em duas execuções seguidas no container
// Linux a diferença medida foi de 0 pixel (fonte e renderização são fixas lá),
// então 20 pixels cobrem só ruído residual de antisserrilhamento. Um item de menu
// a mais (como "Ajuda") muda centenas de pixels e reprova.
const ORCAMENTO_PIXELS = 20;

test.beforeEach(async ({page}) => {
  await congelarRelogio(page);
  await page.goto('/');
  await expect(page.getByRole('heading', {level: 1, name: 'Hoje'})).toBeVisible();
});

/** O menu lateral; no celular ele mora na gaveta, que é aberta antes. */
async function abrirMenu(page: Page, info: TestInfo): Promise<Locator> {
  if (info.project.name === 'celular')
    await page.getByRole('button', {name: 'Abrir navegação'}).click();
  return page.getByRole('navigation').filter({hasText: 'Prospecção'});
}

const larguraDaPagina = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth);

// Guarda contra mudança de moldura/navegação por IA. No desktop a imagem é do menu lateral
// (marca, itens e as seções Prospecção e Sistema); no celular, da barra do topo (marca e botão da
// gaveta). O selo de hora vem da fixture e fica mascarado. Mudança de navegação intencional
// exige regenerar a referência (`npx playwright test --update-snapshots`, no container Linux).
test('shell: moldura e navegação', async ({page}, info) => {
  const moldura =
    info.project.name === 'celular'
      ? page.getByRole('banner')
      : page.getByRole('navigation').filter({hasText: 'Prospecção'});
  await expect(moldura).toHaveScreenshot('shell.png', {
    mask: [page.getByText(/^atualizado às /)],
    maxDiffPixels: ORCAMENTO_PIXELS,
  });
});

const ITENS_DO_MENU = [
  'Hoje',
  'Editais',
  'Vai sair',
  'Contratos a vencer',
  'Mercado',
  'Diários oficiais',
  'Saúde das coletas',
];

test('o menu tem Hoje e Editais e as seções Prospecção e Sistema', async ({page}, info) => {
  const menu = await abrirMenu(page, info);
  for (const nome of ITENS_DO_MENU) {
    await expect(menu.getByRole('link', {name: nome, exact: true})).toBeVisible();
  }
  await expect(menu.getByText('Sistema', {exact: true})).toBeVisible();
  await expect(menu.getByRole('link', {name: 'Hoje', exact: true})).toHaveAttribute(
    'aria-current',
    'page',
  );
});

// No celular o menu mora na gaveta: abre pelo botão e confere o painel de navegação.
test('shell: gaveta de navegação no celular', async ({page}, info) => {
  test.skip(info.project.name !== 'celular', 'a gaveta só existe no celular');
  await page.getByRole('button', {name: 'Abrir navegação'}).click();
  const gaveta = page.getByRole('dialog');
  await expect(gaveta).toBeVisible();
  // Só o painel da gaveta (marca, fechar, menu): o diálogo ocupa a tela toda e
  // mostraria a fila da fixture atrás do fundo escurecido, e regerar o
  // exemplo.json não pode mudar o screenshot do shell.
  const painel = gaveta.locator(':scope > div').first();
  await expect(painel.getByRole('link', {name: 'Editais', exact: true})).toBeVisible();
  await expect(painel).toHaveScreenshot('gaveta.png', {
    mask: [painel.getByText(/^atualizado às /)],
    maxDiffPixels: ORCAMENTO_PIXELS,
  });
});

test('nenhum elemento passa da largura da tela', async ({page}, info) => {
  const largura = info.project.use.viewport?.width ?? 0;
  expect(await larguraDaPagina(page)).toBeLessThanOrEqual(largura);
});

test('Saúde das coletas abre pelo menu e mostra a tabela das fontes', async ({page}, info) => {
  const menu = await abrirMenu(page, info);
  await menu.getByRole('link', {name: 'Saúde das coletas', exact: true}).click();
  await expect(page).toHaveURL(/#\/saude$/);
  await expect(page.getByRole('heading', {level: 1, name: 'Saúde das coletas'})).toBeVisible();
  // A fonte de exemplo tem todas as fontes em dia: uma linha por fonte e nenhuma faixa de aviso.
  const tabela = page.getByRole('table', {name: 'Fontes'});
  for (const fonte of ['PNCP', 'Sanepar', 'Compesa', 'DAE Jundiaí', 'Caesb']) {
    await expect(tabela.getByRole('cell', {name: fonte, exact: true})).toBeVisible();
  }
  await expect(tabela.getByText('Em dia', {exact: true})).toHaveCount(5);
  await expect(page.getByText(/precisa de atenção|precisam de atenção/)).toHaveCount(0);
  await expect(page.getByRole('heading', {level: 2, name: 'Análise por IA'})).toBeVisible();
  // A tabela larga rola dentro da própria caixa, não a página.
  expect(await larguraDaPagina(page)).toBeLessThanOrEqual(info.project.use.viewport?.width ?? 0);
});

test('o selo de atualização do menu leva à Saúde das coletas', async ({page}, info) => {
  const menu = await abrirMenu(page, info);
  await menu.getByRole('link', {name: /^atualizado às /}).click();
  await expect(page).toHaveURL(/#\/saude$/);
});
