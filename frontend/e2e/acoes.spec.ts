import {expect, type Page, type TestInfo, test} from '@playwright/test';
import {
  aba,
  abrirMenu,
  botao,
  escolherNoMenu,
  filaDoHoje,
  irPorHash,
  larguraDaPagina,
  linksDaTabela,
  seletorDeLinha,
} from './linha';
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

/**
 * Sai da tela atual para `outra` (pelo hash: a fonte de exemplo fica na memória) e volta para
 * onde estava. O que só existia no estado da tela não sobrevive; o que foi gravado, sim.
 */
async function reabrir(page: Page, outra: string, tituloDaOutra: string): Promise<void> {
  const aqui = new URL(page.url()).hash;
  await irPorHash(page, outra);
  await expect(page.getByRole('heading', {level: 1, name: tituloDaOutra})).toBeVisible();
  await irPorHash(page, aqui);
  await expect(page).toHaveURL(url => url.hash === aqui);
}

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

/**
 * Adia por 7 dias (até 03/12) um edital da fila do Hoje que encerra a mais de 7 dias e devolve
 * o objeto dele e quantas linhas a fila tinha. No desktop é a tecla D no edital marcado, e a
 * tela fica no Hoje com o aviso; no celular (sem prévia) é o "Ver depois" do edital, e a tela
 * fica no edital, com "Adiado até 03/12" e "Desfazer".
 */
async function adiarUmDistante(page: Page, info: TestInfo): Promise<{objeto: string; antes: number}> {
  await page.goto('/');
  const longe = filaDoHoje(page).filter({hasText: ENCERRA_LONGE});
  await expect(longe.first()).toBeVisible();
  const antes = await filaDoHoje(page).count();
  let objeto: string;
  if (noCelular(info)) {
    const indice = await filaDoHoje(page).evaluateAll(
      (linhas, padrao) => linhas.findIndex(l => new RegExp(padrao).test(l.textContent ?? '')),
      ENCERRA_LONGE.source,
    );
    objeto = await abrirEditalDaFila(page, info, indice);
    await botao(page, 'Ver depois').click();
    await botao(page, '7 dias').click();
    await expect(page.getByText('Adiado até 03/12', {exact: true})).toBeVisible();
  } else {
    await longe.first().getByRole('button').first().click();
    const titulo = page.getByRole('heading', {level: 3});
    await expect(titulo).toBeVisible();
    objeto = await titulo.innerText();
    await page.keyboard.press('d');
    await expect(avisos(page).getByText('Adiado até 03/12.')).toBeVisible();
    await expect(avisos(page).getByRole('button', {name: 'Desfazer'})).toBeVisible();
  }
  expect(objeto).not.toBe('');
  return {objeto, antes};
}

