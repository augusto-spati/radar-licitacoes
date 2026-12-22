import {Fragment, type ReactNode} from 'react';
import * as stylex from '@stylexjs/stylex';
import {CheckboxList, CheckboxListItem} from '@astryxdesign/core/CheckboxList';
import {Grid} from '@astryxdesign/core/Grid';
import {ListInput, type ListInputColumn} from '@astryxdesign/core/ListInput';
import {RadioList, RadioListItem} from '@astryxdesign/core/RadioList';
import {Selector} from '@astryxdesign/core/Selector';
import {VStack} from '@astryxdesign/core/Stack';
import {proportional, Table} from '@astryxdesign/core/Table';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {spacingVars} from '@astryxdesign/core/theme/tokens.stylex';
import {
  type AtestadoRascunho,
  type BaseRascunho,
  DOCUMENTOS,
  type ErrosPerfil,
  INDICES,
  PORTES,
  QUALIFICACOES,
  type Rascunho,
  type SecaoPerfil,
  type SimNao,
  UFS_DO_BRASIL,
  atestadoEmBranco,
  baseEmBranco,
  nomeDoIndice,
  opcoesDaLista,
  secaoPorId,
} from '../dados/perfil';

const estilos = stylex.create({
  // Um atalho rola a tela até o título: a folga o deixa abaixo da barra do topo do celular.
  titulo: {scrollMarginTop: `calc(${spacingVars['--spacing-12']} + ${spacingVars['--spacing-6']})`},
});

type Props = {
  rascunho: Rascunho;
  /** `campo` é a chave de erro que a mudança resolve (numa lista, o prefixo das linhas). */
  aoMudar: (rascunho: Rascunho, campo: string) => void;
  /** Mensagem por campo (chave: o caminho do campo na API). */
  erros: ErrosPerfil;
  /** Sem permissão: os campos aparecem, mas nada pode ser alterado. */
  somenteLeitura: boolean;
  /** Gravando: os campos e os botões das listas não aceitam mudança até a resposta chegar. */
  travado: boolean;
  /** Recebe o título de cada seção, para a página rolar a tela até ele. */
  aoMontarTitulo: (secao: SecaoPerfil, titulo: HTMLHeadingElement | null) => void;
};

const OPCOES_DE_PORTE = Object.entries(PORTES).map(([value, label]) => ({value, label}));
const OPCOES_DE_UF = UFS_DO_BRASIL.map(uf => ({value: uf, label: uf}));
const ehPorte = (valor: string | null): valor is keyof typeof PORTES =>
  valor !== null && Object.hasOwn(PORTES, valor);
const ehSimNao = (valor: string): valor is SimNao => ['', 'sim', 'nao'].includes(valor);

const statusDe = (erros: ErrosPerfil, chave: string) =>
  Object.hasOwn(erros, chave) ? {type: 'error' as const, message: erros[chave]} : undefined;

type PropsSecao = Pick<Props, 'aoMontarTitulo'> & {
  id: SecaoPerfil;
  /** Uma frase sobre para que servem os dados da seção. */
  descricao?: string;
  children: ReactNode;
};

/** Uma seção do formulário: título (que recebe o foco quando um atalho leva até ela) e campos. */
function Secao({id, descricao, aoMontarTitulo, children}: PropsSecao) {
  const {titulo} = secaoPorId(id);
  return (
    <VStack gap={4} role="region" aria-label={titulo}>
      <VStack gap={1}>
        <Heading
          level={2}
          tabIndex={-1}
          ref={elemento => aoMontarTitulo(id, elemento)}
          xstyle={estilos.titulo}>
          {titulo}
        </Heading>
        {descricao !== undefined && <Text color="secondary">{descricao}</Text>}
      </VStack>
      {children}
    </VStack>
  );
}

type Largura = ReturnType<typeof proportional>;
/** Uma coluna de uma lista editável do perfil (atestados, bases). */
type Coluna<T> = {
  chave: keyof T & string;
  titulo: string;
  largura: Largura;
  tipo?: 'decimal' | 'uf';
};

