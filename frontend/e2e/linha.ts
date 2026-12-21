import {expect, type Locator, type Page, type TestInfo} from '@playwright/test';

/** O menu lateral; no celular ele mora na gaveta, que é aberta antes. */
export async function abrirMenu(page: Page, info: TestInfo): Promise<Locator> {
  if (info.project.name === 'celular')
    await page.getByRole('button', {name: 'Abrir navegação'}).click();
  return page.getByRole('navigation').filter({hasText: 'Prospecção'});
}

/** Um botão pelo nome exato. */
export const botao = (page: Page, nome: string): Locator =>
  page.getByRole('button', {name: nome, exact: true});

export const larguraDaPagina = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth);

/** Troca só o hash: a fonte de exemplo fica na memória, com o que o teste gravou. */
export const irPorHash = async (page: Page, hash: string) => {
  await page.evaluate(h => {
    window.location.hash = h;
  }, hash);
};

// Larguras de celular em que cada linha de botões precisa caber numa linha só.
export const LARGURAS_CELULAR = [390, 360] as const;

/** As linhas da fila do "Hoje" (os itens de lista do conteúdo, fora do menu). */
export const filaDoHoje = (page: Page): Locator => page.getByRole('main').getByRole('listitem');

/** Os links dos editais na tabela da lista (o objeto de cada linha). */
export const linksDaTabela = (page: Page): Locator =>
  page.getByRole('table', {name: 'Editais'}).getByRole('link');

/** O seletor de linha de serviço da barra de filtros. */
export const seletorDeLinha = (page: Page): Locator =>
  page.getByRole('combobox', {name: 'Linha de serviço'});

/** A lista aberta com o filtro de linha "Redes" na URL e o seletor de linha mostrando-o. */
export async function confereListaDeRedes(page: Page): Promise<void> {
  await expect(page).toHaveURL(/#\/editais\?linha=redes$/);
  await expect(page.getByRole('heading', {level: 1, name: 'Editais'})).toBeVisible();
  await expect(seletorDeLinha(page)).toContainText('Redes');
}

/** Uma aba (da lista, do edital ou da prospecção); as abas-link da prospecção são links. */
export const aba = (page: Page, nome: string, papel: 'button' | 'link' = 'button'): Locator =>
  page.getByRole('navigation', {name: 'Guias'}).getByRole(papel, {name: nome, exact: true});

// Cada clique do `escolherNoMenu` tem prazo curto próprio: quem decide se tenta de novo é o
// laço, não os 30 s do teste.
const PRAZO_DO_CLIQUE = {timeout: 2_000};

/**
 * Clica na `opcao` do menu que o `gatilho` abre. A página ainda pode estar chegando (uma carga
 * ou um aviso que some redesenha a tela) e isso fecha o menu recém-aberto: reabre se ele fechou.
 *
 * `feito` é o que a escolha deixa na tela e que não estava lá antes (o cartão na coluna nova).
 * Com ele, cada volta começa conferindo o resultado: se o clique já pegou e o gatilho nem
 * existe mais (o cartão mudou de coluna), acabou, em vez de esperar por um gatilho que não
 * volta.
 */
export async function escolherNoMenu(
  gatilho: Locator,
  opcao: Locator,
  feito?: Locator,
): Promise<void> {
  await expect(async () => {
    if (feito !== undefined && (await feito.isVisible())) return;
    if (!(await opcao.isVisible())) await gatilho.click(PRAZO_DO_CLIQUE);
    await opcao.click(PRAZO_DO_CLIQUE);
    if (feito !== undefined) await expect(feito).toBeVisible(PRAZO_DO_CLIQUE);
  }).toPass({timeout: 20_000});
}

/** Escolhe um critério no seletor "Ordem" (do Hoje ou da lista). */
export async function ordenarPor(page: Page, criterio: string): Promise<void> {
  const seletor = page.getByRole('combobox', {name: 'Ordem'});
  const opcao = page.getByRole('option', {name: `Ordem: ${criterio}`});
  // A fila ou a tabela recarregam depois da preferência: espera o conteúdo antes de abrir.
  await expect(page.getByText(/^encerra/).first()).toBeVisible();
  await escolherNoMenu(seletor, opcao);
  await expect(seletor).toContainText(`Ordem: ${criterio}`);
}

// Os botões ficam numa linha só (mesmo topo, com 1 px de folga), cada um com pelo menos
// 44 x 44 px na caixa do próprio elemento, e a página não rola para o lado.
export async function confereUmaLinha(page: Page, botoes: Locator[], onde: string): Promise<void> {
  const caixas = [];
  for (const botao of botoes) {
    await expect(botao, onde).toBeVisible();
    const caixa = await botao.boundingBox();
    expect(caixa, onde).not.toBeNull();
    caixas.push(caixa ?? {x: 0, y: 0, width: 0, height: 0});
  }
  for (const [i, caixa] of caixas.entries()) {
    expect(caixa.height, `${onde}: altura do botão ${i + 1}`).toBeGreaterThanOrEqual(44);
    expect(caixa.width, `${onde}: largura do botão ${i + 1}`).toBeGreaterThanOrEqual(44);
    expect(
      Math.abs(caixa.y - caixas[0].y),
      `${onde}: botão ${i + 1} na mesma linha`,
    ).toBeLessThanOrEqual(1);
  }
  const [rolagem, janela] = await page.evaluate(() => [
    document.documentElement.scrollWidth,
    window.innerWidth,
  ]);
  expect(rolagem, `${onde}: sem rolagem lateral`).toBeLessThanOrEqual(janela);
}
