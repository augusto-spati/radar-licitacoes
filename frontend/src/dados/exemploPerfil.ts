// O perfil da empresa na fonte de exemplo. Tudo aqui é FICTÍCIO (o exemplo é público): os
// valores são os do perfil de exemplo do repositório (`config/perfil.toml`), e nenhum é de
// empresa real. As regras repetem o que a API faz: decimal vira texto, e três recusas com a
// mesma frase do `PUT /api/perfil`, para a tela ter o que mostrar no campo.
import {erroApi} from './exemploAcoes';
import {nomeCampo} from './formatos';
import type {DadosPerfil, DadosPerfilIn, ItemAnalise, PendenciaPerfil} from './tipos';

// A mesma frase do 409 de `PUT /api/perfil` (radar.api.modelos_perfil).
export const DETALHE_PERFIL_ALTERADO =
  'o perfil foi alterado por outra pessoa; recarregue a página antes de salvar';

/** Quando o perfil de exemplo "foi carregado" (a primeira linha do histórico). */
export const PERFIL_FICTICIO_EM = '2026-11-20T10:00:00-03:00';

// Coerente com a análise de exemplo: capital de R$ 1.000.000,00, LG de 1,8, participa sozinha e
// não informa a subcontratação (é a pendência que a tela mostra). A sede e o teto de obra são
// os do `PERFIL_EXEMPLO` da ordenação.
export const PERFIL_FICTICIO: DadosPerfil = {
  porte: 'demais',
  uf_sede: 'MG',
  capital_social: '1000000',
  patrimonio_liquido: '1500000',
  garantia_maxima_percentual: '5',
  faz_visita_tecnica: true,
  depende_de_consorcio: false,
  subcontratacao_percentual: null,
  valor_maximo_obra: '5000000',
  documentos: [
    'certidao_federal',
    'certidao_fgts',
    'certidao_trabalhista',
    'certidao_estadual',
    'certidao_municipal',
    'certidao_falencia',
    'balanco_patrimonial',
    'contrato_social',
  ],
  qualificacoes: ['registro_crea', 'responsavel_tecnico', 'vinculo_profissional'],
  indices_contabeis: {lg: '1.80', lc: '2.10', sg: '2.50', eg: '0.42'},
  atestados: [
    {
      descricao: 'Pesquisa de vazamentos não visíveis com geofone (exemplo)',
      termos: ['vazamento', 'vazamentos', 'geofone'],
      quantidade: '1500',
      unidade: 'km',
    },
    {
      descricao: 'Substituição de hidrômetros (exemplo)',
      termos: ['hidrometro', 'hidrometros'],
      quantidade: '20000',
      unidade: 'un',
    },
    {
      descricao: 'Execução de rede de distribuição de água (exemplo)',
      termos: ['rede de agua', 'rede de distribuicao'],
      quantidade: '30000',
      unidade: 'm',
    },
  ],
  aderencia: {
    pesos: {},
    linhas: {},
    ajustes: {},
    raio_km: 300,
    valor_min: '200000',
    valor_max: '2000000',
    valor_consorcio_max: '50000000',
    tipos_cliente: ['autarquia_saneamento', 'estatal_saneamento'],
    bases: [
      {nome: 'Sede (exemplo)', municipio: 'Belo Horizonte', uf: 'MG', raio_km: null},
      {nome: 'Escritório (exemplo)', municipio: 'Campinas', uf: 'SP', raio_km: 200},
    ],
  },
};

// O começo do motivo de todo item que fica a verificar por falta de dado no perfil
// (radar.analise.comparacao.MOTIVO_SEM_DADO_NO_PERFIL).
const MOTIVO_SEM_DADO_NO_PERFIL = 'o perfil não informa';

/**
 * As pendências como `GET /api/perfil/pendencias`: por campo, em quantos editais abertos a
 * análise ficou a verificar porque o perfil não informa o dado; do mais pedido para o menos.
 * `analises` traz os itens da análise de cada edital aberto.
 */
export function pendenciasExemplo(analises: Pick<ItemAnalise, 'campo' | 'situacao' | 'motivo'>[][]) {
  const contagem = new Map<string, number>();
  for (const itens of analises) {
    const campos = itens
      .filter(i => i.situacao === 'verificar' && i.motivo.startsWith(MOTIVO_SEM_DADO_NO_PERFIL))
      .map(i => i.campo);
    for (const campo of new Set(campos)) contagem.set(campo, (contagem.get(campo) ?? 0) + 1);
  }
  return [...contagem]
    .sort(([a, x], [b, y]) => y - x || a.localeCompare(b))
    .map(([campo, editais]): PendenciaPerfil => ({campo, rotulo: nomeCampo(campo), editais}));
}

type Decimal = number | string | null | undefined;
const emTexto = (valor: Decimal): string | null => (valor == null ? null : String(valor));
const recusar = (campo: string, motivo: string) => erroApi(422, `${campo}: ${motivo}`);

/** O perfil como a API o guarda e devolve (decimais em texto), ou a recusa (422) dela. */
export function perfilGravadoExemplo(dados: DadosPerfilIn): DadosPerfil {
  if (Number(dados.capital_social ?? 0) < 0) {
    throw recusar('capital_social', 'tem de ser maior ou igual a 0');
  }
  if (Number(dados.subcontratacao_percentual ?? 0) > 100) {
    throw recusar('subcontratacao_percentual', 'tem de ser menor ou igual a 100');
  }
  const semServico = dados.atestados.findIndex(a => a.descricao.trim() === '');
  if (semServico >= 0) {
    throw recusar(`atestados.${semServico}.descricao`, 'diga qual é o serviço do atestado');
  }
  const {indices_contabeis: indices, aderencia} = dados;
  return {
    ...dados,
    capital_social: emTexto(dados.capital_social),
    patrimonio_liquido: emTexto(dados.patrimonio_liquido),
    garantia_maxima_percentual: String(dados.garantia_maxima_percentual),
    subcontratacao_percentual: emTexto(dados.subcontratacao_percentual),
    valor_maximo_obra: emTexto(dados.valor_maximo_obra),
    indices_contabeis: {
      lg: emTexto(indices.lg),
      lc: emTexto(indices.lc),
      sg: emTexto(indices.sg),
      eg: emTexto(indices.eg),
    },
    atestados: dados.atestados.map(a => ({...a, quantidade: String(a.quantidade)})),
    aderencia:
      aderencia == null
        ? null
        : {
            ...aderencia,
            valor_min: emTexto(aderencia.valor_min),
            valor_max: emTexto(aderencia.valor_max),
            valor_consorcio_max: emTexto(aderencia.valor_consorcio_max),
          },
  };
}
