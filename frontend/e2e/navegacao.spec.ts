import {expect, test} from '@playwright/test';
import exemplo from '../src/dados/exemplo.json' with {type: 'json'};
import {aba, confereListaDeRedes, linksDaTabela} from './linha';
import {congelarRelogio} from './relogio';

const AGORA = new Date('2026-11-26T12:00:00-03:00');

test('abre um edital filtrado e a trilha volta com o filtro', async ({page}) => {
  await congelarRelogio(page);
  await page.goto('/#/editais');
  await expect(page.getByRole('heading', {level: 1, name: 'Editais'})).toBeVisible();

  await page.getByRole('button', {name: 'Redes'}).click();
  await expect(page).toHaveURL(/#\/editais\?linha=redes$/);

  // A primeira linha filtrada é o primeiro aberto com a linha "redes" da fixture (já em ordem
  // de prazo). Esperar por ela evita agir sobre a tabela ainda sem filtro.
  const edital = exemplo.editais.find(
    e =>
      e.linhas.includes('redes') &&
      e.situacao_normalizada === 'aberta' &&
      e.data_encerramento_proposta !== null &&
      new Date(`${e.data_encerramento_proposta}-03:00`) > AGORA,
  );
  expect(edital, 'há edital de redes aberto na fixture').toBeDefined();
  const primeiro = linksDaTabela(page).first();
  await expect(primeiro).toHaveText(edital?.objeto ?? '');
  await primeiro.click();

  // O título do edital é o objeto; o órgão fica na trilha.
  await expect(page).toHaveURL(/#\/edital\//);
  await expect(page.getByRole('heading', {level: 1, name: edital?.objeto})).toBeVisible();
  const trilha = page.getByRole('navigation', {name: 'Caminho'});
  await expect(trilha.getByText(edital?.orgao_nome ?? '')).toBeVisible();

  // Trocar de aba não se mistura com o filtro da lista.
  await aba(page, 'Planilha').click();
  await expect(page).toHaveURL(/aba=planilha/);

  await trilha.getByRole('link', {name: 'Editais'}).click();
  await confereListaDeRedes(page);
});

test('as páginas de prospecção são ligadas por abas', async ({page}) => {
  await congelarRelogio(page);
  await page.goto('/#/vai-sair');
  await expect(page.getByRole('heading', {level: 1, name: 'Vai sair'})).toBeVisible();
  await aba(page, 'Mercado', 'link').click();
  await expect(page).toHaveURL(/#\/mercado$/);
  await expect(page.getByRole('heading', {level: 1, name: 'Mercado'})).toBeVisible();
  await expect(aba(page, 'Mercado', 'link')).toHaveAttribute('aria-current', /true|page/);
});
