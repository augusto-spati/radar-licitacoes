import {HStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {resumoMercado, textoPotencial} from '../dados/formatos';
import type {MunicipioMercado} from '../dados/tipos';

/** Potencial alto (perdas altas, hidrometração baixa) em destaque; abaixo de 40, neutro. */
const corDoPotencial = (p: number) => (p >= 70 ? 'red' : p >= 40 ? 'yellow' : 'gray');

/**
 * Uma linha com os indicadores de água do município (SINISA): perdas, perdas por ligação,
 * hidrometração e fim da delegação, com o potencial de perdas num token. O token diz que a
 * nota é do Radar, para não parecer indicador oficial.
 */
export function SeloMercado({municipio}: {municipio: MunicipioMercado}) {
  return (
    <HStack gap={2} vAlign="center" wrap="wrap">
      <Token
        label={`potencial (Radar): ${textoPotencial(municipio)}`}
        size="sm"
        color={municipio.potencial === null ? 'gray' : corDoPotencial(municipio.potencial)}
      />
      <Text type="supporting">{resumoMercado(municipio)}</Text>
    </HStack>
  );
}
