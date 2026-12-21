import {ClickableCard} from '@astryxdesign/core/ClickableCard';
import {HStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';

type Props = {valor: number; rotulo: string; href: string};

/** Contador do "Hoje" ("9 para decidir"), número e rótulo na mesma linha: leva à Lista filtrada. */
export function ContadorPainel({valor, rotulo, href}: Props) {
  return (
    <ClickableCard label={`${valor} ${rotulo}`} href={href} padding={3}>
      <HStack gap={2} vAlign="end" wrap="wrap">
        <Text type="large" weight="bold">
          {valor}
        </Text>
        <Text type="body" color="secondary">
          {rotulo}
        </Text>
      </HStack>
    </ClickableCard>
  );
}