/** Vai pelo menu para a lista de editais e abre a aba "Adiados". */
async function abrirAdiados(page: Page, info: TestInfo): Promise<void> {
  const menu = await abrirMenu(page, info);
  await menu.getByRole('link', {name: 'Editais', exact: true}).click();
  await aba(page, 'Adiados').click();
  await expect(page).toHaveURL(/#\/editais\?adiados=true$/);
}

test('ver depois pelo Hoje: o edital sai da fila e aparece na aba Adiados', async ({page}, info) => {
  const {objeto, antes} = await adiarUmDistante(page, info);
  if (noCelular(info)) {
    await cabe(page, info, 'edital adiado');
    await irPorHash(page, '#/');
  }
  await expect(filaDoHoje(page)).toHaveCount(antes - 1);
  await expect(filaDoHoje(page).filter({hasText: objeto})).toHaveCount(0);
  await cabe(page, info, 'hoje');

  await abrirAdiados(page, info);
  await expect(linksDaTabela(page)).toHaveCount(1);
  await expect(linksDaTabela(page).first()).toHaveText(objeto);
  await expect(page.getByText('adiado até 03/12', {exact: true})).toBeVisible();
  await cabe(page, info, 'aba Adiados');
});

test('"Desfazer" do ver depois devolve o edital à fila e ele some dos Adiados', async ({page}, info) => {
  const {objeto, antes} = await adiarUmDistante(page, info);
  if (noCelular(info)) {
    // No edital, o próprio controle desfaz e volta a oferecer o "Ver depois".
    await botao(page, 'Desfazer').click();
    await expect(botao(page, 'Ver depois')).toBeVisible();
    await expect(page.getByText(/^Adiado até/)).toHaveCount(0);
    await irPorHash(page, '#/');
  } else {
    // No Hoje a linha saiu da fila; o "Desfazer" do aviso a traz de volta.
    await expect(filaDoHoje(page)).toHaveCount(antes - 1);
    await avisos(page).getByRole('button', {name: 'Desfazer'}).click();
  }
  await expect(filaDoHoje(page)).toHaveCount(antes);
  await expect(filaDoHoje(page).filter({hasText: objeto})).toHaveCount(1);

  // Desfeito de verdade, não só na tela: a lista carregada de novo não tem nenhum adiado.
  await abrirAdiados(page, info);
  await expect(page.getByRole('heading', {name: 'Nenhum edital com esses filtros'})).toBeVisible();
  await expect(linksDaTabela(page)).toHaveCount(0);

  // E o Hoje, aberto de novo, continua com o edital na fila.
  const menu = await abrirMenu(page, info);
  await menu.getByRole('link', {name: 'Hoje', exact: true}).click();
  await expect(filaDoHoje(page)).toHaveCount(antes);
  await expect(filaDoHoje(page).filter({hasText: objeto})).toHaveCount(1);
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

  // Gravada de verdade: saindo do edital e voltando, ela continua lá.
  await reabrir(page, '#/saude', 'Saúde das coletas');
  await expect(anotacoes.getByText(TEXTO)).toBeVisible();

  await anotacoes.getByRole('button', {name: 'Apagar', exact: true}).click();
  const confirmacao = page.getByRole('alertdialog');
  await expect(confirmacao.getByText('Apagar a anotação?')).toBeVisible();
  await cabe(page, info, 'confirmar apagar');
  await confirmacao.getByRole('button', {name: 'Apagar', exact: true}).click();
  await expect(page.getByText(TEXTO)).toHaveCount(0);
  await expect(page.getByText(/^Nenhuma anotação ainda\./)).toBeVisible();

  // Apagada de verdade, não só na tela: saindo do edital e voltando, ela não está lá.
  await reabrir(page, '#/saude', 'Saúde das coletas');
  await expect(page.getByText(/^Nenhuma anotação ainda\./)).toBeVisible();
  await expect(page.getByText(TEXTO)).toHaveCount(0);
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
  await escolherNoMenu(seletorDeLinha(page), page.getByRole('option', {name: 'Todas as linhas'}));
  await page.getByRole('button', {name: /^Limpar/}).click();
  await expect(page).toHaveURL(/#\/editais\?ordenar=valor&sentido=desc$/);
  await expect(aba(page, 'Abertos')).toHaveAttribute('aria-current', 'true');
  await aba(page, 'Redes em SP').click();
  // O nome da visão aberta vai na URL, só para marcar a aba dela.
  await expect(page).toHaveURL(
    /#\/editais\?linha=redes&uf=SP&visao_salva=Redes\+em\+SP&ordenar=valor&sentido=desc$/,
  );
  await expect(seletorDeLinha(page)).toContainText('Redes');
  await expect(aba(page, 'Redes em SP')).toHaveAttribute('aria-current', 'true');
  await expect(linksDaTabela(page)).toHaveCount(filtradas);

  // Excluir pede confirmação e tira a aba; os filtros ficam.
  await botao(page, 'Excluir visão').click();
  await page.getByRole('alertdialog').getByRole('button', {name: 'Excluir', exact: true}).click();
  await expect(aba(page, 'Redes em SP')).toHaveCount(0);
  await expect(page).toHaveURL(/linha=redes&uf=SP/);

  // Excluída de verdade: saindo da lista e voltando, a aba não reaparece.
  await reabrir(page, '#/saude', 'Saúde das coletas');
  await expect(aba(page, 'Abertos')).toBeVisible();
  await expect(linksDaTabela(page).first()).toBeVisible();
  await expect(aba(page, 'Redes em SP')).toHaveCount(0);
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

  // Pelo teclado: a página escolhida com Enter. A paleta abre de novo e só então recebe o
  // texto: digitar antes de o campo ter o foco perdia as primeiras letras.
  await page.keyboard.press('Control+k');
  const busca = paleta.getByRole('combobox', {name: 'Buscar página ou edital'});
  await expect(busca).toBeVisible();
  await expect(busca).toBeFocused();
  await page.keyboard.type('diarios');
  await expect(busca).toHaveValue('diarios');
  await expect(paleta.getByRole('option')).toHaveCount(1);
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/#\/diarios$/);
});
