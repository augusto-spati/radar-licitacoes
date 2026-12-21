import type {ReactNode} from 'react';
import * as stylex from '@stylexjs/stylex';
import {LayoutHeader} from '@astryxdesign/core/Layout';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';

type Props = {
  /** O `h1` da página. Sem ele (edital ainda carregando) fica só a trilha. */
  titulo?: string;
  /** Uma frase em texto secundário ou, no edital, a linha de dados com os selos. */
  subtitulo?: ReactNode;
  /** À direita do título: a troca de visão, o link para a origem. */
  acoes?: ReactNode;
  /** Abas da página, logo abaixo do subtítulo: encostam no divisor do cabeçalho. */
  abas?: ReactNode;
  /** Trilha de volta, acima do título (só o edital tem). */
  trilha?: ReactNode;
  /** Título longo (o objeto do edital) corta depois destas linhas. */
  maxLinhas?: number;
};

// O título encolhe para as ações caberem ao lado (o objeto do edital é longo); só quando ele
// ficaria com menos de 60% da largura as ações descem para a linha de baixo.
const estilos = stylex.create({titulo: {flexGrow: 1, flexBasis: '60%', minWidth: 0}});

/**
 * Cabeçalho de toda página com moldura: mesma margem, mesmo divisor e a mesma ordem (trilha,
 * título com as ações ao lado, subtítulo, abas). Vai no `header` do `Layout` da página.
 */
export function CabecalhoPagina({titulo, subtitulo, acoes, abas, trilha, maxLinhas}: Props) {
  return (
    <LayoutHeader hasDivider padding={6} paddingBlockEnd={abas === undefined ? 6 : 0}>
      <VStack gap={4}>
        {trilha}
        {titulo !== undefined && (
          <HStack gap={4} vAlign="start" hAlign="between" wrap="wrap">
            <VStack gap={1} xstyle={estilos.titulo}>
              <Heading level={1} maxLines={maxLinhas}>
                {titulo}
              </Heading>
              {typeof subtitulo === 'string' ? <Text color="secondary">{subtitulo}</Text> : subtitulo}
            </VStack>
            {acoes}
          </HStack>
        )}
        {abas}
      </VStack>
    </LayoutHeader>
  );
}
