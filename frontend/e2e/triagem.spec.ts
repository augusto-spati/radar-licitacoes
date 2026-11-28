import {expect, test, type Page} from '@playwright/test';
import {congelarRelogio} from './relogio';

test.beforeEach(async ({page}) => {
  await congelarRelogio(page);
});

// A seção do painel pelo título: o ancestral mais próximo que já contém os cartões.
const secao = (page: Page, titulo: string) =>
  page.locator(`xpath=//h2[normalize-space()="${titulo}"]/ancestor::*[.//a][1]`);

test('Vamos participar mostra o estado e quem, e o cartão segue no painel', async ({page}) => {
  await page.goto('/');
  const cartao = secao(page, 'Decidir')
    .getByRole('link', {name: /^Abrir edital:/})
    .first();
  const nome = await cartao.getAttribute('aria-label');
  const botao = secao(page, 'Decidir').getByRole('button', {name: 'Vamos participar'}).first();
  await botao.click();
  await expect(botao).toHaveAttribute('aria-pressed', 'true');
  await expect(
    secao(page, 'Decidir')
      .getByText(/^Vamos participar \(local\)/)
      .first(),
  ).toBeVisible();
  // O cartão triado fica onde estava até a próxima carga.
  await expect(
    secao(page, 'Decidir')
      .getByRole('link', {name: nome ?? ''})
      .first(),
  ).toBeVisible();
});

test('Não vamos some do painel, Desfazer traz de volta', async ({page}) => {
  await page.goto('/');
  const decidir = secao(page, 'Decidir');
  const link = decidir.getByRole('link', {name: /^Abrir edital:/}).first();
  const nome = (await link.getAttribute('aria-label')) ?? '';
  expect(nome).not.toBe('');
  await decidir.getByRole('button', {name: 'Não vamos', exact: true}).first().click();
  await expect(decidir.getByRole('link', {name: nome, exact: true})).toHaveCount(0);

  // O aviso é em português, inclusive o botão de fechar do Astryx.
  const avisos = page.getByRole('region', {name: 'Notificações'});
  await expect(avisos.getByText('Marcado como Não vamos.')).toBeVisible();
  await expect(avisos.getByRole('button', {name: /dismiss|notification/i})).toHaveCount(0);
  await expect(avisos.getByRole('button', {name: /fechar|dispensar/i})).toHaveCount(1);

  await page.getByRole('button', {name: 'Desfazer'}).click();
  await expect(decidir.getByRole('link', {name: nome, exact: true})).toHaveCount(1);
});

test('lista: Não vamos some e "Mostrar os que não vamos" traz de volta', async ({page}) => {
  await page.goto('/#/editais');
  const links = page.getByRole('link', {name: /^Abrir edital:/});
  await expect(links.first()).toBeVisible();
  const nome = (await links.first().getAttribute('aria-label')) ?? '';
  await page.getByRole('button', {name: 'Não vamos', exact: true}).first().click();
  await expect(page.getByRole('link', {name: nome, exact: true})).toHaveCount(0);

  await page.getByRole('button', {name: 'Mostrar os que não vamos'}).click();
  await expect(page).toHaveURL(/nao_vamos=true/);
  await expect(page.getByRole('link', {name: nome, exact: true})).toHaveCount(1);
});

test('botões de triagem ficam fora do link do cartão', async ({page}) => {
  await page.goto('/');
  await expect(
    secao(page, 'Decidir').getByRole('button', {name: 'Vamos participar'}).first(),
  ).toBeVisible();
  await expect(page.getByRole('link', {name: /^Abrir edital:/}).locator('button')).toHaveCount(0);
});

// PENDENTE (reportado ao Augusto): o Astryx 0.7.17 não tem tamanho de 44 px. Medido no
// celular: Avaliando e Vamos participar têm 32 px com size="md" e 36 px com "lg", também com
// toque emulado. O contrato pede 44 px; sem prop nem token para isso, o teste fica marcado até
// haver decisão (e a regra não é afrouxada por aqui).
test.fixme('botões de triagem com alvo de pelo menos 44 px no celular', async ({page}, info) => {
  test.skip(info.project.name !== 'celular');
  await page.goto('/');
  const cartao = secao(page, 'Decidir');
  for (const nome of ['Avaliando', 'Vamos participar', 'Não vamos']) {
    const caixa = await cartao.getByRole('button', {name: nome, exact: true}).first().boundingBox();
    expect(caixa?.height ?? 0, nome).toBeGreaterThanOrEqual(44);
  }
});

test('cada contador do painel leva a uma Lista com o mesmo número', async ({page}) => {
  await page.goto('/');
  const contadores = page.getByRole('link', {
    name: /^\d+ (na reta final|para decidir|novos|abertos ao todo)$/,
  });
  const quantos = await contadores.count();
  expect(quantos).toBe(4);
  const alvos: {rotulo: string; href: string}[] = [];
  for (let i = 0; i < quantos; i++) {
    const c = contadores.nth(i);
    alvos.push({
      rotulo: (await c.getAttribute('aria-label')) ?? (await c.innerText()),
      href: (await c.getAttribute('href')) ?? '',
    });
  }
  for (const {rotulo, href} of alvos) {
    const numero = Number(rotulo.match(/^\d+/)?.[0]);
    await page.goto(`/${href}`);
    await expect(page.getByRole('heading', {level: 1, name: 'Editais abertos'})).toBeVisible();
    if (numero > 0) {
      await expect(page.getByRole('link', {name: /^Abrir edital:/}).first()).toBeVisible();
    }
    await expect(page.getByRole('link', {name: /^Abrir edital:/}), rotulo).toHaveCount(numero);
  }
});
