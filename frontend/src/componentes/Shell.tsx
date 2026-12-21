import type {ReactNode} from 'react';
import {useLocation} from 'react-router';
import {AppShell} from '@astryxdesign/core/AppShell';
import {Link} from '@astryxdesign/core/Link';
import {SideNav, SideNavHeading, SideNavItem, SideNavSection} from '@astryxdesign/core/SideNav';
import {HStack} from '@astryxdesign/core/Stack';
import {useFonte} from '../dados/FonteContext';
import {formatarHora} from '../dados/formatos';
import type {Status} from '../dados/tipos';
import {type Carga, useCarga} from '../dados/useCarga';
import {type Rota, rotas} from '../rotas';

type Props = {children: ReactNode};

// Selo de atualização: lê o status da fonte uma vez, ao abrir o app, e leva à Saúde das
// coletas. Falha ao ler o status não é "sem atualização": mostra só o travessão.
function textoDoSelo(carga: Carga<Status>): string | null {
  if (carga.estado === 'carregando') return null;
  if (carga.estado === 'erro') return '—';
  const em = carga.dados.atualizado_em;
  return em === null ? 'sem atualização' : `atualizado às ${formatarHora(em)}`;
}

function Selo() {
  const fonte = useFonte();
  const {carga} = useCarga(() => fonte.status(), 'status');
  const texto = textoDoSelo(carga);
  if (texto === null) return null;
  return (
    // O rodapé do menu não tem o recuo dos itens: os 8 px daqui alinham o selo com o texto deles.
    <HStack paddingInline={2}>
      <Link href="/saude" type="supporting" color="secondary">
        {texto}
      </Link>
    </HStack>
  );
}

const noMenu = rotas.filter(rota => rota.noMenu);
const principais = noMenu.filter(rota => rota.grupo === undefined);
const prospeccao = noMenu.filter(rota => rota.grupo === 'prospeccao');
const sistema = noMenu.filter(rota => rota.grupo === 'sistema');

// O edital aberto pertence à lista: "Editais" fica marcado em /edital/:id.
function selecionada(rota: Rota, pathname: string): boolean {
  if (rota.caminho === '/editais' && pathname.startsWith('/edital/')) return true;
  return pathname === rota.caminho;
}

function itens(lista: readonly Rota[], pathname: string) {
  return lista.map(rota => (
    <SideNavItem
      key={rota.caminho}
      label={rota.nome}
      href={rota.caminho}
      isSelected={selecionada(rota, pathname)}
    />
  ));
}

// Moldura fixa do app, a partir do template `shell-side-nav` do Astryx: menu lateral com
// "Hoje" e "Editais" no topo, a seção Prospecção e, no fim, a seção Sistema. No celular o AppShell troca o menu por
// um botão que abre a gaveta com os mesmos itens. O menu sai de `rotas` (as com noMenu);
// não crie itens à mão.
export function Shell({children}: Props) {
  const {pathname} = useLocation();
  return (
    <AppShell
      variant="surface"
      height="auto"
      contentPadding={0}
      sideNav={
        <SideNav
          header={<SideNavHeading heading="Radar FR" headingHref="/" />}
          footer={<Selo />}>
          <SideNavSection title="Navegação principal" isHeaderHidden>
            {itens(principais, pathname)}
          </SideNavSection>
          <SideNavSection title="Prospecção">{itens(prospeccao, pathname)}</SideNavSection>
          <SideNavSection title="Sistema">{itens(sistema, pathname)}</SideNavSection>
        </SideNav>
      }>
      {children}
    </AppShell>
  );
}
