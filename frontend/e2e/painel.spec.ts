import {expect, test} from '@playwright/test';
import {confereListaDeRedes, filaDoHoje} from './linha';
import {congelarRelogio} from './relogio';

test.beforeEach(async ({page}) => {
  await congelarRelogio(page);
});

test('Hoje abre em / e o contador de decidir leva à lista filtrada', async ({page}) => {
  await page.goto('/');
  await expect(page.getByRole('heading', {level: 1, name: 'Hoje'})).toBeVisible();

  // O link do cartão fica sob o conteúdo: toca-se no rótulo do próprio contador.
  const contador = page.getByRole('link', {name: /para decidir$/});
  await expect(contador).toHaveAttribute('href', /#\/editais\?encerra_em_dias=20/);
  await contador.locator('xpath=..').getByText('para decidir', {exact: true}).click();
  await expect(page).toHaveURL(/#\/editais\?encerra_em_dias=20/);
  await expect(page.getByRole('heading', {level: 1, name: 'Editais'})).toBeVisible();
  // O recorte do contador não é uma das abas: aparece em texto, com "Mostrar todos".
  await expect(page.getByRole('button', {name: 'Mostrar todos'})).toBeVisible();
});

test('link antigo #/?linha=redes abre a lista com o filtro', async ({page}) => {
  await page.goto('/#/?linha=redes');
  await confereListaDeRedes(page);
});

// No desktop a fila tem a prévia ao lado, com a decisão; no celular (390 px) só a fila.
test('a prévia mostra o edital marcado na fila', async ({page}, info) => {
  test.skip(info.project.name === 'celular', 'no celular a linha abre o edital');
  await page.goto('/');
  const fila = filaDoHoje(page);
  await expect(fila.first()).toBeVisible();
  const marcada = fila.locator('[aria-current="true"]');
  await expect(marcada).toHaveCount(1);
  await expect(page.getByRole('link', {name: 'Abrir edital completo'})).toBeVisible();
  await expect(page.getByRole('button', {name: 'Vamos participar'})).toHaveCount(1);
});

// A decisão é o que importa na prévia: em 1366 x 768, com a página no topo, a triagem e o
// "Ver depois" aparecem sem rolar (vêm antes do resumo da análise).
test('na prévia do Hoje a triagem aparece sem rolar em 1366 x 768', async ({page}, info) => {
  test.skip(info.project.name === 'celular', 'no celular não há prévia');
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/');
  await expect(filaDoHoje(page).first()).toBeVisible();
  for (const nome of ['Avaliando', 'Vamos participar', 'Não vamos', 'Ver depois']) {
    await expect(page.getByRole('button', {name: nome, exact: true})).toBeInViewport({ratio: 1});
  }
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
});

// Numa janela baixa a prévia, presa na rolagem, não pode passar da altura da janela: rola por
// dentro, e a decisão não fica abaixo da dobra esperando o fim da fila.
test('numa janela baixa a prévia cabe na janela e rola por dentro', async ({page}, info) => {
  test.skip(info.project.name === 'celular', 'no celular não há prévia');
  const ALTURA = 600;
  await page.setViewportSize({width: 1366, height: ALTURA});
  await page.goto('/');
  await expect(filaDoHoje(page).first()).toBeVisible();
  await page.getByRole('button', {name: 'Ver depois', exact: true}).click();
  const ultimo = page.getByLabel('Escolher data');
  await expect(ultimo).toBeAttached();
  // No meio da fila, com a prévia presa no topo.
  await page.evaluate(() => window.scrollTo(0, 900));
  const caixaDaPrevia = () =>
    page.getByRole('heading', {level: 3}).evaluate(titulo => {
      let caixa: Element | null = titulo;
      while (caixa !== null && getComputedStyle(caixa).position !== 'sticky') caixa = caixa.parentElement;
      const {top, bottom} = (caixa ?? titulo).getBoundingClientRect();
      return {top, bottom, rola: (caixa?.scrollHeight ?? 0) > (caixa?.clientHeight ?? 0)};
    });
  await expect.poll(async () => (await caixaDaPrevia()).top).toBeLessThan(40);
  const caixa = await caixaDaPrevia();
  expect(caixa.bottom, 'a prévia termina dentro da janela').toBeLessThanOrEqual(ALTURA);
  expect(caixa.rola, 'o que não coube rola dentro da prévia').toBe(true);
  // O fim da prévia aparece rolando a prévia, não a página até o fim da fila.
  await ultimo.scrollIntoViewIfNeeded();
  await expect(ultimo).toBeInViewport({ratio: 1});
  const [rolagem, fim] = await page.evaluate(() => [
    window.scrollY,
    document.documentElement.scrollHeight - window.innerHeight,
  ]);
  expect(rolagem, 'a página não precisou ir ao fim').toBeLessThan(fim / 2);
});

// No celular (390 px) os contadores, a fila e a tabela têm de caber sem rolagem horizontal.
test('Hoje e a lista não passam da largura da tela', async ({page}, info) => {
  const largura = info.project.use.viewport?.width ?? 0;
  for (const rota of ['/#/', '/#/editais']) {
    await page.goto(rota);
    await expect(page.getByRole('heading', {level: 1})).toBeVisible();
    await expect(page.getByText(/^encerra/).first()).toBeVisible();
    const rolagem = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(rolagem, rota).toBeLessThanOrEqual(largura);
  }
});
