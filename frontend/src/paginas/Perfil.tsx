import {type ReactNode, useCallback, useEffect, useRef, useState} from 'react';
import * as stylex from '@stylexjs/stylex';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Divider} from '@astryxdesign/core/Divider';
import {useMediaQuery} from '@astryxdesign/core/hooks';
import {Layout, LayoutContent, LayoutFooter, LayoutPanel} from '@astryxdesign/core/Layout';
import {List, ListItem} from '@astryxdesign/core/List';
import {Popover} from '@astryxdesign/core/Popover';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {colorVars, spacingVars} from '@astryxdesign/core/theme/tokens.stylex';
import {CabecalhoPagina} from '../componentes/CabecalhoPagina';
import {Carregando, ErroAoCarregar} from '../componentes/EstadoCarga';
import {FormularioPerfil} from '../componentes/FormularioPerfil';
import {PendenciasPerfil} from '../componentes/PendenciasPerfil';
import {ErroFonte, mensagemDoErro, statusDoErro} from '../dados/fonteApi';
import {useFonte} from '../dados/FonteContext';
import {formatarDataHora} from '../dados/formatos';
import {
  type ErrosPerfil,
  type Rascunho,
  SECOES,
  type SecaoPerfil,
  dadosDoRascunho,
  erroDoPerfil,
  preenchimento,
  rascunhoDe,
  rascunhoMudou,
  secaoDoCampo,
} from '../dados/perfil';
import {useRascunhoPendente} from '../dados/rascunho';
import type {Perfil as PerfilDaApi} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';

// Quem rola é a página (o formulário é longo): o índice e a barra do "Salvar" ficam presos na
// janela, para o botão e os atalhos estarem sempre à mão.
const estilos = stylex.create({
  indice: {position: 'sticky', top: spacingVars['--spacing-4']},
  // Rolado até aqui, o bloco dos avisos não fica debaixo da barra do topo do celular.
  avisos: {scrollMarginTop: `calc(${spacingVars['--spacing-12']} + ${spacingVars['--spacing-6']})`},
  // A linha de quem alterou encolhe e quebra; o "Salvar" fica sempre na mesma linha.
  autor: {minWidth: 0, flexShrink: 1},
  salvar: {flexShrink: 0},
  rodape: {
    position: 'sticky',
    bottom: 0,
    zIndex: 1,
    backgroundColor: colorVars['--color-background-surface'],
  },
});

const RECALCULO = 'Os vereditos dos editais serão recalculados na próxima análise, às 09:00.';

type PropsMoldura = {
  /** O índice das seções, ao lado do formulário (só em tela larga). */
  indice?: ReactNode;
  rodape?: ReactNode;
  children: ReactNode;
};

/** O esqueleto da página, igual com o perfil carregando, com erro ou pronto. */
function Moldura({indice, rodape, children}: PropsMoldura) {
  return (
    <Layout
      header={
        <CabecalhoPagina
          titulo="Perfil da empresa"
          subtitulo="Os dados da FR com que cada edital é comparado."
        />
      }
      start={indice}
      content={<LayoutContent padding={6}>{children}</LayoutContent>}
      footer={rodape}
    />
  );
}

/** As últimas alterações (quem e quando), lidas só quando alguém abre. */
function Historico({versao}: {versao: string}) {
  const fonte = useFonte();
  const [abriu, setAbriu] = useState(false);
  // A chave muda a cada gravação: o histórico aberto de novo depois de salvar vem atualizado.
  const {carga} = useCarga(() => fonte.historicoDoPerfil(), `historico-${versao}`, abriu);
  return (
    <Popover
      label="Últimas alterações do perfil"
      placement="above"
      onOpenChange={aberto => aberto && setAbriu(true)}
      content={
        <VStack gap={2}>
          <Text type="body" weight="semibold">
            Últimas alterações
          </Text>
          {carga.estado === 'carregando' && (
            <Carregando rotulo="Carregando o histórico" alturas={[48]} />
          )}
          {carga.estado === 'erro' && (
            <Text color="secondary">Não foi possível carregar o histórico.</Text>
          )}
          {carga.estado === 'pronto' && (
            <List density="compact" aria-label="Últimas alterações">
              {carga.dados.map(({por, em}) => (
                <ListItem key={`${em}-${por}`} label={por} description={formatarDataHora(em)} />
              ))}
            </List>
          )}
        </VStack>
      }>
      <Button label="Histórico" variant="ghost" size="sm" />
    </Popover>
  );
}

/** Enquanto `ligado`, fechar ou recarregar a página pede a confirmação do navegador. */
function useAvisoAoSair(ligado: boolean) {
  useEffect(() => {
    if (!ligado) return undefined;
    const avisar = (evento: BeforeUnloadEvent) => evento.preventDefault();
    window.addEventListener('beforeunload', avisar);
    return () => window.removeEventListener('beforeunload', avisar);
  }, [ligado]);
}

const naoSalvo = (motivo: string, acao?: ReactNode) => (
  <Banner
    status="error"
    title="O perfil não foi salvo"
    description={motivo}
    endContent={acao}
    collapsible={false}
  />
);

