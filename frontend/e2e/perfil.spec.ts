import {expect, test} from '@playwright/test';
import {abrirMenu, botao, larguraDaPagina} from './linha';
import {congelarRelogio} from './relogio';

test.beforeEach(({page}) => congelarRelogio(page));

test('Perfil da empresa: abre pelo menu, salva o capital social e avisa do recálculo', async ({page}, info) => {
  const largura = info.project.use.viewport?.width ?? 0;
  await page.goto('/');
  const menu = await abrirMenu(page, info);
  await menu.getByRole('link', {name: 'Perfil da empresa', exact: true}).click();
  await expect(page).toHaveURL(/#\/perfil$/);
  await expect(page.getByRole('heading', {level: 1, name: 'Perfil da empresa'})).toBeVisible();

  // A pendência do exemplo (a análise pede a subcontratação, que o perfil não informa) e o
  // atalho, que leva à seção onde ela é preenchida.
  const pendencias = page.getByRole('region', {
    name: 'O que os editais abertos pedem e a FR ainda não informou',
  });
  await expect(pendencias.getByText('Subcontratação', {exact: true})).toBeVisible();
  await expect(pendencias.getByText('1 edital', {exact: true})).toBeVisible();
  await botao(page, 'Preencher em Garantia e condições').click();
  await expect(
    page.getByRole('heading', {
      level: 2,
      name: 'Garantia, visita técnica, consórcio e subcontratação',
    }),
  ).toBeFocused();
  expect(await larguraDaPagina(page), 'formulário').toBeLessThanOrEqual(largura);

  // Sem alteração não há o que salvar.
  const salvar = botao(page, 'Salvar');
  await expect(salvar).toBeDisabled();
  const capital = page.getByRole('textbox', {name: 'Capital social (R$)'});
  await expect(capital).toHaveValue('1.000.000');
  await capital.fill('2.345.678,90');
  await expect(page.getByText('Alterações não salvas')).toBeVisible();
  await salvar.click();

  await expect(page.getByText('Perfil salvo')).toBeVisible();
  await expect(
    page.getByText('Os vereditos dos editais serão recalculados na próxima análise, às 09:00.'),
  ).toBeVisible();
  await expect(capital).toHaveValue('2.345.678,90');
  await expect(page.getByText(/^Última alteração: local, /)).toBeVisible();
  await expect(salvar).toBeDisabled();
  expect(await larguraDaPagina(page), 'depois de salvar').toBeLessThanOrEqual(largura);
});

test('Perfil da empresa: a lista de atestados cabe na tela e aceita um atestado novo', async ({page}, info) => {
  await page.goto('/#/perfil');
  const atestados = page.getByRole('group', {name: 'Atestados técnicos'});
  await expect(atestados.getByRole('listitem')).toHaveCount(3);
  await botao(page, 'Adicionar atestado').click();
  await expect(atestados.getByRole('listitem')).toHaveCount(4);
  const novo = atestados.getByRole('listitem').nth(3);
  await novo.getByRole('textbox', {name: /^Serviço atestado/}).fill('Cadastro de redes (exemplo)');
  await novo.getByRole('textbox', {name: /^Quantidade/}).fill('120,5');
  await expect(botao(page, 'Salvar')).toBeEnabled();
  expect(await larguraDaPagina(page)).toBeLessThanOrEqual(info.project.use.viewport?.width ?? 0);
});

test('a paleta de comandos oferece o Perfil da empresa', async ({page}) => {
  await page.goto('/');
  await expect(page.getByRole('heading', {level: 1})).toBeVisible();
  await page.keyboard.press('Control+k');
  const paleta = page.getByRole('dialog', {name: 'Ir para'});
  await page.keyboard.type('perfil');
  await paleta.getByRole('option', {name: 'Perfil da empresa', exact: true}).click();
  await expect(page).toHaveURL(/#\/perfil$/);
});

test('Perfil da empresa: sair pelo menu com alteração não salva pede confirmação', async ({page}, info) => {
  await page.goto('/#/perfil');
  const capital = page.getByRole('textbox', {name: 'Capital social (R$)'});
  await capital.fill('9.999');
  const pergunta = page.getByText('Sair sem salvar?');
  const irParaEditais = async () => {
    const menu = await abrirMenu(page, info);
    await menu.getByRole('link', {name: 'Editais', exact: true}).click();
  };

  // Ficar: o endereço volta para o perfil e o que foi digitado continua lá.
  await irParaEditais();
  await expect(pergunta).toBeVisible();
  expect(await larguraDaPagina(page), 'diálogo').toBeLessThanOrEqual(
    info.project.use.viewport?.width ?? 0,
  );
  await botao(page, 'Continuar editando').click();
  await expect(pergunta).toBeHidden();
  await expect(page).toHaveURL(/#\/perfil$/);
  await expect(capital).toHaveValue('9.999');

  // Sair: a página pedida abre.
  await irParaEditais();
  await expect(pergunta).toBeVisible();
  await botao(page, 'Sair sem salvar').click();
  await expect(page).toHaveURL(/#\/editais$/);
  await expect(page.getByRole('heading', {level: 1, name: 'Editais'})).toBeVisible();
});
