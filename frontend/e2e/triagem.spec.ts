import {expect, test, type Page} from '@playwright/test';
import {congelarRelogio} from './relogio';

test.beforeEach(async ({page}) => {
  await congelarRelogio(page);
});

// A seção do painel pelo título: o ancestral mais próximo que já contém os cartões.
const secao = (page: Page, titulo: string) =>
  page.locator(`xpath=//h2[normalize-space()="${titulo}"]/ancestor::*[.//a][1]`);

// Abre o Painel e devolve a seção Decidir e o nome do primeiro cartão dela (nunca vazio).
const abrirDecidir = async (page: Page) => {
  await page.goto('/');
  const decidir = secao(page, 'Decidir');
  const link = decidir.getByRole('link', {name: /^Abrir edital:/}).first();
  const nome = (await link.getAttribute('aria-label')) ?? '';
  expect(nome).not.toBe('');
  return {decidir, nome};
};

test('Vamos participar mostra o estado e quem, e o cartão segue no painel', async ({page}) => {
  const {nome} = await abrirDecidir(page);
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
      .getByRole('link', {name: nome, exact: true})
      .first(),
  ).toBeVisible();
});

test('Não vamos some do painel, Desfazer traz de volta', async ({page}) => {
  const {decidir, nome} = await abrirDecidir(page);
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

// Alvo de toque de 44 px: o botão desenhado (a caixa do elemento) tem pelo menos 44 x 44 px,
// sem depender da faixa invisível do Astryx. Medido no Painel e na Lista, com toque emulado,
// e a linha de triagem cabe em 390 px sem rolagem lateral.
test.describe('botões de triagem no celular, com toque', () => {
  test.use({hasTouch: true, isMobile: true});

  test('cada botão de triagem tem pelo menos 44 x 44 px', async ({page}, info) => {
    test.skip(info.project.name !== 'celular', 'só o celular emula toque');
    const {decidir} = await abrirDecidir(page);
    expect(await page.evaluate(() => matchMedia('(pointer: coarse)').matches)).toBe(true);
    for (const [tela, onde] of [
      ['painel', decidir],
      ['lista', null],
    ] as const) {
      if (onde === null) await page.goto('/#/editais');
      const raiz = onde ?? page;
      for (const nome of ['Avaliando', 'Vamos participar', 'Não vamos']) {
        const botao = raiz.getByRole('button', {name: nome, exact: true}).first();
        await expect(botao).toBeVisible();
        const caixa = await botao.boundingBox();
        expect(caixa?.height ?? 0, `${tela}: ${nome}`).toBeGreaterThanOrEqual(44);
        expect(caixa?.width ?? 0, `${tela}: ${nome}`).toBeGreaterThanOrEqual(44);
      }
      const cabe = await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      );
      expect(cabe, `${tela}: sem rolagem lateral`).toBe(true);
    }
  });
});

// Troca só o hash: a fonte de exemplo fica na memória, com as triagens feitas no teste.
const irPorHash = async (page: Page, hash: string) => {
  await page.evaluate(h => {
    window.location.hash = h;
  }, hash);
};

const lerContadores = async (page: Page) => {
  const contadores = page.getByRole('link', {
    name: /^\d+ (na reta final|para decidir|novos|abertos ao todo)$/,
  });
  await expect(contadores).toHaveCount(4);
  const alvos: {rotulo: string; numero: number; href: string}[] = [];
  for (let i = 0; i < 4; i++) {
    const c = contadores.nth(i);
    const rotulo = (await c.getAttribute('aria-label')) ?? (await c.innerText());
    alvos.push({
      rotulo,
      numero: Number(rotulo.match(/^\d+/)?.[0]),
      href: (await c.getAttribute('href')) ?? '',
    });
  }
  return alvos;
};

test('cada contador do painel, depois de triar, leva a uma Lista com o mesmo número', async ({
  page,
}) => {
  await page.goto('/');
  const antes = await lerContadores(page);
  const abertosAntes = antes.find(a => a.rotulo.endsWith('abertos ao todo'))!.numero;

  // Avaliando num cartão de Decidir e Não vamos em outro; depois o Painel carrega de novo.
  const decidir = secao(page, 'Decidir');
  await decidir.getByRole('button', {name: 'Avaliando', exact: true}).first().click();
  await expect(
    decidir.getByRole('button', {name: 'Avaliando', exact: true}).first(),
  ).toHaveAttribute('aria-pressed', 'true');
  await decidir.getByRole('button', {name: 'Não vamos', exact: true}).nth(1).click();
  await expect(
    page.getByRole('region', {name: 'Notificações'}).getByText('Marcado como Não vamos.'),
  ).toBeVisible();
  await irPorHash(page, '#/editais');
  await expect(page.getByRole('heading', {level: 1, name: 'Editais abertos'})).toBeVisible();
  await irPorHash(page, '#/');

  const alvos = await lerContadores(page);
  // O descartado saiu dos abertos: a triagem está valendo nesta carga.
  expect(alvos.find(a => a.rotulo.endsWith('abertos ao todo'))!.numero).toBe(abertosAntes - 1);
  for (const {rotulo, numero, href} of alvos) {
    await irPorHash(page, href.replace(/^#?/, '#'));
    await expect(page.getByRole('heading', {level: 1, name: 'Editais abertos'})).toBeVisible();
    if (numero > 0) {
      await expect(page.getByRole('link', {name: /^Abrir edital:/}).first()).toBeVisible();
    }
    await expect(page.getByRole('link', {name: /^Abrir edital:/}), rotulo).toHaveCount(numero);
    await irPorHash(page, '#/');
    await expect(page.getByRole('link', {name: /abertos ao todo$/})).toBeVisible();
  }
});
