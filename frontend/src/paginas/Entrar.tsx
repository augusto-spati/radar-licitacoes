import {useState} from 'react';
import * as stylex from '@stylexjs/stylex';
import {useNavigate} from 'react-router';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {useMediaQuery} from '@astryxdesign/core/hooks';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {colorVars} from '@astryxdesign/core/theme/tokens.stylex';
import {confirmarCodigo, enviarCodigo, loginReal, type Desafio} from '../dados/sessao';
import {useEscuro} from '../dados/tema';

const MARCA = 'Radar FR';
const FRASE = 'Os editais de saneamento que valem a pena, antes do prazo acabar.';
// O que a pessoa encontra ao entrar, na ordem do menu: Hoje, os prazos e a análise.
const APOIO = [
  'Os editais novos de cada dia, já filtrados pelas linhas de serviço da empresa.',
  'O que encerra nesta semana, para nenhum prazo passar sem decisão.',
  'A análise das exigências de cada edital, com o documento e a página de onde saiu.',
];


const estilos = stylex.create({
  // A página inteira é do login: sem moldura, ocupa a altura da janela.
  pagina: {minHeight: '100dvh', backgroundColor: colorVars['--color-background-body']},
  // Painel da marca, só com tokens do tema. No claro, a cor de destaque com o texto feito para
  // ela. No escuro esse par é quase branco, e meia tela clara desfaz o tema escuro: lá o painel
  // usa a cor de superfície (a do menu do sistema), com o texto primário. Qual dos dois vale
  // vem de `useEscuro`, que respeita o tema escolhido no menu e, no automático, o do sistema.
  marcaClara: {
    backgroundColor: colorVars['--color-accent'],
    color: colorVars['--color-on-accent'],
  },
  marcaEscura: {
    backgroundColor: colorVars['--color-background-surface'],
    color: colorVars['--color-text-primary'],
  },
  metade: {flexGrow: 1, flexBasis: 0, minWidth: 0},
});

// Desafio do protótipo: com a fonte de exemplo nada vai ao Cognito.
const DESAFIO_VISUAL: Desafio = {email: '', session: ''};

// A partir do template `login-split`: a página inteira (fora da moldura, sem menu) em duas
// metades: o painel da marca, com o que o sistema faz, e o formulário alinhado à esquerda.
// Abaixo de 900 px vira uma coluna só. Com a API, o código chega por e-mail (Cognito); com a
// fonte de exemplo a tela é só visual e "Entrar" vai direto para o Hoje.
export function Entrar() {
  const navegar = useNavigate();
  const real = loginReal();
  const [email, setEmail] = useState('');
  const [codigo, setCodigo] = useState('');
  const [desafio, setDesafio] = useState<Desafio | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [aguardando, setAguardando] = useState(false);
  const corDaMarca = useEscuro() ? estilos.marcaEscura : estilos.marcaClara;
  // Sem `matchMedia` vale o desktop.
  const estreita = useMediaQuery('(max-width: 899px)');

  async function executar(acao: () => Promise<void>) {
    // Enter no campo também dispara: não manda de novo enquanto espera.
    if (aguardando) return;
    setErro(null);
    setAguardando(true);
    try {
      await acao();
    } catch (e) {
      setErro(e instanceof Error ? e.message : String(e));
    } finally {
      setAguardando(false);
    }
  }

  const pedirCodigo = () =>
    executar(async () => {
      setCodigo('');
      setDesafio(real ? await enviarCodigo(email) : DESAFIO_VISUAL);
    });

  const entrar = () =>
    executar(async () => {
      if (real && desafio) await confirmarCodigo(desafio, codigo);
      navegar('/');
    });

  const marca = (
    <Text weight="bold" size="lg" color="inherit">
      {MARCA}
    </Text>
  );
  const formulario = (
    <VStack gap={6} hAlign="stretch" width="100%" maxWidth={400}>
      <VStack gap={2}>
        <Heading level={1}>Entrar</Heading>
        <Text color="secondary">
          Informe seu e-mail e receba um código para entrar. Não há senha.
        </Text>
      </VStack>

      {!real && (
        <Banner
          status="info"
          title="Protótipo com dados de exemplo"
          description="Aqui qualquer e-mail e código abrem a lista."
        />
      )}
      {erro && <Banner status="error" title={erro} role="alert" />}
      {real && desafio && !erro && (
        <Banner status="info" title="Se este e-mail tiver acesso, o código chega em instantes." />
      )}

      <VStack gap={4} hAlign="stretch">
        <TextInput
          label="E-mail"
          value={email}
          onChange={setEmail}
          placeholder="voce@empresa.com.br"
          type="email"
          size="lg"
          autoComplete="email"
          autoCapitalize="none"
          hasSpellCheck={false}
          enterKeyHint={desafio ? 'next' : 'send'}
          onEnter={desafio ? undefined : pedirCodigo}
        />
        {!desafio ? (
          <Button
            label="Enviar código"
            variant="primary"
            size="lg"
            isLoading={aguardando}
            onClick={pedirCodigo}
          />
        ) : (
          <>
            <TextInput
              label="Código"
              value={codigo}
              onChange={setCodigo}
              placeholder="Código recebido por e-mail"
              size="lg"
              autoComplete="one-time-code"
              inputMode="numeric"
              enterKeyHint="go"
              onEnter={entrar}
              // O campo aparece depois do clique: o foco vai para ele, não se perde no body.
              hasAutoFocus
            />
            <Button
              label="Entrar"
              variant="primary"
              size="lg"
              isLoading={aguardando}
              onClick={entrar}
            />
            <Button
              label="Pedir outro código"
              variant="ghost"
              size="lg"
              isLoading={aguardando}
              onClick={pedirCodigo}
            />
          </>
        )}
      </VStack>
    </VStack>
  );

  // Celular: uma coluna só, com a marca reduzida no topo e o formulário logo abaixo (o botão
  // aparece sem rolar).
  if (estreita) {
    return (
      <VStack role="main" xstyle={estilos.pagina}>
        <VStack gap={1} padding={6} xstyle={corDaMarca}>
          {marca}
          <Text color="inherit">{FRASE}</Text>
        </VStack>
        <VStack padding={6} hAlign="center">
          {formulario}
        </VStack>
      </VStack>
    );
  }
  return (
    <HStack role="main" vAlign="stretch" xstyle={estilos.pagina}>
      <VStack padding={10} hAlign="center" xstyle={[estilos.metade, corDaMarca]}>
        <VStack gap={10} height="100%" width="100%" maxWidth={480}>
          {marca}
          <VStack gap={8} vAlign="center" height="100%">
            <Text type="display-2" as="p" color="inherit" textWrap="balance">
              {FRASE}
            </Text>
            <VStack gap={3}>
              {APOIO.map(linha => (
                <Text key={linha} color="inherit">
                  {linha}
                </Text>
              ))}
            </VStack>
          </VStack>
        </VStack>
      </VStack>
      <VStack padding={10} hAlign="center" vAlign="center" xstyle={estilos.metade}>
        {formulario}
      </VStack>
    </HStack>
  );
}
