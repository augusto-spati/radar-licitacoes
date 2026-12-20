import {expect, type Page, type TestInfo, test} from '@playwright/test';
import {aba, abrirMenu, botao, filaDoHoje, irPorHash, larguraDaPagina, linksDaTabela} from './linha';
import {congelarRelogio} from './relogio';

test.beforeEach(async ({page}) => {
  await congelarRelogio(page);
});

const noCelular = (info: TestInfo) => info.project.name === 'celular';
const cabe = async (page: Page, info: TestInfo, onde: string) =>
  expect(await larguraDaPagina(page), onde).toBeLessThanOrEqual(
    info.project.use.viewport?.width ?? 0,
  );
const avisos = (page: Page) => page.getByRole('region', {name: 'Notificações'});
// Encerra a mais de 7 dias: adiado, sai da fila (quem encerra antes continua nela, com o selo).
const ENCERRA_LONGE = /encerra em (8|9|\d\d) dias/;

// Abre o edital dessa linha da fila do Hoje e devolve o objeto dele (o título da página). No
// desktop a linha só marca o edital, e a prévia tem o link para a página inteira.
async function abrirEditalDaFila(page: Page, info: TestInfo, indice: number): Promise<string> {
  const linha = filaDoHoje(page).nth(indice);
  if (noCelular(info)) await linha.getByRole('link').click();
  else {
    await linha.getByRole('button').first().click();
    await page.getByRole('link', {name: 'Abrir edital completo'}).click();
  }
  await expect(page).toHaveURL(/#\/edital\//);
  const titulo = page.getByRole('heading', {level: 1});
  await expect(titulo).toBeVisible();
  return titulo.innerText();
}

test('ver depois pelo Hoje: o edital sai da fila e aparece na aba Adiados', async ({page}, info) => {
  await page.goto('/');
  const longe = filaDoHoje(page).filter({hasText: ENCERRA_LONGE});
  await expect(longe.first()).toBeVisible();
  const antes = await filaDoHoje(page).count();
  let objeto: string;
  if (noCelular(info)) {
    // Sem prévia no celular: o "Ver depois" fica no edital.
    const indice = await filaDoHoje(page).evaluateAll(
      (linhas, padrao) => linhas.findIndex(l => new RegExp(padrao).test(l.textContent ?? '')),
      ENCERRA_LONGE.source,
    );
    objeto = await abrirEditalDaFila(page, info, indice);
    await botao(page, 'Ver depois').click();
    await botao(page, '7 dias').click();
    await expect(page.getByText('Adiado até 03/12', {exact: true})).toBeVisible();
    await cabe(page, info, 'edital adiado');
    await irPorHash(page, '#/');
  } else {
    // No desktop, a tecla D adia por 7 dias o edital marcado, com aviso e "Desfazer".
    await longe.first().getByRole('button').first().click();
    const titulo = page.getByRole('heading', {level: 3});
    await expect(titulo).toBeVisible();
    objeto = await titulo.innerText();
    await page.keyboard.press('d');
    await expect(avisos(page).getByText('Adiado até 03/12.')).toBeVisible();
    await expect(avisos(page).getByRole('button', {name: 'Desfazer'})).toBeVisible();
  }
  expect(objeto).not.toBe('');
  await expect(filaDoHoje(page)).toHaveCount(antes - 1);
  await expect(filaDoHoje(page).filter({hasText: objeto})).toHaveCount(0);
  await cabe(page, info, 'hoje');

  const menu = await abrirMenu(page, info);
  await menu.getByRole('link', {name: 'Editais', exact: true}).click();
  await aba(page, 'Adiados').click();
  await expect(page).toHaveURL(/#\/editais\?adiados=true$/);
  await expect(linksDaTabela(page)).toHaveCount(1);
  await expect(linksDaTabela(page).first()).toHaveText(objeto);
  await expect(page.getByText('adiado até 03/12', {exact: true})).toBeVisible();
  await cabe(page, info, 'aba Adiados');
});

test('anotar num edital e apagar a anotação', async ({page}, info) => {
  await page.goto('/');
  await abrirEditalDaFila(page, info, 0);
  const TEXTO = 'Pedir o atestado de capacidade técnica até sexta';
  await page.getByLabel('Nova anotação').fill(TEXTO);
  await botao(page, 'Anotar').click();
  const anotacoes = page.getByRole('list', {name: 'Anotações do edital'});
  await expect(anotacoes.getByRole('listitem')).toHaveCount(1);
  await expect(anotacoes.getByText(TEXTO)).toBeVisible();
  await expect(page.getByLabel('Nova anotação')).toHaveValue('');
  await cabe(page, info, 'anotação');

  await anotacoes.getByRole('button', {name: 'Apagar', exact: true}).click();
  const confirmacao = page.getByRole('alertdialog');
  await expect(confirmacao.getByText('Apagar a anotação?')).toBeVisible();
  await cabe(page, info, 'confirmar apagar');
  await confirmacao.getByRole('button', {name: 'Apagar', exact: true}).click();
  await expect(page.getByText(TEXTO)).toHaveCount(0);
  await expect(page.getByText(/^Nenhuma anotação ainda\./)).toBeVisible();
});

test('salvar uma visão filtrada e reabrir por ela', async ({page}, info) => {
  await page.goto('/#/editais?linha=redes&uf=SP&ordenar=valor&sentido=desc');
  await expect(linksDaTabela(page).first()).toBeVisible();
  const filtradas = await linksDaTabela(page).count();
  await botao(page, 'Salvar visão').click();
  const dialogo = page.getByRole('dialog', {name: 'Salvar visão'});
  await dialogo.getByLabel('Nome da visão').fill('Redes em SP');
  await cabe(page, info, 'salvar visão');
  await dialogo.getByRole('button', {name: 'Salvar', exact: true}).click();
  await expect(dialogo).toHaveCount(0);
  await expect(aba(page, 'Redes em SP')).toHaveAttribute('aria-current', 'true');
  await cabe(page, info, 'visão salva');

  // Tira os filtros: a aba da visão desmarca, e clicar nela os traz de volta.
  await botao(page, 'Todas').click();
  await page.getByRole('button', {name: /^Limpar/}).click();
  await expect(page).toHaveURL(/#\/editais\?ordenar=valor&sentido=desc$/);
  await expect(aba(page, 'Abertos')).toHaveAttribute('aria-current', 'true');
  await aba(page, 'Redes em SP').click();
  await expect(page).toHaveURL(/#\/editais\?linha=redes&uf=SP&ordenar=valor&sentido=desc$/);
  await expect(botao(page, 'Redes')).toHaveAttribute('aria-pressed', 'true');
  await expect(aba(page, 'Redes em SP')).toHaveAttribute('aria-current', 'true');
  await expect(linksDaTabela(page)).toHaveCount(filtradas);

  // Excluir pede confirmação e tira a aba; os filtros ficam.
  await botao(page, 'Excluir visão').click();
  await page.getByRole('alertdialog').getByRole('button', {name: 'Excluir', exact: true}).click();
  await expect(aba(page, 'Redes em SP')).toHaveCount(0);
  await expect(page).toHaveURL(/linha=redes&uf=SP/);
});

test('Ctrl K abre a paleta de comandos, busca um edital e vai para ele', async ({page}, info) => {
  await page.goto('/#/saude');
  await expect(page.getByRole('heading', {level: 1, name: 'Saúde das coletas'})).toBeVisible();
  await page.keyboard.press('Control+k');
  const paleta = page.getByRole('dialog', {name: 'Ir para'});
  await expect(paleta).toBeVisible();
  // Sem busca, as páginas do menu.
  await expect(paleta.getByRole('option', {name: 'Acompanhamento', exact: true})).toBeVisible();
  await cabe(page, info, 'paleta');

  await page.keyboard.type('patrocinio paulista');
  const achado = paleta.getByRole('option').filter({hasText: 'PATROCINIO PAULISTA'});
  await expect(achado).toHaveCount(1);
  await expect(paleta.getByRole('option')).toHaveCount(1);
  await cabe(page, info, 'paleta com busca');
  await achado.click();
  await expect(paleta).toBeHidden();
  await expect(page).toHaveURL(/#\/edital\//);
  await expect(page.getByRole('heading', {level: 1})).toContainText('PATROCÍNIO PAULISTA');

  // Pelo teclado: a página escolhida com Enter.
  await page.keyboard.press('Control+k');
  await page.keyboard.type('diarios');
  await expect(paleta.getByRole('option')).toHaveCount(1);
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/#\/diarios$/);
});