/** O campo de uma célula da lista: texto, número com vírgula ou UF. */
function colunaEditavel<T extends Record<string, string>>(coluna: Coluna<T>): ListInputColumn<T> {
  const {chave, titulo, largura, tipo} = coluna;
  return {
    key: chave,
    header: titulo,
    width: largura,
    renderInput: ({item, label, isLabelHidden, status, statusVariant, isDisabled, updateItem}) => {
      // `isDisabled` vem da lista: ela trava inteira enquanto o perfil é gravado.
      const comuns = {label, isLabelHidden, status, statusVariant, isDisabled};
      const mudar = (valor: string | null) => updateItem({...item, [chave]: valor ?? ''}, chave);
      return tipo === 'uf' ? (
        <Selector
          {...comuns}
          options={OPCOES_DE_UF}
          value={item[chave] || null}
          onChange={mudar}
          placeholder="UF"
          hasClear
        />
      ) : (
        <TextInput
          {...comuns}
          value={item[chave]}
          onChange={mudar}
          inputMode={tipo === 'decimal' ? 'decimal' : undefined}
        />
      );
    },
  };
}

type PropsLista<T> = Pick<Props, 'erros' | 'somenteLeitura' | 'travado'> & {
  rotulo: string;
  /** Como o Astryx chama cada linha ("Adicionar atestado"). */
  nomeDoItem: string;
  /** O prefixo das chaves de erro das linhas (`atestados`, `aderencia.bases`). */
  prefixo: string;
  colunas: Coluna<T>[];
  linhas: T[];
  criar: () => T;
  vazio: string;
  aoMudar: (linhas: T[]) => void;
};

/**
 * Uma lista do perfil com adicionar, editar e remover (`ListInput` do Astryx: no celular cada
 * linha vira um bloco com os rótulos). Para quem só lê, a mesma lista numa tabela.
 */
function ListaDoPerfil<T extends Record<string, string> & {id: string}>(props: PropsLista<T>) {
  const {rotulo, nomeDoItem, prefixo, colunas, linhas, criar, vazio, aoMudar} = props;
  const {erros, somenteLeitura, travado} = props;
  if (somenteLeitura) {
    return linhas.length === 0 ? (
      <Text color="secondary">{vazio}</Text>
    ) : (
      <Table
        aria-label={rotulo}
        data={linhas}
        idKey="id"
        columns={colunas.map(c => ({
          key: c.chave,
          header: c.titulo,
          width: c.largura,
          renderCell: (linha: T) => linha[c.chave] || '—',
        }))}
      />
    );
  }
  return (
    <ListInput
      label={rotulo}
      isLabelHidden
      itemName={nomeDoItem}
      value={linhas}
      onChange={aoMudar}
      getItemKey={linha => linha.id}
      createItem={criar}
      columns={colunas.map(colunaEditavel)}
      isDisabled={travado}
      status={statusDe(erros, prefixo)}
      getItemStatus={(_linha, n) => statusDe(erros, `${prefixo}.${n}`)}
      getFieldStatus={(_linha, chave, n) => statusDe(erros, `${prefixo}.${n}.${chave}`)}
    />
  );
}

// Pesos iguais aos pisos (em décimos), como nas outras tabelas.
const COLUNAS_DO_ATESTADO: Coluna<AtestadoRascunho>[] = [
  {chave: 'descricao', titulo: 'Serviço atestado', largura: proportional(30, {minWidth: 300})},
  {chave: 'termos', titulo: 'Termos', largura: proportional(18, {minWidth: 180})},
  {chave: 'quantidade', titulo: 'Quantidade', largura: proportional(11, {minWidth: 110}), tipo: 'decimal'},
  {chave: 'unidade', titulo: 'Unidade', largura: proportional(8, {minWidth: 80})},
];
const COLUNAS_DA_BASE: Coluna<BaseRascunho>[] = [
  {chave: 'nome', titulo: 'Nome', largura: proportional(22, {minWidth: 220})},
  {chave: 'municipio', titulo: 'Município', largura: proportional(20, {minWidth: 200})},
  {chave: 'uf', titulo: 'UF', largura: proportional(10, {minWidth: 100}), tipo: 'uf'},
  {chave: 'raio_km', titulo: 'Raio (km)', largura: proportional(11, {minWidth: 110}), tipo: 'decimal'},
];

/** Depois de marcar ou desmarcar: os que já estavam, na ordem em que estavam, e os novos no fim. */
const naOrdem = (antes: readonly string[], agora: readonly string[]): string[] => [
  ...antes.filter(v => agora.includes(v)),
  ...agora.filter(v => !antes.includes(v)),
];

type PropsMarcados = Pick<Props, 'somenteLeitura' | 'travado'> & {
  rotulo: string;
  descricao: string;
  catalogo: Record<string, string>;
  marcados: string[];
  obrigatorio?: boolean;
  erro: ReturnType<typeof statusDe>;
  aoMudar: (marcados: string[]) => void;
};

