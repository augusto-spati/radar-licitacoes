import {type ComponentProps, Suspense, useEffect} from 'react';
import {HashRouter, Link, matchPath, Route, Routes, useLocation} from 'react-router';
import {InternationalizationProvider} from '@astryxdesign/core/i18n';
import {LayerProvider} from '@astryxdesign/core/Layer';
import {LinkProvider} from '@astryxdesign/core/Link';
import ptBR from '@astryxdesign/core/locales/pt-BR.generated.js';
import {Theme} from '@astryxdesign/core/theme';
import {neutralTheme} from '@astryxdesign/theme-neutral/built';
import {Carregando} from './componentes/EstadoCarga';
import {PaletaComandos} from './componentes/PaletaComandos';
import {Shell} from './componentes/Shell';
import {TemaContext, useTemaGuardado} from './dados/tema';
import {rotas} from './rotas';

type PropsDoLink = Omit<ComponentProps<typeof Link>, 'to'> & {href?: string};

// Os links do Astryx recebem `href`; o Link do roteador quer `to`.
export function LinkDoRoteador({href = '/', ...resto}: PropsDoLink) {
  return <Link to={href} {...resto} />;
}

const MARCA = 'Radar FR';
// As páginas que a paleta de comandos (Ctrl K) oferece: as do menu, na ordem dele.
const PAGINAS_DO_MENU = rotas.filter(rota => rota.noMenu);

/** Título da aba por rota ("Edital · Radar FR"): leitor de tela, abas e histórico distinguem as páginas. */
export function tituloDaRota(pathname: string): string {
  const rota = rotas.find(r => matchPath(r.caminho, pathname));
  return rota ? `${rota.nome} · ${MARCA}` : MARCA;
}

function TituloDaAba() {
  const {pathname} = useLocation();
  useEffect(() => {
    document.title = tituloDaRota(pathname);
  }, [pathname]);
  return null;
}

/** As páginas, dentro da moldura; a rota marcada com `semMoldura` (o login) fica sozinha na tela. */
function Paginas() {
  const {pathname} = useLocation();
  const semMoldura = rotas.some(r => r.semMoldura && matchPath(r.caminho, pathname) !== null);
  // As páginas chegam sob demanda (lazy em rotas.tsx); o Shell fica na tela.
  const paginas = (
    <Suspense fallback={<Carregando rotulo="Carregando página" alturas={[48, 320]} />}>
      <Routes>
        {rotas.map(({caminho, elemento: Elemento}) => (
          <Route key={caminho} path={caminho} element={<Elemento />} />
        ))}
      </Routes>
    </Suspense>
  );
  if (semMoldura) return paginas;
  return (
    <>
      <Shell>{paginas}</Shell>
      {/* Fora do Shell (a moldura não muda): a paleta abre por cima de qualquer tela. */}
      <PaletaComandos paginas={PAGINAS_DO_MENU} />
    </>
  );
}

// O catálogo pt-BR traduz também os textos internos do Astryx
// ("pular para o conteúdo", botão do menu no celular).
export function App() {
  // O tema escolhido no menu (claro, escuro ou o do sistema), guardado neste navegador.
  const tema = useTemaGuardado();
  return (
    <InternationalizationProvider locale="pt-BR" messages={{'pt-BR': ptBR}}>
      <Theme theme={neutralTheme} mode={tema.tema}>
        {/* Os avisos (useToast) saem no viewport deste provedor, não no de reserva. */}
        <LayerProvider>
          <HashRouter>
            <TituloDaAba />
            <LinkProvider component={LinkDoRoteador}>
              <TemaContext value={tema}>
                <Paginas />
              </TemaContext>
            </LinkProvider>
          </HashRouter>
        </LayerProvider>
      </Theme>
    </InternationalizationProvider>
  );
}
