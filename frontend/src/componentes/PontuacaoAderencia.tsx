import {List, ListItem} from '@astryxdesign/core/List';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import type {AderenciaEmpresa} from '../dados/tipos';

type Props = {aderencia: AderenciaEmpresa};

/** Bloco compacto "Aderência à empresa: N/100" do detalhe: portas e a quebra por critério. */
export function PontuacaoAderencia({aderencia}: Props) {
  return (
    <VStack gap={2}>
      <Heading level={2}>Aderência à empresa: {aderencia.pontos}/100</Heading>
      {aderencia.portas.length > 0 && (
        <HStack gap={2} wrap="wrap">
          {aderencia.portas.map(porta => (
            <Token
              key={porta.chave}
              label={`${porta.rotulo}: ${porta.motivo}`}
              size="sm"
              color={porta.fora ? 'red' : 'yellow'}
            />
          ))}
        </HStack>
      )}
      <List hasDividers>
        {aderencia.criterios.map(criterio => (
          <ListItem
            key={criterio.criterio}
            label={criterio.rotulo}
            description={criterio.motivo}
            endContent={
              <Text type="label" weight="semibold">
                {criterio.pontos}/{criterio.maximo}
              </Text>
            }
          />
        ))}
      </List>
      <Text type="supporting" color="secondary">
        Nota sem IA: linha de serviço, habilitação, valor, cliente, distância às bases, duração e
        desconto do órgão, com os pesos do perfil. As portas mudam o rótulo, não escondem o edital.
      </Text>
    </VStack>
  );
}
