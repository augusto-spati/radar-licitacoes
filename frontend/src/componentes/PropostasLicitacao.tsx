import {Section} from '@astryxdesign/core/Section';
import {VStack} from '@astryxdesign/core/Stack';
import {Table, type TableColumn} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {formatarPercentual, formatarValor} from '../dados/formatos';
import type {Proposta} from '../dados/tipos';

type Linha = Proposta & {id: string};

/** Desconto sobre o estimado; acima do estimado sai "acima do estimado" no lugar de "-890%". */
function desconto(p: Proposta): string {
  if (p.desconto === null) return '—';
  return Number(p.desconto) < 0 ? 'acima do estimado' : formatarPercentual(p.desconto);
}

function colunas(variosLotes: boolean): TableColumn<Linha>[] {
  return [
    ...(variosLotes ? [{key: 'lote', header: 'Lote'}] : []),
    {key: 'posicao', header: 'Posição', renderCell: p => `${p.posicao}º`},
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
    {key: 'desconto', header: 'Desconto', align: 'end', renderCell: desconto},
  ];
}

type Props = {propostas: Proposta[]};

/**
 * Tabela compacta "Propostas desta licitação" do detalhe: todas as proponentes, da menor para a
 * maior proposta, com o desconto sobre o estimado do lote. Sem propostas, nada aparece (nem a
 * seção).
 */
export function PropostasLicitacao({propostas}: Props) {
  if (propostas.length === 0) return null;
  const linhas = propostas.map(p => ({...p, id: `${p.lote}-${p.posicao}`}));
  const variosLotes = new Set(propostas.map(p => p.lote)).size > 1;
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
          Fonte: portal de licitações da Sanepar. Desconto sobre o valor máximo do lote.
        </Text>
      </VStack>
    </Section>
  );
}
