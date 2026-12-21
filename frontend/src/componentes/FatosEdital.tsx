import {Card} from '@astryxdesign/core/Card';
import {Grid} from '@astryxdesign/core/Grid';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {formatarDataHora, formatarPrazo, formatarValor, valorDoEdital} from '../dados/formatos';
import type {EditalResumo} from '../dados/tipos';

type Props = {
  edital: EditalResumo;
  agora: Date;
  /** Valor estimado menos o desconto mediano de quem vence no órgão; null sem régua. */
  corte: number | null;
};

// Quatro fatos lado a lado no desktop; dois por linha no celular.
const COLUNAS = {minWidth: 130, max: 4} as const;

function Fato({rotulo, valor, apoio}: {rotulo: string; valor: string; apoio?: string}) {
  return (
    <VStack gap={0}>
      <Text type="supporting" color="secondary">
        {rotulo}
      </Text>
      <Text type="body" weight="semibold" textWrap="nowrap">
        {valor}
      </Text>
      {apoio !== undefined && (
        <Text type="supporting" color="secondary">
          {apoio}
        </Text>
      )}
    </VStack>
  );
}

/** Faixa de fatos do edital: prazo, valor, encaixe com a empresa e corte provável. */
export function FatosEdital({edital, agora, corte}: Props) {
  const encerra = edital.data_encerramento_proposta;
  return (
    // `gray`, não `muted`: no tema escuro a cor apagada é a mesma do cartão da prévia do Hoje, e
    // a faixa de fatos sumia dentro dele.
    <Card variant="gray" padding={4}>
      <Grid columns={COLUNAS} gap={4}>
        {/* A data inteira vai na linha de apoio: o valor fica só com o "encerra em N dias", que
            cabe numa linha mesmo na coluna de 130 px (a prévia do Hoje e o celular). */}
        <Fato
          rotulo="Propostas até"
          valor={formatarPrazo(encerra, agora, edital.prazo_a_confirmar).split(' · ')[0]}
          apoio={encerra === null ? undefined : formatarDataHora(encerra)}
        />
        <Fato rotulo="Valor estimado" valor={valorDoEdital(edital)} />
        {edital.aderencia && (
          <VStack gap={1}>
            <Fato rotulo="Encaixe com a FR" valor={`${edital.aderencia.pontos} de 100`} />
            <ProgressBar
              label="Encaixe com a FR"
              isLabelHidden
              value={edital.aderencia.pontos}
              variant={edital.aderencia.portas.some(p => p.fora) ? 'error' : 'success'}
            />
          </VStack>
        )}
        {corte !== null && (
          <Fato
            rotulo="Corte provável"
            valor={formatarValor(String(corte))}
            apoio="pelo desconto mediano do órgão"
          />
        )}
      </Grid>
    </Card>
  );
}
