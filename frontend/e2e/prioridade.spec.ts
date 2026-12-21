import {expect, test} from '@playwright/test';
import {filaDoHoje, linksDaTabela, ordenarPor} from './linha';
import {congelarRelogio} from './relogio';

// UF fictícia de PERFIL_EXEMPLO (src/dados/fonteExemplo.ts): com ela em primeiro, o primeiro
// edital da fila deixa de ser o de prazo mais curto.
const UF_SEDE = 'MG';

test.beforeEach(async ({page}) => {
  await congelarRelogio(page);
});

test('a ordem oferece Prazo, Valor e Local, sem Aderência no perfil de exemplo', async ({page}) => {
  await page.goto('/');
  const seletor = page.getByRole('combobox', {name: 'Ordem'});
  await expect(seletor).toContainText('Ordem: Prazo');
  await seletor.click();
  for (const criterio of ['Prazo', 'Valor', 'Local']) {
    await expect(page.getByRole('option', {name: `Ordem: ${criterio}`})).toBeVisible();
  }
  await expect(page.getByRole('option', {name: 'Ordem: Aderência'})).toHaveCount(0);
});

test('pôr Local em primeiro reordena a fila do Hoje', async ({page}) => {
  await page.goto('/');
  const primeiro = filaDoHoje(page).first();
  await expect(primeiro).toBeVisible();
  await expect(primeiro).not.toContainText(`/${UF_SEDE}`);

  await ordenarPor(page, 'Local');
  await expect(page.getByRole('combobox', {name: 'Ordem'})).toContainText('Ordem: Local');
  await expect(filaDoHoje(page).first()).toContainText(`/${UF_SEDE}`);
});

test('a ordem vale na Lista e continua depois de navegar', async ({page}, info) => {
  await page.goto('/');
  await ordenarPor(page, 'Local');
  await expect(page.getByRole('combobox', {name: 'Ordem'})).toContainText('Ordem: Local');

  // No celular o menu mora na gaveta.
  if (info.project.name === 'celular')
    await page.getByRole('button', {name: 'Abrir navegação'}).click();
  await page.getByRole('link', {name: 'Editais', exact: true}).first().click();
  await expect(page.getByRole('heading', {level: 1, name: 'Editais'})).toBeVisible();
  await expect(page.getByRole('combobox', {name: 'Ordem'})).toContainText('Ordem: Local');
  await expect(linksDaTabela(page).first()).toBeVisible();
  await expect(page.getByRole('table', {name: 'Editais'}).getByRole('row').nth(1)).toContainText(
    `/${UF_SEDE}`,
  );
});

// No celular (390 px) o seletor de ordem não pode abrir rolagem horizontal, nem depois de reordenar.
test('o seletor de ordem cabe na tela, antes e depois de reordenar', async ({page}, info) => {
  test.skip(info.project.name !== 'celular', 'só o celular tem 390 px');
  const cabe = async (rota: string, quando: string) => {
    const [rolagem, janela] = await page.evaluate(() => [
      document.documentElement.scrollWidth,
      window.innerWidth,
    ]);
    expect(rolagem, `${rota} ${quando}`).toBeLessThanOrEqual(janela);
  };

  for (const rota of ['/#/', '/#/editais']) {
    await page.goto(rota);
    await expect(page.getByRole('combobox', {name: 'Ordem'})).toBeVisible();
    await cabe(rota, 'com o seletor');
    await ordenarPor(page, rota === '/#/' ? 'Local' : 'Prazo');
    await cabe(rota, 'depois de reordenar');
  }
});