/** Uma lista fechada do perfil (qualificações, documentos) em caixas de marcar. */
function Marcados(props: PropsMarcados) {
  const {rotulo, descricao, catalogo, marcados, obrigatorio = false, erro, aoMudar} = props;
  return (
    <CheckboxList
      label={rotulo}
      description={descricao}
      value={marcados}
      onChange={novos => aoMudar(naOrdem(marcados, novos))}
      density="compact"
      isRequired={obrigatorio}
      isReadOnly={props.somenteLeitura}
      isDisabled={props.travado}
      status={erro}>
      {opcoesDaLista(catalogo, marcados).map(({valor, rotulo: nome}) => (
        <CheckboxListItem key={valor} value={valor} label={nome} />
      ))}
    </CheckboxList>
  );
}

type PropsEscolha = Pick<Props, 'somenteLeitura' | 'travado'> & {
  rotulo: string;
  valor: SimNao;
  erro: ReturnType<typeof statusDe>;
  aoMudar: (valor: SimNao) => void;
};

/** Pergunta de sim ou não, obrigatória; no perfil em branco nenhuma das duas vem marcada. */
function SimOuNao({rotulo, valor, erro, somenteLeitura, travado, aoMudar}: PropsEscolha) {
  return (
    <RadioList
      label={rotulo}
      value={valor}
      onChange={novo => aoMudar(ehSimNao(novo) ? novo : '')}
      orientation="horizontal"
      isRequired
      isDisabled={somenteLeitura || travado}
      status={erro}>
      <RadioListItem value="sim" label="Sim" />
      <RadioListItem value="nao" label="Não" />
    </RadioList>
  );
}

// Campos lado a lado enquanto couber; no celular, um por linha.
const EM_COLUNAS = {minWidth: 180, max: 4};
const EM_DUAS = {minWidth: 280, max: 2};

/**
 * O formulário do perfil da empresa, em seções, sobre o rascunho (`dados/perfil.ts`). Não grava
 * nem valida: mostra os campos, os erros que a página lhe passa e devolve o rascunho alterado.
 */
