import {expect, test, type Page} from '@playwright/test';
import {LARGURAS_CELULAR, aba, confereUmaLinha, filaDoHoje, linksDaTabela} from './linha';
import {congelarRelogio} from './relogio';

test.beforeEach(async ({page}) => {
  await congelarRelogio(page);
});

const botao = (page: Page, nome: string) => page.getByRole('button', {name: nome, exact: true});

// Abre o "Hoje" e devolve o objeto do edital marcado na fila (o da prévia; nunca vazio).
const abrirHoje = async (page: Page) => {
  await page.goto('/');
  const titulo = page.getByRole('heading', {level: 3}).first();
  await expect(titulo).toBeVisible();
  const objeto = await titulo.innerText();
  expect(objeto).not.toBe('');
  return objeto;
};

// A triagem do "Hoje" fica na prévia, que só existe com a tela larga.
const soNoDesktop = (projeto: string) =>
  test.skip(projeto === 'celular', 'no celular a triagem fica no edital');

test('Vamos participar mostra o estado e quem, e a linha segue na fila', async ({page}, info) => {
  soNoDesktop(info.project.name);
  const objeto = await abrirHoje(page);
  await botao(page, 'Vamos participar').click();
  await expect(botao(page, 'Vamos participar')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByText(/^Vamos participar \(local\)/).first()).toBeVisible();
  // A linha triada fica onde estava até a próxima carga.
  await expect(filaDoHoje(page).filter({hasText: objeto})).toHaveCount(1);
});

test('Não vamos some da fila, Desfazer traz de volta', async ({page}, info) => {
  soNoDesktop(info.project.name);
  const objeto = await abrirHoje(page);
  await botao(page, 'Não vamos').click();
  await expect(filaDoHoje(page).filter({hasText: objeto})).toHaveCount(0);

  // O aviso é em português, inclusive o botão de fechar do Astryx.
  const avisos = page.getByRole('region', {name: 'Notificações'});
  await expect(avisos.getByText('Marcado como Não vamos.')).toBeVisible();
  await expect(avisos.getByRole('button', {name: /dismiss|notification/i})).toHaveCount(0);
  await expect(avisos.getByRole('button', {name: /fechar|dispensar/i})).toHaveCount(1);

  await botao(page, 'Desfazer').click();
  await expect(filaDoHoje(page).filter({hasText: objeto})).toHaveCount(1);
});

test('atalhos: J anda na fila e N descarta o edital marcado', async ({page}, info) => {
  soNoDesktop(info.project.name);
  const primeiro = await abrirHoje(page);
  await page.keyboard.press('j');
  const titulo = page.getByRole('heading', {level: 3}).first();
  await expect(titulo).not.toHaveText(primeiro);
  const segundo = await titulo.innerText();
  await page.keyboard.press('n');
  await expect(filaDoHoje(page).filter({hasText: segundo})).toHaveCount(0);
  await expect(filaDoHoje(page).filter({hasText: primeiro})).toHaveCount(1);
});

test('lista: Não vamos em lote some e a aba Descartados traz de volta', async ({page}) => {
  await page.goto('/#/editais');
  const links = linksDaTabela(page);
  await expect(links.first()).toBeVisible();
  const objeto = await links.first().innerText();
  const tabela = page.getByRole('table', {name: 'Editais'});
  // A primeira caixa é a de "selecionar todos"; a segunda é a da primeira linha.
  await tabela.getByRole('checkbox').nth(1).check();
  await page.getByRole('toolbar', {name: 'Triagem em lote'}).getByRole('button', {name: 'Não vamos'}).click();
  await expect(links.filter({hasText: objeto})).toHaveCount(0);

  await aba(page, 'Descartados').click();
  await expect(page).toHaveURL(/triagem=nao_vamos/);
  await expect(links.filter({hasText: objeto})).toHaveCount(1);
});

// Alvo de toque de 44 px: o botão desenhado (a caixa do elemento) tem pelo menos 44 x 44 px,
// sem depender da faixa invisível do Astryx. No celular a triagem fica no edital: Avaliando,
// Vamos participar e Não vamos numa linha só em 390 e 360 px, sem rolagem lateral.
test.describe('botões de triagem no celular, com toque', () => {
  test.use({hasTouch: true, isMobile: true});

  test('os três botões de triagem numa linha só, com 44 x 44 px', async ({page}, info) => {
    test.skip(info.project.name !== 'celular', 'só o celular emula toque');
    for (const largura of LARGURAS_CELULAR) {
      await page.setViewportSize({width: largura, height: 844});
      await page.goto('/');
      expect(await page.evaluate(() => matchMedia('(pointer: coarse)').matches)).toBe(true);
      // Sem prévia, a linha da fila é o link para o edital.
      await filaDoHoje(page).first().getByRole('link').click();
      await expect(page).toHaveURL(/#\/edital\//);
      const botoes = ['Avaliando', 'Vamos participar', 'Não vamos'].map(nome => botao(page, nome));
      await confereUmaLinha(page, botoes, `edital em ${largura} px`);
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

test('cada contador do Hoje, depois de triar, leva a uma Lista com o mesmo número', async ({
  page,
}, info) => {
  soNoDesktop(info.project.name);
  await abrirHoje(page);
  const antes = await lerContadores(page);
  const abertosAntes = antes.find(a => a.rotulo.endsWith('abertos ao todo'))!.numero;

  // Avaliando no primeiro da fila e Não vamos no segundo; depois o Hoje carrega de novo.
  await botao(page, 'Avaliando').click();
  await expect(botao(page, 'Avaliando')).toHaveAttribute('aria-pressed', 'true');
  await page.keyboard.press('j');
  await expect(botao(page, 'Avaliando')).toHaveAttribute('aria-pressed', 'false');
  await botao(page, 'Não vamos').click();
  await expect(
    page.getByRole('region', {name: 'Notificações'}).getByText('Marcado como Não vamos.'),
  ).toBeVisible();
  await irPorHash(page, '#/editais');
  await expect(page.getByRole('heading', {level: 1, name: 'Editais'})).toBeVisible();
  await irPorHash(page, '#/');

  const alvos = await lerContadores(page);
  // O descartado saiu dos abertos: a triagem está valendo nesta carga.
  expect(alvos.find(a => a.rotulo.endsWith('abertos ao todo'))!.numero).toBe(abertosAntes - 1);
  for (const {rotulo, numero, href} of alvos) {
    await irPorHash(page, href.replace(/^#?/, '#'));
    await expect(page.getByRole('heading', {level: 1, name: 'Editais'})).toBeVisible();
    // A tabela pagina de 25 em 25: o total carregado está na frase acima dela.
    if (numero === 0) await expect(linksDaTabela(page), rotulo).toHaveCount(0);
    else await expect(page.getByText(`só os ${numero} editais carregados`), rotulo).toBeVisible();
    await irPorHash(page, '#/');
    await expect(page.getByRole('link', {name: /abertos ao todo$/})).toBeVisible();
  }
});
