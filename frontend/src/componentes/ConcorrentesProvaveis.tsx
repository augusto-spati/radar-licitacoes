import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Table} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {formatarData, formatarPercentual, formatarValor, nomeLinha} from '../dados/formatos';
import type {Historico} from '../dados/tipos';

type Concorrencia = NonNullable<Historico['concorrencia']>;
type Concorrente = Concorrencia['concorrentes'][number];
type Contrato = Concorrente['ultimo'];

const contratacoes = (n: number) => (n === 1 ? '1 contratação' : `${n} contratações`);

/** "Perdas, SP, estimado de R$ 500 mil a R$ 1,50 mi". */
function recorte(c: Concorrencia): string {
  const linhas = c.linhas.length === 0 ? 'todas as linhas' : c.linhas.map(nomeLinha).join(' ou ');
  const valor =
    c.valor_minimo === null || c.valor_maximo === null
      ? 'qualquer valor'
      : `estimado de ${formatarValor(c.valor_minimo)} a ${formatarValor(c.valor_maximo)}`;
  return [linhas, c.uf ?? 'todas as UFs', valor].join(', ');
}

/** "Órgão X, 10/05/2026, R$ 800 mil, desconto 20%" (só o que veio). */
function contrato(k: Contrato): string {
  return [
    k.orgao_nome,
    k.data === null ? null : formatarData(k.data),
    k.valor_homologado === null ? null : formatarValor(k.valor_homologado),
    k.desconto === null ? null : `desconto ${formatarPercentual(k.desconto)}`,
    k.origem === 'PNCP' ? null : `fonte ${k.origem}`,
  ]
    .filter(p => p !== null)
    .join(', ');
}

const POUCAS = <Token label="poucas amostras" size="sm" color="yellow" />;

const hhi = (v: string) => Number(v).toLocaleString('pt-BR', {maximumFractionDigits: 2});

function Concentracao({c}: {c: Concorrencia['concentracao']}) {
  if (c.amostras === 0 || c.maior_participacao === null || c.hhi === null) return null;
  return (
    <HStack gap={2} align="center">
      <Text type="body">
        Concentração no órgão: {c.maior_nome} levou {formatarPercentual(c.maior_participacao)}{' '}
        de {contratacoes(c.amostras)} · HHI {hhi(c.hhi)} (1 = um fornecedor só)
      </Text>
      {c.poucas_amostras && POUCAS}
    </HStack>
  );
}

const COLUNAS = [
  {key: 'nome', header: 'Empresa', renderCell: (c: Concorrente) => c.nome},
  {key: 'vitorias', header: 'Vitórias', align: 'end' as const},
  {
    key: 'desconto_mediano',
    header: 'Desconto mediano',
    align: 'end' as const,
    renderCell: (c: Concorrente) => formatarPercentual(c.desconto_mediano),
  },
  {key: 'ultimo', header: 'Último contrato', renderCell: (c: Concorrente) => contrato(c.ultimo)},
];

type Props = {concorrencia: Historico['concorrencia']};

/**
 * Dossiê de concorrência (sem IA): quem ganhou serviço parecido (linhas do edital, mesma UF,
 * estimado ±50%), o incumbente do órgão e a concentração dele.
 */
export function ConcorrentesProvaveis({concorrencia: c}: Props) {
  if (c === null) return null;
  return (
    <VStack gap={2}>
      <VStack gap={0}>
        <HStack gap={2} align="center">
          <Heading level={3}>Concorrentes prováveis</Heading>
          {c.poucas_amostras && POUCAS}
        </HStack>
        <Text type="supporting" color="secondary">
          {recorte(c)} · {contratacoes(c.amostras)} com vencedor, todos os órgãos
        </Text>
      </VStack>
      {c.incumbente !== null && (
        <Text type="body">
          Última contratação parecida do órgão: {c.incumbente.nome} (
          {contrato(c.incumbente.contrato)})
        </Text>
      )}
      <Concentracao c={c.concentracao} />
      {c.concorrentes.length > 0 ? (
        <Table
          data={c.concorrentes}
          columns={COLUNAS}
          idKey={k => k.ultimo.id_publico}
          density="compact"
        />
      ) : (
        <Text type="body" color="secondary">
          Nenhum vencedor no recorte.
        </Text>
      )}
      <Text type="supporting" color="secondary">
        Quem venceu antes, não quem vai disputar: o PNCP não publica os perdedores.
      </Text>
    </VStack>
  );
}
