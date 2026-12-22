import {type ComponentProps, Suspense, useEffect, useRef, useState} from 'react';
import {
  HashRouter,
  Link,
  matchPath,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from 'react-router';
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {InternationalizationProvider} from '@astryxdesign/core/i18n';
import {LayerProvider} from '@astryxdesign/core/Layer';
import {LinkProvider} from '@astryxdesign/core/Link';
import ptBR from '@astryxdesign/core/locales/pt-BR.generated.js';
import {Theme} from '@astryxdesign/core/theme';
import {neutralTheme} from '@astryxdesign/theme-neutral/built';
import {Carregando} from './componentes/EstadoCarga';
import {PaletaComandos} from './componentes/PaletaComandos';
import {Shell} from './componentes/Shell';
import {RascunhoContext} from './dados/rascunho';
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

// A posição da entrada atual no histórico do navegador (o roteador a guarda em `history.state`).
const posicaoNoHistorico = (): number | undefined =>
  (window.history.state as {idx?: number} | null)?.idx;

/**
 * A guarda de saída. O `HashRouter` não bloqueia navegação, então a troca de endereço acontece
 * (menu, paleta, link, botão voltar: todas passam pelo roteador) e é a TELA que fica: enquanto a
 * página avisou que tem rascunho (`RascunhoContext`), as rotas continuam desenhadas no endereço
 * anterior, sem desmontar a página, e um diálogo pergunta. Ficar devolve o endereço; sair solta.
 */
function useGuardaDeSaida() {
  const atual = useLocation();
  const navegar = useNavigate();
  const [rascunho, setRascunho] = useState(false);
  const [mostrada, setMostrada] = useState({local: atual, posicao: posicaoNoHistorico()});
  // "Sair sem salvar" também fecha o diálogo: o fechamento não pode valer como "ficar".
  const saindo = useRef(false);
  const mudouDeEndereco =
    atual.pathname !== mostrada.local.pathname || atual.search !== mostrada.local.search;
  const retida = rascunho && mudouDeEndereco;
  if (!retida && mostrada.local !== atual) {
    setMostrada({local: atual, posicao: posicaoNoHistorico()});
  }
  useEffect(() => {
    if (retida) saindo.current = false;
  }, [retida]);

  const ficar = () => {
    if (saindo.current || !retida) return;
    const agora = posicaoNoHistorico();
    const passos = mostrada.posicao === undefined || agora === undefined ? 0 : mostrada.posicao - agora;
    // Desfaz a navegação no histórico (um passo para trás ou, depois do "voltar", para a frente).
    if (passos !== 0) void navegar(passos);
    else void navegar(mostrada.local.pathname + mostrada.local.search, {replace: true});
  };
  const sair = () => {
    saindo.current = true;
    setRascunho(false);
  };
  return {local: retida ? mostrada.local : atual, retida, ficar, sair, avisar: setRascunho};
}

/** As páginas, dentro da moldura; a rota marcada com `semMoldura` (o login) fica sozinha na tela. */
function Paginas() {
  const guarda = useGuardaDeSaida();
  const {pathname} = guarda.local;
  const semMoldura = rotas.some(r => r.semMoldura && matchPath(r.caminho, pathname) !== null);
  // As páginas chegam sob demanda (lazy em rotas.tsx); o Shell fica na tela.
  const paginas = (
    <Suspense fallback={<Carregando rotulo="Carregando página" alturas={[48, 320]} />}>
      <Routes location={guarda.local}>
        {rotas.map(({caminho, elemento: Elemento}) => (
          <Route key={caminho} path={caminho} element={<Elemento />} />
        ))}
      </Routes>
    </Suspense>
  );
  if (semMoldura) return paginas;
  return (
    <RascunhoContext value={guarda.avisar}>
      <Shell>{paginas}</Shell>
      {/* Fora do Shell (a moldura não muda): a paleta abre por cima de qualquer tela. */}
      <PaletaComandos paginas={PAGINAS_DO_MENU} />
      <AlertDialog
        isOpen={guarda.retida}
        onOpenChange={aberto => !aberto && guarda.ficar()}
        title="Sair sem salvar?"
        description="Há alterações nesta página que ainda não foram salvas. Se sair agora, elas se perdem."
        cancelLabel="Continuar editando"
        actionLabel="Sair sem salvar"
        onAction={guarda.sair}
      />
    </RascunhoContext>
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
