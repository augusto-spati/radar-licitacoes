import {Section} from '@astryxdesign/core/Section';
import {VStack} from '@astryxdesign/core/Stack';
import {Table, type TableColumn} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {formatarPercentual, formatarValor} from '../dados/formatos';
import type {Proposta} from '../dados/tipos';

type Linha = Proposta & {id: string};

// Propostas fora da faixa plausível (valor ÷ máximo fora de [0,3; 1,5]): sem ordem nem
// desconto, com selo no lugar da ordem.
const FORA_DA_FAIXA: Partial<Record<Proposta['situacao'], string>> = {
  acima_do_maximo: 'acima do máximo',
  implausivel: 'valor implausível',
};

function ordem(p: Proposta) {
  const selo = FORA_DA_FAIXA[p.situacao];
  if (selo !== undefined) return <Token label={selo} size="sm" color="yellow" />;
  return p.posicao === null ? '—' : `${p.posicao}º`;
}

function colunas(variosLotes: boolean): TableColumn<Linha>[] {
  return [
    ...(variosLotes ? [{key: 'lote', header: 'Lote'}] : []),
    {key: 'posicao', header: 'Ordem de preço (proposta inicial)', renderCell: ordem},
    {
      key: 'proponente',
      header: 'Proponente',
      renderCell: p =>
        p.situacao === 'vencedora' ? (
          <VStack gap={0}>
            <Text type="body">{p.proponente}</Text>
            <Token label="vencedora" size="sm" color="green" />
          </VStack>
        ) : (
          p.proponente
        ),
    },
    {key: 'valor', header: 'Proposta', align: 'end', renderCell: p => formatarValor(p.valor)},
    {
      key: 'desconto',
      header: 'Desconto',
      align: 'end',
      renderCell: p => formatarPercentual(p.desconto),
    },
  ];
}

type Props = {propostas: Proposta[]};

/**
 * Tabela compacta "Propostas desta licitação" do detalhe: todas as proponentes, na ordem de
 * preço da proposta inicial, com o desconto sobre o máximo do lote. Proposta fora da faixa
 * plausível vai para o fim, com selo. Sem propostas, nada aparece (nem a seção).
 */
export function PropostasLicitacao({propostas}: Props) {
  if (propostas.length === 0) return null;
  const linhas = propostas.map((p, i) => ({...p, id: `${p.lote}-${i}`}));
  const variosLotes = new Set(propostas.map(p => p.lote)).size > 1;
  const doProcesso = propostas.some(p => p.estimado_do_processo);
  return (
    <Section>
      <VStack gap={2}>
        <VStack gap={0}>
          <Heading level={2}>Propostas desta licitação</Heading>
          <Text type="supporting" color="secondary">
            Todas as proponentes, da menor para a maior proposta
          </Text>
        </VStack>
        <Table data={linhas} columns={colunas(variosLotes)} idKey="id" density="compact" />
        <Text type="supporting" color="secondary">
          {'O portal não informa habilitação nem lances finais; confira a ata. ' +
            `Desconto sobre o valor máximo ${doProcesso ? 'do processo' : 'do lote'}; ` +
            'proposta acima do máximo ou abaixo de 30% dele fica sem ordem e sem desconto. ' +
            'Fonte: portal de licitações da Sanepar.'}
        </Text>
      </VStack>
    </Section>
  );
}
