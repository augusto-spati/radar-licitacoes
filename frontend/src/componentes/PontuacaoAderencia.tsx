import {List, ListItem} from '@astryxdesign/core/List';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import type {AderenciaEmpresa} from '../dados/tipos';

type Props = {aderencia: AderenciaEmpresa};

/** Bloco compacto "Encaixe com a empresa: N/100" do detalhe: portas, confiança e a quebra por
 * critério. "Encaixe" para não confundir com o selo de aderência (veredito da IA). */
export function PontuacaoAderencia({aderencia}: Props) {
  return (
    <VStack gap={2}>
      <Heading level={2}>Encaixe com a empresa: {aderencia.pontos}/100</Heading>
      {(aderencia.portas.length > 0 || aderencia.baixa_confianca) && (
        <HStack gap={2} wrap="wrap">
          {aderencia.portas.map(porta => (
            <Token
              key={porta.chave}
              label={`${porta.rotulo}: ${porta.motivo}`}
              size="sm"
              color={porta.fora ? 'red' : 'yellow'}
            />
          ))}
          {aderencia.baixa_confianca && <Token label="baixa confiança" size="sm" color="gray" />}
        </HStack>
      )}
      {aderencia.estimados > 0 && (
        <Text type="supporting" color="secondary">
          {aderencia.estimados} de {aderencia.criterios.length} critérios estimados por falta de
          dado
        </Text>
      )}
      <List hasDividers>
        {aderencia.criterios.map(criterio => (
          <ListItem
            key={criterio.criterio}
            label={criterio.estimado ? `${criterio.rotulo} (estimado)` : criterio.rotulo}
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
        desconto do órgão, com os pesos do perfil. Com porta "Fora" a nota fica limitada; as portas
        mudam o rótulo, não escondem o edital.
      </Text>
    </VStack>
  );
}
