import {type ComponentType, lazy} from 'react';
import {Lista} from './paginas/Lista';
import {NaoEncontrada} from './paginas/NaoEncontrada';
import {Painel} from './paginas/Painel';

export type Rota = {
  caminho: string;
  nome: string;
  noMenu: boolean;
  /** Seção do menu lateral; sem grupo, o item fica no topo. `sistema` é a última seção. */
  grupo?: 'prospeccao' | 'sistema';
  /** Página inteira própria, sem o menu nem a paleta de comandos (o login). */
  semMoldura?: true;
  elemento: ComponentType;
};

// "Hoje" e a lista são a porta de entrada e vêm no pacote inicial (sem ida e volta a
// mais). Acompanhamento, detalhe, login, contratos a vencer, mercado, "Vai sair", diários, perfil
// e saúde viram pedaços próprios do build (import dinâmico): quem abre a lista não baixa os outros. O App põe o
// <Suspense> em volta.
const Acompanhamento = lazy(() =>
  import('./paginas/Acompanhamento').then(m => ({default: m.Acompanhamento})),
);
const Detalhe = lazy(() => import('./paginas/Detalhe').then(m => ({default: m.Detalhe})));
const VaiSair = lazy(() => import('./paginas/VaiSair').then(m => ({default: m.VaiSair})));
const Entrar = lazy(() => import('./paginas/Entrar').then(m => ({default: m.Entrar})));
const ContratosAVencer = lazy(() =>
  import('./paginas/ContratosAVencer').then(m => ({default: m.ContratosAVencer})),
);
const Mercado = lazy(() => import('./paginas/Mercado').then(m => ({default: m.Mercado})));
const Diarios = lazy(() => import('./paginas/Diarios').then(m => ({default: m.Diarios})));
const Perfil = lazy(() => import('./paginas/Perfil').then(m => ({default: m.Perfil})));
const Saude = lazy(() => import('./paginas/Saude').then(m => ({default: m.Saude})));

// Lista fechada das rotas. É o único arquivo que importa páginas e também alimenta o menu
// lateral do Shell, na ordem em que aparecem aqui: os sem `grupo` no topo, os de
// `prospeccao` na seção Prospecção e os de `sistema` na seção Sistema, no fim. Rota nova só
// com pedido explícito.
export const rotas: readonly Rota[] = [
  {caminho: '/', nome: 'Hoje', noMenu: true, elemento: Painel},
  {caminho: '/editais', nome: 'Editais', noMenu: true, elemento: Lista},
  // O que foi marcado, por etapa: da avaliação ao resultado.
  {caminho: '/acompanhamento', nome: 'Acompanhamento', noMenu: true, elemento: Acompanhamento},
  {caminho: '/edital/:id', nome: 'Edital', noMenu: false, elemento: Detalhe},
  {caminho: '/vai-sair', nome: 'Vai sair', noMenu: true, grupo: 'prospeccao', elemento: VaiSair},
  {
    caminho: '/contratos',
    nome: 'Contratos a vencer',
    noMenu: true,
    grupo: 'prospeccao',
    elemento: ContratosAVencer,
  },
  {caminho: '/mercado', nome: 'Mercado', noMenu: true, grupo: 'prospeccao', elemento: Mercado},
  // Avisos dos diários oficiais (Querido Diário).
  {
    caminho: '/diarios',
    nome: 'Diários oficiais',
    noMenu: true,
    grupo: 'prospeccao',
    elemento: Diarios,
  },
  // Os dados da empresa com que cada edital é comparado (moram no banco e são editados aqui).
  {caminho: '/perfil', nome: 'Perfil da empresa', noMenu: true, grupo: 'sistema', elemento: Perfil},
  // Se cada fonte foi lida e de quando é o dado (o selo do rodapé do menu também leva aqui).
  {caminho: '/saude', nome: 'Saúde das coletas', noMenu: true, grupo: 'sistema', elemento: Saude},
  // Quem ainda não entrou não vê o menu: a tela de login ocupa a página inteira.
  {caminho: '/entrar', nome: 'Entrar', noMenu: false, semMoldura: true, elemento: Entrar},
  // Captura todo o resto (fica por último, fora do menu).
  {caminho: '*', nome: 'Página não encontrada', noMenu: false, elemento: NaoEncontrada},
];
