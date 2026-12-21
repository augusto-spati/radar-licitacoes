import {expect, test} from '@playwright/test';
import {abrirMenu, larguraDaPagina} from './linha';
import {congelarRelogio} from './relogio';

// O login é uma página inteira própria: quem ainda não entrou não vê o menu do sistema.
test('a tela de login não mostra o menu; depois de entrar, cai no Hoje com o menu', async ({page}, info) => {
  await congelarRelogio(page);
  await page.goto('/#/entrar');
  await expect(page.getByRole('heading', {level: 1, name: 'Entrar'})).toBeVisible();
  await expect(page.getByText('Radar FR', {exact: true})).toBeVisible();
  await expect(page.getByRole('navigation')).toHaveCount(0);
  await expect(page.getByRole('button', {name: 'Abrir navegação'})).toHaveCount(0);
  await expect(page.getByRole('link', {name: 'Editais', exact: true})).toHaveCount(0);
  await expect(page.getByText(/^atualizado às /)).toHaveCount(0);

  // O botão aparece sem rolar (no celular a marca fica reduzida no topo) e nada passa da largura.
  await expect(page.getByRole('button', {name: 'Enviar código'})).toBeInViewport({ratio: 1});
  const largura = info.project.use.viewport?.width ?? 0;
  expect(await larguraDaPagina(page)).toBeLessThanOrEqual(largura);

  // Os dois passos, pelo teclado: e-mail e Enter, código e Enter.
  await page.getByLabel('E-mail').fill('tio@fr.com.br');
  await page.keyboard.press('Enter');
  const codigo = page.getByLabel('Código');
  await expect(codigo).toBeFocused();
  await codigo.fill('123456');
  await page.keyboard.press('Enter');

  await expect(page).toHaveURL(/#\/$/);
  await expect(page.getByRole('heading', {level: 1, name: 'Hoje'})).toBeVisible();
  const menu = await abrirMenu(page, info);
  await expect(menu.getByRole('link', {name: 'Editais', exact: true})).toBeVisible();
});

// O foco do teclado aparece: o campo e o botão ganham contorno ao receber o Tab.
test('o foco do teclado é visível no campo e no botão do login', async ({page}) => {
  await page.goto('/#/entrar');
  await expect(page.getByLabel('E-mail')).toBeVisible();
  await page.keyboard.press('Tab');
  await expect(page.getByLabel('E-mail')).toBeFocused();
  await page.keyboard.press('Tab');
  const botao = page.getByRole('button', {name: 'Enviar código'});
  await expect(botao).toBeFocused();
  const contorno = await botao.evaluate(b => {
    const estilo = getComputedStyle(b);
    return estilo.outlineStyle !== 'none' && parseFloat(estilo.outlineWidth) > 0;
  });
  expect(contorno, 'o botão focado pelo teclado tem contorno').toBe(true);
});