export function FormularioPerfil(props: Props) {
  const {rascunho, aoMudar, erros, somenteLeitura, travado, aoMontarTitulo} = props;
  const comuns = {aoMontarTitulo};
  const modo = {somenteLeitura, travado};
  const erro = (chave: string) => statusDe(erros, chave);
  /** Um campo de número (dinheiro, índice ou percentual), em texto com vírgula. */
  const decimal = (
    rotulo: string,
    valor: string,
    chave: string,
    trocar: (texto: string) => Rascunho,
    extras: {isRequired?: boolean; labelTooltip?: string} = {},
  ) => (
    <TextInput
      label={rotulo}
      value={valor}
      onChange={texto => aoMudar(trocar(texto), chave)}
      inputMode="decimal"
      isReadOnly={somenteLeitura}
      isDisabled={travado}
      status={erro(chave)}
      {...extras}
    />
  );
  return (
    <VStack gap={8}>
      <Secao id="gerais" {...comuns}>
        <Grid columns={EM_COLUNAS} gap={4}>
          <Selector
            label="Porte"
            options={OPCOES_DE_PORTE}
            value={rascunho.porte === '' ? undefined : rascunho.porte}
            onChange={porte => aoMudar({...rascunho, porte: ehPorte(porte) ? porte : ''}, 'porte')}
            placeholder="Escolha"
            isRequired
            isReadOnly={somenteLeitura}
            isDisabled={travado}
            status={erro('porte')}
          />
          <Selector
            label="UF da sede"
            options={OPCOES_DE_UF}
            value={rascunho.uf_sede || null}
            onChange={uf => aoMudar({...rascunho, uf_sede: uf ?? ''}, 'uf_sede')}
            placeholder="Escolha"
            hasClear
            isReadOnly={somenteLeitura}
            isDisabled={travado}
            status={erro('uf_sede')}
          />
          {decimal('Capital social (R$)', rascunho.capital_social, 'capital_social', texto => ({
            ...rascunho,
            capital_social: texto,
          }))}
          {decimal(
            'Patrimônio líquido (R$)',
            rascunho.patrimonio_liquido,
            'patrimonio_liquido',
            texto => ({...rascunho, patrimonio_liquido: texto}),
          )}
        </Grid>
      </Secao>

      <Secao id="indices" descricao="Os índices do último balanço." {...comuns}>
        <Grid columns={EM_COLUNAS} gap={4}>
          {INDICES.map(indice => (
            <Fragment key={indice}>
              {decimal(
                nomeDoIndice(indice),
                rascunho.indices[indice],
                `indices_contabeis.${indice}`,
                texto => ({...rascunho, indices: {...rascunho.indices, [indice]: texto}}),
              )}
            </Fragment>
          ))}
        </Grid>
      </Secao>

      <Secao
        id="atestados"
        descricao="O que a FR já executou e comprova. Os termos, separados por vírgula e sem acento, são as palavras que ligam o atestado ao serviço pedido no edital."
        {...comuns}>
        <ListaDoPerfil
          rotulo="Atestados técnicos"
          nomeDoItem="atestado"
          prefixo="atestados"
          colunas={COLUNAS_DO_ATESTADO}
          linhas={rascunho.atestados}
          criar={atestadoEmBranco}
          vazio="Nenhum atestado informado."
          aoMudar={atestados => aoMudar({...rascunho, atestados}, 'atestados')}
          erros={erros}
          {...modo}
        />
      </Secao>

      <Secao id="qualificacoes" {...comuns}>
        <Grid columns={EM_DUAS} gap={6}>
          <Marcados
            rotulo="Qualificações"
            descricao="O que a FR e os profissionais dela cumprem."
            catalogo={QUALIFICACOES}
            marcados={rascunho.qualificacoes}
            erro={erro('qualificacoes')}
            aoMudar={qualificacoes => aoMudar({...rascunho, qualificacoes}, 'qualificacoes')}
            {...modo}
          />
          <Marcados
            rotulo="Documentos de habilitação"
            descricao="Os que a FR tem em dia."
            catalogo={DOCUMENTOS}
            marcados={rascunho.documentos}
            obrigatorio
            erro={erro('documentos')}
            aoMudar={documentos => aoMudar({...rascunho, documentos}, 'documentos')}
            {...modo}
          />
        </Grid>
      </Secao>

      <Secao id="condicoes" {...comuns}>
        <Grid columns={EM_DUAS} gap={4}>
          {decimal(
            'Garantia máxima aceita (%)',
            rascunho.garantia_maxima_percentual,
            'garantia_maxima_percentual',
            texto => ({...rascunho, garantia_maxima_percentual: texto}),
            {isRequired: true, labelTooltip: 'O maior percentual de garantia que a FR aceita prestar.'},
          )}
          {decimal(
            'Subcontratação necessária (%)',
            rascunho.subcontratacao_percentual,
            'subcontratacao_percentual',
            texto => ({...rascunho, subcontratacao_percentual: texto}),
            {labelTooltip: 'Quanto do contrato a FR precisa subcontratar. Zero: executa tudo sozinha.'},
          )}
          <SimOuNao
            rotulo="Faz visita técnica?"
            valor={rascunho.faz_visita_tecnica}
            erro={erro('faz_visita_tecnica')}
            aoMudar={valor => aoMudar({...rascunho, faz_visita_tecnica: valor}, 'faz_visita_tecnica')}
            {...modo}
          />
          <SimOuNao
            rotulo="Depende de consórcio para participar?"
            valor={rascunho.depende_de_consorcio}
            erro={erro('depende_de_consorcio')}
            aoMudar={valor =>
              aoMudar({...rascunho, depende_de_consorcio: valor}, 'depende_de_consorcio')
            }
            {...modo}
          />
        </Grid>
      </Secao>

      <Secao
        id="encaixe"
        descricao="O tamanho de obra e os lugares em que a FR opera: entram na nota de encaixe de cada edital."
        {...comuns}>
        <Grid columns={EM_COLUNAS} gap={4}>
          {decimal(
            'Valor máximo de obra (R$)',
            rascunho.valor_maximo_obra,
            'valor_maximo_obra',
            texto => ({...rascunho, valor_maximo_obra: texto}),
          )}
        </Grid>
        <VStack gap={2}>
          <Heading level={3}>Bases de operação</Heading>
          <ListaDoPerfil
            rotulo="Bases de operação"
            nomeDoItem="local de operação"
            prefixo="aderencia.bases"
            colunas={COLUNAS_DA_BASE}
            linhas={rascunho.bases}
            criar={baseEmBranco}
            vazio="Nenhuma base informada."
            aoMudar={bases => aoMudar({...rascunho, bases}, 'aderencia.bases')}
            erros={erros}
            {...modo}
          />
        </VStack>
      </Secao>
    </VStack>
  );
}
