import {type ComponentType, lazy} from 'react';
import {Lista} from './paginas/Lista';
import {NaoEncontrada} from './paginas/NaoEncontrada';
import {Painel} from './paginas/Painel';

export type Rota = {
  caminho: string;
  nome: string;
  noMenu: boolean;
  elemento: ComponentType;
};

// O painel e a lista são a porta de entrada e vêm no pacote inicial (sem ida e volta a
// mais). Detalhe, login, contratos a vencer, mercado, "Vai sair" e diários viram pedaços
// próprios do build (import dinâmico): quem abre a lista não baixa os outros. O App põe o
// <Suspense> em volta.
const Detalhe = lazy(() => import('./paginas/Detalhe').then(m => ({default: m.Detalhe})));
const VaiSair = lazy(() => import('./paginas/VaiSair').then(m => ({default: m.VaiSair})));
const Entrar = lazy(() => import('./paginas/Entrar').then(m => ({default: m.Entrar})));
const ContratosAVencer = lazy(() =>
  import('./paginas/ContratosAVencer').then(m => ({default: m.ContratosAVencer})),
);
const Mercado = lazy(() => import('./paginas/Mercado').then(m => ({default: m.Mercado})));
const Diarios = lazy(() => import('./paginas/Diarios').then(m => ({default: m.Diarios})));

// Lista fechada das rotas da v1. É o único arquivo que importa páginas e
// também alimenta o menu do Shell. Rota nova só com pedido explícito.
export const rotas: readonly Rota[] = [
  {caminho: '/', nome: 'Painel', noMenu: true, elemento: Painel},
  {caminho: '/editais', nome: 'Editais', noMenu: true, elemento: Lista},
  {caminho: '/contratos', nome: 'Contratos a vencer', noMenu: true, elemento: ContratosAVencer},
  {caminho: '/mercado', nome: 'Mercado', noMenu: true, elemento: Mercado},
  {caminho: '/edital/:id', nome: 'Edital', noMenu: false, elemento: Detalhe},
  {caminho: '/vai-sair', nome: 'Vai sair', noMenu: true, elemento: VaiSair},
  {caminho: '/entrar', nome: 'Entrar', noMenu: false, elemento: Entrar},
  // Avisos dos diários oficiais (Querido Diário): fora do menu, com link no painel.
  {caminho: '/diarios', nome: 'Diários oficiais', noMenu: false, elemento: Diarios},
  // Captura todo o resto (fica por último, fora do menu).
  {caminho: '*', nome: 'Página não encontrada', noMenu: false, elemento: NaoEncontrada},
];
