import * as stylex from '@stylexjs/stylex';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {proportional, Table, type TableColumn} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {formatarData, formatarPercentual, formatarValor, nomeLinha} from '../dados/formatos';
import type {Historico} from '../dados/tipos';

type Concorrencia = NonNullable<Historico['concorrencia']>;
type Concorrente = Concorrencia['concorrentes'][number];
type Contrato = Concorrente['ultimo'];

const contar = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;

/** "Perdas, SP, estimado de R$ 500 mil a R$ 1,50 mi". */
function recorte(c: Concorrencia): string {
  const linhas = c.linhas.length === 0 ? 'todas as linhas' : c.linhas.map(nomeLinha).join(' ou ');
  const valor =
    c.valor_minimo === null || c.valor_maximo === null
      ? 'qualquer valor'
      : `estimado de ${formatarValor(c.valor_minimo)} a ${formatarValor(c.valor_maximo)}`;
  return [linhas, c.uf ?? 'todas as UFs', valor].join(', ');
}

/** "4 contratações com vencedor, todos os órgãos (1 de pessoa física, não listada)". */
function amostra(c: Concorrencia): string {
  const total = `${contar(c.amostras, 'contratação', 'contratações')} com vencedor, todos os órgãos`;
  if (c.pessoas_fisicas === 0) return total;
  const pf = c.pessoas_fisicas === 1 ? 'não listada' : 'não listadas';
  return `${total} (${c.pessoas_fisicas} de pessoa física, ${pf})`;
}

/** "Órgão X, resultado em 10/05/2026, homologado R$ 800 mil, desconto 20%" (só o que veio). */
function contrato(k: Contrato): string {
  return [
    k.orgao_nome,
    k.data === null ? null : `resultado em ${formatarData(k.data)}`,
    k.valor_homologado === null ? null : `homologado ${formatarValor(k.valor_homologado)}`,
    k.desconto === null ? null : `desconto ${formatarPercentual(k.desconto)}`,
    k.origem === 'PNCP' ? null : `fonte ${k.origem}`,
  ]
    .filter(p => p !== null)
    .join(', ');
}

/** "20% (n=3)"; sem mediana (menos de 3), "— (n=2)". */
function mediana(c: Concorrente): string {
  if (c.descontos === 0) return '—';
  return `${formatarPercentual(c.desconto_mediano)} (n=${c.descontos})`;
}

const POUCAS = <Token label="poucas amostras" size="sm" color="yellow" />;

const decimal = (v: string) => Number(v).toLocaleString('pt-BR', {maximumFractionDigits: 2});

function Concentracao({k}: {k: Concorrencia['concentracao']}) {
  // Com menos de 5 vitórias de empresa a API não manda participação nem HHI.
  if (k.maior_participacao === null || k.hhi === null || k.maiores.length === 0) return null;
  const parte = formatarPercentual(k.maior_participacao);
  const quem =
    k.maiores.length === 1
      ? `${k.maiores[0]} levou ${parte}`
      : `empate entre ${k.maiores.join(' e ')}, com ${parte} cada`;
  return (
    <Text type="body">
      Concentração no órgão: {quem} de {contar(k.amostras, 'vitória', 'vitórias')} de empresa ·
      HHI {decimal(k.hhi)} (1 = um fornecedor só)
    </Text>
  );
}

/** Número numa linha só, com algarismos de largura igual (as colunas alinham). */
const numero = (texto: string) => (
  <Text type="inherit" textWrap="nowrap" hasTabularNumbers>
    {texto}
  </Text>
);

// O selo da fonte não encolhe: quem corta é o nome do órgão.
const estilos = stylex.create({fixo: {flexShrink: 0}});

/** Fonte (se não for o PNCP) e o órgão do último contrato numa linha; o nome inteiro no tooltip. */
function Orgao({k}: {k: Contrato}) {
  return (
    <HStack gap={1} vAlign="center">
      {k.origem !== 'PNCP' && (
        <Token label={k.origem} size="sm" color="gray" xstyle={estilos.fixo} />
      )}
      <Text type="inherit" maxLines={1}>
        {k.orgao_nome}
      </Text>
    </HStack>
  );
}

// Empresa e órgão dividem o espaço; os números ficam na largura deles, sem quebrar.
const COLUNAS: TableColumn<Concorrente>[] = [
  {key: 'nome', header: 'Empresa', width: proportional(16, {minWidth: 160}), renderCell: c => c.nome},
  {
    key: 'vitorias',
    header: 'Vitórias',
    align: 'end',
    width: proportional(6.4, {minWidth: 64}),
    renderCell: c => numero(String(c.vitorias)),
  },
  {
    key: 'desconto_mediano',
    header: 'Desconto mediano',
    align: 'end',
    width: proportional(8.4, {minWidth: 84}),
    renderCell: c => numero(mediana(c)),
  },
  {
    key: 'orgao',
    header: 'Último contrato',
    width: proportional(14, {minWidth: 140}),
    renderCell: c => <Orgao k={c.ultimo} />,
  },
  {
    key: 'data',
    header: 'Resultado',
    width: proportional(8.4, {minWidth: 84}),
    renderCell: c => numero(c.ultimo.data === null ? '—' : formatarData(c.ultimo.data)),
  },
  {
    key: 'homologado',
    header: 'Homologado',
    align: 'end',
    width: proportional(9.2, {minWidth: 92}),
    renderCell: c => numero(formatarValor(c.ultimo.valor_homologado)),
  },
  {
    key: 'desconto',
    header: 'Desconto',
    align: 'end',
    width: proportional(8.8, {minWidth: 88}),
    renderCell: c => numero(c.ultimo.desconto === null ? '—' : formatarPercentual(c.ultimo.desconto)),
  },
];

type Props = {concorrencia: Historico['concorrencia']};

/**
 * Dossiê de concorrência (sem IA): quem ganhou serviço parecido (linhas do edital, mesma UF,
 * estimado ±50%), o último vencedor do órgão na linha e a concentração dele. Pessoa física
 * não aparece (LGPD), só é contada.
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
          {recorte(c)} · {amostra(c)}
        </Text>
      </VStack>
      {c.incumbente !== null && (
        <HStack gap={2} align="center">
          <Text type="body">
            Último vencedor do órgão nesta linha: {c.incumbente.nome} (
            {contrato(c.incumbente.contrato)})
          </Text>
          {c.incumbente.na_faixa === false && (
            <Token label="fora da faixa de valor" size="sm" color="gray" />
          )}
        </HStack>
      )}
      <Concentracao k={c.concentracao} />
      {c.concorrentes.length > 0 ? (
        <Table
          aria-label="Concorrentes prováveis"
          data={c.concorrentes}
          columns={COLUNAS}
          idKey={k => k.ultimo.id_publico}
          density="compact"
        />
      ) : (
        <Text type="body" color="secondary">
          Nenhuma empresa venceu no recorte.
        </Text>
      )}
      <Text type="supporting" color="secondary">
        Quem venceu antes, não quem vai disputar: o PNCP não publica os perdedores.
      </Text>
    </VStack>
  );
}