const ALTERADO_POR_OUTRO = 'O perfil foi alterado por outra pessoa.';

type PropsEditor = {
  carregado: PerfilDaApi;
  /** Busca o perfil de novo e remonta o formulário (o rascunho desta tela se perde). */
  aoRecarregar: () => void;
};

function Editor({carregado, aoRecarregar}: PropsEditor) {
  const fonte = useFonte();
  // O que a API tem (muda a cada gravação) e o rascunho que saiu dele.
  const [gravado, setGravado] = useState(carregado);
  const [inicial, setInicial] = useState(() => rascunhoDe(carregado.dados));
  const [rascunho, setRascunho] = useState(inicial);
  const [erros, setErros] = useState<ErrosPerfil>({});
  const [falha, setFalha] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);
  // O estado só muda no próximo desenho: dois cliques no mesmo instante passariam por ele.
  const gravando = useRef(false);
  // O `PUT` respondeu 409: outra pessoa gravou depois que esta tela carregou o perfil.
  const [conflito, setConflito] = useState<string | null>(null);
  const [salvou, setSalvou] = useState(false);
  // O `PUT` respondeu 403: quem está usando deixou de ser editor depois que a tela abriu.
  const [proibido, setProibido] = useState(false);
  const titulos = useRef(new Map<SecaoPerfil, HTMLHeadingElement>());
  // O aviso de "salvo" ou de falha fica no topo; quem salvou pode estar no fim do formulário.
  const avisos = useRef<HTMLDivElement>(null);
  const [avisado, setAvisado] = useState(0);
  useEffect(() => {
    if (avisado > 0) avisos.current?.scrollIntoView?.({block: 'start'});
  }, [avisado]);
  const mostrarAviso = () => setAvisado(n => n + 1);
  // Abaixo de 1200 px o índice não cabe ao lado do formulário. Sem `matchMedia` vale o desktop.
  const estreita = useMediaQuery('(max-width: 1199px)');

  const somenteLeitura = !gravado.pode_editar || proibido;
  const mudou = !somenteLeitura && rascunhoMudou(rascunho, inicial);
  // Fechar ou recarregar a aba (o navegador pergunta) e trocar de página dentro do app (o App
  // pergunta, por `RascunhoContext`).
  useAvisoAoSair(mudou);
  useRascunhoPendente(mudou);

  const guardarTitulo = useCallback((secao: SecaoPerfil, titulo: HTMLHeadingElement | null) => {
    if (titulo === null) titulos.current.delete(secao);
    else titulos.current.set(secao, titulo);
  }, []);
  const irPara = (secao: SecaoPerfil) => {
    const titulo = titulos.current.get(secao);
    // O jsdom não rola: lá só o foco muda.
    titulo?.scrollIntoView?.({block: 'start'});
    titulo?.focus({preventScroll: true});
  };

  const mudar = (novo: Rascunho, campo: string) => {
    setRascunho(novo);
    setSalvou(false);
    // O erro do campo mexido sai (numa lista, os das linhas: as posições podem ter mudado).
    setErros(atuais =>
      Object.fromEntries(
        Object.entries(atuais).filter(([chave]) => chave !== campo && !chave.startsWith(`${campo}.`)),
      ),
    );
  };

  const apontar = (novos: ErrosPerfil) => {
    setErros(novos);
    irPara(secaoDoCampo(Object.keys(novos)[0]));
  };

  const salvar = async () => {
    if (gravando.current || !mudou) return;
    setFalha(null);
    setConflito(null);
    setSalvou(false);
    const resultado = dadosDoRascunho(rascunho, gravado.dados);
    if ('erros' in resultado) {
      apontar(resultado.erros);
      return;
    }
    setErros({});
    gravando.current = true;
    setSalvando(true);
    try {
      // O `alterado_em` do perfil que esta tela tem: se o gravado já for outro, a API recusa.
      const resposta = await fonte.salvarPerfil(resultado.dados, gravado.alterado_em);
      const novo = rascunhoDe(resposta.dados);
      setGravado(resposta);
      setInicial(novo);
      setRascunho(novo);
      setSalvou(true);
      mostrarAviso();
    } catch (erro) {
      const status = statusDoErro(erro);
      if (status === 403) {
        setProibido(true);
        mostrarAviso();
      } else if (status === 409) {
        setConflito(mensagemDoErro(erro, ALTERADO_POR_OUTRO));
        mostrarAviso();
      } else {
        const detalhe = status === 422 && erro instanceof ErroFonte ? erro.detalhe : undefined;
        const {campo, motivo} = erroDoPerfil(detalhe);
        if (campo === null) {
          setFalha(motivo);
          mostrarAviso();
        } else apontar({[campo]: motivo});
      }
    } finally {
      gravando.current = false;
      setSalvando(false);
    }
  };

  const marcados = Object.keys(erros).length;
  const {alterado_por: por, alterado_em: em} = gravado;
  const temAutor = por !== null && em !== null;
  const indice = estreita ? undefined : (
    <LayoutPanel
      hasDivider
      width={232}
      padding={4}
      isScrollable={false}
      role="navigation"
      label="Seções do perfil">
      <List density="compact" xstyle={estilos.indice}>
        {SECOES.map(secao => (
          <ListItem key={secao.id} label={secao.curto} onClick={() => irPara(secao.id)} />
        ))}
      </List>
    </LayoutPanel>
  );
  const rodape = (temAutor || !somenteLeitura) && (
    <LayoutFooter hasDivider xstyle={estilos.rodape}>
      {/* O rodapé tem 16 px de recuo; com estes 8, o texto e o botão ficam na margem da página. */}
      <HStack gap={4} hAlign="between" vAlign="center" paddingInline={2}>
        <HStack gap={2} vAlign="center" wrap="wrap" xstyle={estilos.autor}>
          {temAutor && (
            <>
              <Text type="supporting" color="secondary">
                {`Última alteração: ${por}, ${formatarDataHora(em)}`}
              </Text>
              <Historico versao={em} />
            </>
          )}
          {/* Deste lado, que quebra a linha: ao lado do botão, no celular, ele o espremia. */}
          {mudou && (
            <Text type="supporting" color="secondary" weight="semibold">
              Alterações não salvas
            </Text>
          )}
        </HStack>
        {!somenteLeitura && (
          <Button
            label="Salvar"
            variant="primary"
            isDisabled={!mudou}
            isLoading={salvando}
            onClick={() => void salvar()}
            xstyle={estilos.salvar}
          />
        )}
      </HStack>
    </LayoutFooter>
  );

  return (
    <Moldura indice={indice} rodape={rodape}>
      <VStack gap={6} ref={avisos} xstyle={estilos.avisos}>
        {somenteLeitura && (
          <Banner
            status="info"
            title="Você não tem permissão para editar o perfil da empresa"
            description="Só os editores definidos pela FR alteram estes dados. Aqui eles aparecem para consulta."
            collapsible={false}
          />
        )}
        {gravado.dados === null && !somenteLeitura && (
          <Banner
            status="info"
            title="A FR ainda não tem perfil gravado"
            description="Preencha pelo menos os campos obrigatórios e salve. Se a FR já tinha perfil antes desta tela, ele chega sozinho na próxima análise (dias úteis, às 09:00): espere por ela antes de preencher."
            collapsible={false}
          />
        )}
        {salvou && (
          <Banner
            status="success"
            title="Perfil salvo"
            description={gravado.recalculo_pendente ? RECALCULO : undefined}
            collapsible={false}
          />
        )}
        {!salvou && gravado.recalculo_pendente && (
          <Banner
            status="info"
            title={RECALCULO}
            description="O perfil mudou depois da última análise. Até lá, os vereditos são os do perfil anterior."
            collapsible={false}
          />
        )}
        {falha !== null && naoSalvo(falha)}
        {conflito !== null &&
          naoSalvo(
            `${conflito} Recarregue o perfil para ver o que mudou: as alterações desta tela serão perdidas.`,
            <Button label="Recarregar o perfil" variant="secondary" onClick={aoRecarregar} />,
          )}
        {marcados > 0 &&
          naoSalvo(
            marcados === 1 ? 'Confira o campo marcado.' : `Confira os ${marcados} campos marcados.`,
          )}
        <PendenciasPerfil aoIrPara={irPara} preenchimento={preenchimento(rascunho)} />
        <Divider />
        <FormularioPerfil
          rascunho={rascunho}
          aoMudar={mudar}
          erros={erros}
          somenteLeitura={somenteLeitura}
          travado={salvando}
          aoMontarTitulo={guardarTitulo}
        />
      </VStack>
    </Moldura>
  );
}

