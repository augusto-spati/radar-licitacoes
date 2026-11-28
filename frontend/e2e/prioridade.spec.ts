import {expect, test, type Locator, type Page} from '@playwright/test';
import {LARGURAS_CELULAR, confereUmaLinha} from './linha';
import {congelarRelogio} from './relogio';

// UF fictícia de PERFIL_EXEMPLO (src/dados/fonteExemplo.ts): com ela em primeiro, o primeiro
// cartão de Decidir deixa de ser o de prazo mais curto.
const UF_SEDE = 'MG';

test.beforeEach(async ({page}) => {
  await congelarRelogio(page);
});

const secao = (page: Page, titulo: string) =>
  page.locator(`xpath=//h2[normalize-space()="${titulo}"]/ancestor::*[.//a][1]`);

const primeiroDecidir = (page: Page) =>
  secao(page, 'Decidir')
    .getByRole('link', {name: /^Abrir edital:/})
    .first();

// O link do ClickableCard é uma camada vazia sobre o cartão: o texto está no pai dele.
const cartaoDe = (link: Locator) => link.locator('xpath=..');

const botaoPor = (page: Page, criterio: string) =>
  page.getByRole('button', {name: `Pôr ${criterio} em primeiro`});

test('painel mostra Prazo, Valor e Local, sem Aderência no perfil de exemplo', async ({page}) => {
  await page.goto('/');
  for (const c of ['Prazo', 'Valor', 'Local']) {
    await expect(botaoPor(page, c)).toBeVisible();
    await expect(botaoPor(page, c)).not.toHaveAttribute('aria-pressed');
  }
  await expect(botaoPor(page, 'Aderência')).toHaveCount(0);
});

test('Pôr Local em primeiro reordena os botões e os cartões de Decidir', async ({page}) => {
  await page.goto('/');
  await expect(botaoPor(page, 'Local')).toBeVisible();
  await expect(primeiroDecidir(page)).toBeVisible();
  expect(await cartaoDe(primeiroDecidir(page)).innerText()).not.toContain(`/${UF_SEDE}`);

  await botaoPor(page, 'Local').click();
  await expect(page.getByText('1 Local', {exact: true})).toBeVisible();
  await expect(page.getByText('2 Prazo', {exact: true})).toBeVisible();
  await expect(page.getByText('3 Valor', {exact: true})).toBeVisible();
  await expect(cartaoDe(primeiroDecidir(page))).toContainText(`/${UF_SEDE}`);
});

test('tocar no primeiro não muda nada', async ({page}) => {
  await page.goto('/');
  await expect(page.getByText('1 Prazo', {exact: true})).toBeVisible();
  const antes = await primeiroDecidir(page).getAttribute('aria-label');
  await botaoPor(page, 'Prazo').click();
  await expect(page.getByText('1 Prazo', {exact: true})).toBeVisible();
  await expect(page.getByText('2 Valor', {exact: true})).toBeVisible();
  await expect(page.getByText('3 Local', {exact: true})).toBeVisible();
  expect(await primeiroDecidir(page).getAttribute('aria-label')).toBe(antes);
});

test('a prioridade vale na Lista e continua depois de navegar', async ({page}, info) => {
  await page.goto('/');
  await botaoPor(page, 'Local').click();
  await expect(page.getByText('1 Local', {exact: true})).toBeVisible();

  // No celular o menu mora na gaveta.
  if (info.project.name === 'celular')
    await page.getByRole('button', {name: 'Abrir navegação'}).click();
  await page.getByRole('link', {name: 'Editais', exact: true}).first().click();
  await expect(page.getByRole('heading', {level: 1, name: 'Editais abertos'})).toBeVisible();
  await expect(page.getByText('1 Local', {exact: true})).toBeVisible();
  await expect(cartaoDe(page.getByRole('link', {name: /^Abrir edital:/}).first())).toContainText(
    `/${UF_SEDE}`,
  );
});

// No celular (390 px) a linha de prioridade não pode abrir rolagem horizontal, nem depois de reordenar.
test('a linha de prioridade cabe na tela, antes e depois de reordenar', async ({page}, info) => {
  test.skip(info.project.name !== 'celular', 'só o celular tem 390 px');
  const cabe = async (rota: string, quando: string) => {
    const [rolagem, janela] = await page.evaluate(() => [
      document.documentElement.scrollWidth,
      window.innerWidth,
    ]);
    expect(rolagem, `${rota} ${quando}`).toBeLessThanOrEqual(janela);
  };

  await page.goto('/#/');
  await expect(botaoPor(page, 'Local')).toBeVisible();
  await cabe('painel', 'com os botões');
  await botaoPor(page, 'Local').click();
  await expect(page.getByText('1 Local', {exact: true})).toBeVisible();
  await cabe('painel', 'depois de reordenar');

  await page.goto('/#/editais');
  await expect(page.getByText('1 Local', {exact: true})).toBeVisible();
  await expect(botaoPor(page, 'Prazo')).toBeVisible();
  await cabe('lista', 'com os botões');
  await botaoPor(page, 'Prazo').click();
  await expect(page.getByText('1 Prazo', {exact: true})).toBeVisible();
  await cabe('lista', 'depois de reordenar');
});

// Alvo de toque de 44 px, como em triagem.spec.ts: a caixa do botão, não a faixa invisível.
// Os botões de prioridade ficam numa linha só em 390 e 360 px, no Painel e na Lista.
test.describe('botões de prioridade no celular, com toque', () => {
  test.use({hasTouch: true, isMobile: true});

  test('os botões de prioridade numa linha só, com 44 x 44 px', async ({page}, info) => {
    test.skip(info.project.name !== 'celular', 'só o celular emula toque');
    for (const largura of LARGURAS_CELULAR) {
      await page.setViewportSize({width: largura, height: 844});
      for (const rota of ['/', '/#/editais']) {
        await page.goto(rota);
        await expect(botaoPor(page, 'Local')).toBeVisible();
        expect(await page.evaluate(() => matchMedia('(pointer: coarse)').matches)).toBe(true);
        const botoes = ['Prazo', 'Valor', 'Local'].map(c => botaoPor(page, c));
        await confereUmaLinha(page, botoes, `${rota} em ${largura} px`);
      }
    }
  });
});
