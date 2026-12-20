import {useMemo, useRef, useState} from 'react';
import * as stylex from '@stylexjs/stylex';
import {useNavigate} from 'react-router';
import {CommandPalette, CommandPaletteInput} from '@astryxdesign/core/CommandPalette';
import {useHotkeys} from '@astryxdesign/core/hooks';
import {VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import type {SearchableItem, SearchSource} from '@astryxdesign/core/Typeahead';
import {useFonte} from '../dados/FonteContext';
import {localidadeDoEdital} from '../dados/formatos';
import type {EditalResumo} from '../dados/tipos';

type Pagina = {caminho: string; nome: string};
type Props = {
  /** As páginas do menu, na ordem dele (quem monta a paleta as tira de `rotas`). */
  paginas: readonly Pagina[];
};

// O grupo do item na lista e, nos editais, a linha de apoio (órgão e local).
type Item = SearchableItem<{group: string; apoio?: string; busca: string}>;

const estilos = stylex.create({
  // O objeto do edital é longo: a linha ocupa a largura da paleta e corta com reticências.
  edital: {minWidth: 0, width: '100%'},
});

const GRUPO_PAGINAS = 'Páginas';
const GRUPO_EDITAIS = 'Editais abertos';
// A lista é para escolher, não para ler: os primeiros que casam bastam.
const MAX_EDITAIS = 20;

/** Sem acento e em minúsculas: "licitacao" acha "Licitação". */
const semAcento = (texto: string): string =>
  texto.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase();

const itemDaPagina = ({caminho, nome}: Pagina): Item => ({
  id: caminho,
  label: nome,
  auxiliaryData: {group: GRUPO_PAGINAS, busca: semAcento(nome)},
});

const hrefDoEdital = (id: string) => `/edital/${encodeURIComponent(id)}`;

const itemDoEdital = (e: EditalResumo): Item => ({
  id: hrefDoEdital(e.id_publico),
  label: e.objeto,
  auxiliaryData: {
    group: GRUPO_EDITAIS,
    apoio: `${e.orgao_nome} · ${localidadeDoEdital(e)}`,
    busca: semAcento(`${e.objeto} ${e.orgao_nome}`),
  },
});

// Todas as palavras digitadas precisam aparecer (no nome da página, ou no objeto ou órgão).
const casa = (item: Item, palavras: string[]): boolean =>
  palavras.every(palavra => item.auxiliaryData?.busca.includes(palavra));

/**
 * Paleta de comandos (Ctrl K, ou Cmd K no Mac), em qualquer tela: lista as páginas do menu e
 * busca, por objeto ou órgão, entre os editais abertos, que só são carregados quando a paleta
 * abre. Escolher um item navega para ele.
 */
export function PaletaComandos({paginas}: Props) {
  const fonte = useFonte();
  const navegar = useNavigate();
  const [aberta, setAberta] = useState(false);
  // Os editais desta abertura; se a leitura falhar, a paleta segue só com as páginas.
  const editais = useRef<Promise<Item[]>>(Promise.resolve([]));

  const abrirOuFechar = () => {
    if (!aberta) {
      editais.current = fonte.listar({}).then(
        lista => lista.editais.map(itemDoEdital),
        () => [],
      );
    }
    setAberta(!aberta);
  };
  // Vale também com o foco num campo de texto: é o atalho de sair de onde se está.
  useHotkeys([{keys: 'mod+k', onPress: abrirOuFechar, allowInInputs: true}]);

  const origem = useMemo((): SearchSource<Item> => {
    const dasPaginas = paginas.map(itemDaPagina);
    return {
      bootstrap: () => dasPaginas,
      search: async consulta => {
        const palavras = semAcento(consulta).split(/\s+/).filter(Boolean);
        const dosEditais = (await editais.current).filter(item => casa(item, palavras));
        return [
          ...dasPaginas.filter(item => casa(item, palavras)),
          ...dosEditais.slice(0, MAX_EDITAIS),
        ];
      },
    };
  }, [paginas]);

  return (
    <CommandPalette<Item>
      isOpen={aberta}
      onOpenChange={setAberta}
      searchSource={origem}
      // O id do item é o caminho dele.
      onValueChange={caminho => {
        if (caminho !== '') void navegar(caminho);
      }}
      label="Ir para"
      input={
        <CommandPaletteInput
          label="Buscar página ou edital"
          placeholder="Ir para uma página ou buscar edital por objeto ou órgão"
        />
      }
      emptySearchText="Nenhuma página ou edital aberto com esse texto."
      emptyBootstrapText="Digite para buscar."
      renderItem={item =>
        item.auxiliaryData?.apoio === undefined ? (
          item.label
        ) : (
          <VStack gap={0} xstyle={estilos.edital}>
            <Text type="body" maxLines={1} hasTruncateTooltip={false}>
              {item.label}
            </Text>
            <Text type="supporting" color="secondary" maxLines={1} hasTruncateTooltip={false}>
              {item.auxiliaryData.apoio}
            </Text>
          </VStack>
        )
      }
    />
  );
}