// Perfil da empresa, a partir do template `settings-sidebar`: o índice das seções ao lado e o
// conteúdo no meio. O template mostra uma seção por vez; aqui todas ficam na mesma página, uma
// abaixo da outra (o "Salvar" grava o perfil inteiro, e um erro numa seção escondida não seria
// visto), e o índice só rola a tela. No celular, sem índice: as seções empilhadas.
export function Perfil() {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(() => fonte.perfil(), 'perfil');
  const [recargas, setRecargas] = useState(0);
  if (carga.estado === 'pronto') {
    // A chave remonta o formulário (o rascunho é do perfil que ele carregou): na hora em que
    // alguém pede para recarregar e de novo quando chega um perfil com outra data. Sem ela, uma
    // resposta rápida chegaria ao formulário antigo, que manteria o rascunho velho.
    return (
      <Editor
        key={`${recargas}-${carga.dados.alterado_em ?? ''}`}
        carregado={carga.dados}
        aoRecarregar={() => {
          setRecargas(n => n + 1);
          tentarDeNovo();
        }}
      />
    );
  }
  return (
    <Moldura>
      {carga.estado === 'carregando' ? (
        <Carregando rotulo="Carregando o perfil da empresa" alturas={[96, 320]} />
      ) : (
        <ErroAoCarregar
          titulo="Não foi possível carregar o perfil da empresa"
          descricao="Verifique a conexão e tente de novo."
          onTentarDeNovo={tentarDeNovo}
        />
      )}
    </Moldura>
  );
}
