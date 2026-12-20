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
