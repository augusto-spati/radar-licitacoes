import {List, ListItem} from '@astryxdesign/core/List';
import {VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {formatarPercentual, LEI_DO_PISO, nomeLinha} from '../dados/formatos';
import type {Historico, Regua} from '../dados/tipos';

// Faixas de valor estimado da régua (src/radar/editais/historico.py). Faixa nova
// sem nome aqui aparece como veio da API.
const FAIXAS: Record<string, string> = {
  ate_1m: 'até R$ 1 mi',
  '1m_a_5m': 'R$ 1–5 mi',
  acima_5m: 'acima de R$ 5 mi',
};

const casos = (n: number) => (n === 1 ? '1 caso' : `${n} casos`);

export function recorte(regua: Regua): string {
  const linha = regua.linha === null ? 'todas as linhas' : nomeLinha(regua.linha);
  const uf = regua.uf ?? 'todas as UFs';
  const faixa = regua.faixa === null ? 'qualquer valor' : (FAIXAS[regua.faixa] ?? regua.faixa);
  return `${linha}, ${uf}, ${faixa}`;
}

function faixaDeDesconto(regua: Regua): string {
  if (regua.casos === 0) return 'nenhum caso';
  const {p25, mediana, p75} = regua;
  if (p25 === null || mediana === null || p75 === null) {
    return `${casos(regua.casos)}, sem desconto calculável`;
  }
  return (
    `${formatarPercentual(p25)} a ${formatarPercentual(p75)} ` +
    `(mediana ${formatarPercentual(mediana)}), ${casos(regua.casos)}`
  );
}

type Props = {reguas: Regua[]; limite: string; regime: Historico['regime']};

/** Faixa de desconto dos vencedores (uma por linha do edital) e o limite de inexequibilidade. */
export function ReguaDesconto({reguas, limite, regime}: Props) {
  return (
    <VStack gap={2}>
      {reguas.length > 0 && (
        <List hasDividers>
          {reguas.map((regua, i) => (
            <ListItem
              key={i}
              align="start"
              label={
                <Text type="body">
                  Faixa de referência do desconto dos vencedores ({recorte(regua)}):{' '}
                  {faixaDeDesconto(regua)}
                </Text>
              }
              description={
                <Text type="supporting" color="secondary">
                  É o que os vencedores deram em licitações parecidas, não o preço que ganha.
                </Text>
              }
              endContent={
                regua.poucos_casos && regua.casos > 0 ? (
                  <Token label="poucos casos" size="sm" color="yellow" />
                ) : undefined
              }
            />
          ))}
        </List>
      )}
      <Text type="supporting" color="secondary">
        {regime === 'lei_13303'
          ? `Estatal: ${LEI_DO_PISO.lei_13303}.`
          : `Obras e serviços de engenharia: abaixo de ${formatarPercentual(limite)} do estimado a ` +
            `proposta é presumida inexequível (${LEI_DO_PISO.lei_14133}).`}
      </Text>
    </VStack>
  );
}
