import {Collapsible} from '@astryxdesign/core/Collapsible';
import {List, ListItem} from '@astryxdesign/core/List';
import {VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {formatarDataHora, formatarReais} from '../dados/formatos';
import type {EditalDetalhe} from '../dados/tipos';

type Mudanca = EditalDetalhe['mudancas'][number];

const ROTULOS: Record<Mudanca['campo'], string> = {
  data_encerramento_proposta: 'Encerramento das propostas',
  data_abertura_proposta: 'Abertura das propostas',
  situacao: 'Situação',
  valor_estimado: 'Valor estimado',
  objeto: 'Objeto',
  modalidade: 'Modalidade',
  documento_novo: 'Documento novo',
};

// Classes do anexo novo, tiradas do nome pelo back (radar.editais.mudancas.tipo_documento).
const TIPOS_DOCUMENTO: Record<NonNullable<Mudanca['tipo_documento']>, string> = {
  resposta: 'resposta a pedido',
  errata: 'errata',
  retificacao: 'retificação',
  adendo: 'adendo',
  republicacao: 'republicação',
};

function valor(m: Mudanca, v: string | null): string {
  if (m.campo === 'data_encerramento_proposta' || m.campo === 'data_abertura_proposta') {
    return formatarDataHora(v);
  }
  // Por extenso: "R$ 150 mil → R$ 150 mil" esconderia a mudança.
  if (m.campo === 'valor_estimado') return formatarReais(v);
  return v ?? '—';
}

function descricao(m: Mudanca): string {
  if (m.campo === 'documento_novo') return `${ROTULOS[m.campo]}: ${m.valor_novo ?? '—'}`;
  // O objeto inteiro não cabe na linha: o anterior fica no expansível, o novo na seção "Objeto".
  if (m.campo === 'objeto') return 'Objeto alterado';
  return `${ROTULOS[m.campo]}: ${valor(m, m.valor_anterior)} → ${valor(m, m.valor_novo)}`;
}

function quando(m: Mudanca): string {
  const momento = `percebido em ${formatarDataHora(m.momento)}`;
  // A reconciliação fecha o edital que sumiu da leitura da fonte (ou saiu da janela do radar).
  return m.origem === 'reconciliacao' ? `${momento}, na leitura da fonte` : momento;
}

function Detalhes({mudanca}: {mudanca: Mudanca}) {
  const linha = (
    <Text type="supporting" color="secondary">
      {quando(mudanca)}
    </Text>
  );
  if (mudanca.campo !== 'objeto') return linha;
  return (
    <VStack gap={1}>
      {linha}
      <Collapsible trigger="Ver o objeto anterior" defaultIsOpen={false}>
        <Text type="supporting">{mudanca.valor_anterior ?? '—'}</Text>
      </Collapsible>
    </VStack>
  );
}

function ItemMudanca({mudanca}: {mudanca: Mudanca}) {
  const tipo = mudanca.tipo_documento === null ? undefined : TIPOS_DOCUMENTO[mudanca.tipo_documento];
  return (
    <ListItem
      label={descricao(mudanca)}
      description={<Detalhes mudanca={mudanca} />}
      endContent={tipo === undefined ? undefined : <Token label={tipo} size="sm" color="orange" />}
    />
  );
}

/** Bloco "O que mudou" do detalhe: a linha do tempo, da mudança mais nova para a mais velha. */
export function MudancasEdital({mudancas}: {mudancas: Mudanca[]}) {
  return (
    <VStack gap={2}>
      <Heading level={2}>O que mudou</Heading>
      {mudancas.length === 0 ? (
        <Text type="body" color="secondary">
          Nenhuma mudança registrada desde que o radar passou a guardar o histórico do edital.
        </Text>
      ) : (
        <List>
          {mudancas.map((m, i) => (
            <ItemMudanca key={`${m.momento}-${m.campo}-${i}`} mudanca={m} />
          ))}
        </List>
      )}
    </VStack>
  );
}
