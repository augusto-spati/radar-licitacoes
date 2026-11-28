import {expect, type Locator, type Page} from '@playwright/test';

// Larguras de celular em que cada linha de botões precisa caber numa linha só.
export const LARGURAS_CELULAR = [390, 360] as const;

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
