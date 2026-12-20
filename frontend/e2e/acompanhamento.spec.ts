import {expect, type Page, type TestInfo, test} from '@playwright/test';
import {
  aba,
  abrirMenu,
  botao,
  escolherNoMenu,
  filaDoHoje,
  irPorHash,
  larguraDaPagina,
} from './linha';
import {congelarRelogio} from './relogio';

test.beforeEach(async ({page}) => {
  await congelarRelogio(page);
});

const coluna = (page: Page, nome: string) => page.getByRole('region', {name: nome, exact: true});
const cabeNaTela = async (page: Page, info: TestInfo, onde: string) =>
  expect(await larguraDaPagina(page), onde).toBeLessThanOrEqual(
    info.project.use.viewport?.width ?? 0,
  );

// Marca "Vamos participar" no primeiro edital da fila do Hoje e devolve o objeto dele. No
// desktop a triagem está na prévia; no celular a linha abre o edital e a triagem fica lá.
async function participarDoPrimeiro(page: Page, info: TestInfo): Promise<string> {
  await page.goto('/');
  const noCelular = info.project.name === 'celular';
  if (noCelular) await filaDoHoje(page).first().getByRole('link').click();
  const titulo = page.getByRole('heading', {level: noCelular ? 1 : 3}).first();
  await expect(titulo).toBeVisible();
  const objeto = await titulo.innerText();
  expect(objeto).not.toBe('');
  await botao(page, 'Vamos participar').click();
  await expect(botao(page, 'Vamos participar')).toHaveAttribute('aria-pressed', 'true');
  return objeto;
}

test('do Hoje ao Acompanhamento: proposta enviada pelo menu do cartão e checklist no edital', async ({
  page,
}, info) => {
  const objeto = await participarDoPrimeiro(page, info);

  const menu = await abrirMenu(page, info);
  await menu.getByRole('link', {name: 'Acompanhamento', exact: true}).click();
  await expect(page).toHaveURL(/#\/acompanhamento$/);
  await expect(page.getByRole('heading', {level: 1, name: 'Acompanhamento'})).toBeVisible();
  await expect(page.getByRole('region', {name: 'Próximos 7 dias'})).toBeVisible();

  // O cartão entra em "Vamos participar" e vai para "Proposta enviada" pelo menu dele.
  const cartao = (etapa: string) => coluna(page, etapa).getByRole('listitem').filter({hasText: objeto});
  await expect(cartao('Vamos participar')).toHaveCount(1);
  await cabeNaTela(page, info, 'quadro');
  // No container do CI o menu às vezes fechava antes do clique no item (o teste estourava os
  // 30 s esperando por ele): o apoio reabre o menu se isso acontecer, e para quando o cartão já
  // está na coluna nova.
  await escolherNoMenu(
    cartao('Vamos participar').getByRole('button', {name: /^Ações: /}),
    page.getByRole('menuitem', {name: 'Proposta enviada', exact: true}),
    cartao('Proposta enviada'),
  );
  await expect(cartao('Proposta enviada')).toHaveCount(1);
  await expect(cartao('Vamos participar')).toHaveCount(0);
  await expect(
    page.getByRole('region', {name: 'Notificações'}).getByText('Movido para Proposta enviada.'),
  ).toBeVisible();

  // A lista mostra a mesma coisa em tabela, com a escolha na URL, sem passar da largura.
  await page.getByRole('radio', {name: 'Lista', exact: true}).click();
  await expect(page).toHaveURL(/#\/acompanhamento\?visao=lista$/);
  const tabela = page.getByRole('table', {name: 'Editais acompanhados'});
  await expect(tabela.getByRole('row').filter({hasText: 'Proposta enviada'})).toHaveCount(1);
  await cabeNaTela(page, info, 'lista');

  // No edital, a etapa gravada trava a triagem e a aba Checklist guarda os itens.
  await tabela.getByRole('link').filter({hasText: objeto}).click();
  await expect(page).toHaveURL(/#\/edital\//);
  await expect(page.getByText('Desfaça a etapa antes de mudar a triagem')).toBeVisible();
  await expect(botao(page, 'Não vamos')).toBeDisabled();
  await aba(page, 'Checklist').click();
  await expect(page).toHaveURL(/aba=checklist/);
  await page.getByLabel('Novo item').fill('Certidão negativa de débitos');
  await botao(page, 'Adicionar item').click();
  const item = page.getByRole('checkbox', {name: 'Certidão negativa de débitos'});
  await expect(item).toBeVisible();
  await expect(page.getByText('0 de 1 pronto')).toBeVisible();
  await item.check();
  await expect(page.getByText('1 de 1 pronto')).toBeVisible();
  await cabeNaTela(page, info, 'checklist');

  // De volta ao quadro, o cartão mostra o progresso do checklist.
  await irPorHash(page, '#/acompanhamento');
  await expect(cartao('Proposta enviada').getByText('1 de 1 documento pronto')).toBeVisible();
});
