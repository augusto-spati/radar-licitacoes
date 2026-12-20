import {useState} from 'react';
import * as stylex from '@stylexjs/stylex';
import {X} from 'lucide-react';
import {Button} from '@astryxdesign/core/Button';
import {CheckboxInput} from '@astryxdesign/core/CheckboxInput';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {List, ListItem} from '@astryxdesign/core/List';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useToast} from '@astryxdesign/core/Toast';
import {mensagemDoErro} from '../dados/fonteApi';
import {useFonte} from '../dados/FonteContext';
import {formatarDataHora} from '../dados/formatos';
import type {Checklist, ItemChecklist, SugestaoChecklist} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';
import {useToques} from '../dados/useToques';
import {Carregando, ErroAoCarregar} from './EstadoCarga';

const estilos = stylex.create({
  // O campo ocupa a linha; o botão fica ao lado, do tamanho do rótulo.
  campo: {flexGrow: 1, minWidth: 0},
});

// O mesmo limite do back (radar.editais.modelos).
const MAX_ITEM = 120;
const FALHA = 'Não foi possível salvar o checklist. Ele voltou ao que era.';

/** Quem marcou e quando; o item recém-tocado ainda não tem autor. */
const quemFez = ({feito, por, em}: ItemChecklist): string | undefined =>
  feito && por !== '' ? `Pronto por ${por} em ${formatarDataHora(em)}` : undefined;

type PropsLista = {id: string; inicial: Checklist};

/** `lista` com `item` de volta na posição `lugar` (a menos que já esteja lá, por `chave`). */
function repor<T>(lista: T[], lugar: number, item: T, chave: (de: T) => string): T[] {
  if (lista.some(outro => chave(outro) === chave(item))) return lista;
  return [...lista.slice(0, lugar), item, ...lista.slice(lugar)];
}
const textoDoItem = (i: ItemChecklist) => i.item;
const textoDaSugestao = (s: SugestaoChecklist) => s.texto;

function Lista({id, inicial}: PropsLista) {
  const fonte = useFonte();
  const mostrar = useToast();
  // Quais itens há e em que ordem, com o que o servidor disse de cada um.
  const [gravados, setGravados] = useState(inicial.itens);
  // A marca de cada item passa por `useToques` (a chave é o texto do item): com dois toques no
  // ar, a falha tardia do antigo não passa por cima do novo, e a falha do novo não esconde o
  // que o antigo gravou.
  const marcas = useToques<ItemChecklist>();
  const itens = gravados.map(i => marcas.de(i.item, i));
  const [sugestoes, setSugestoes] = useState(inicial.sugestoes);
  const [novo, setNovo] = useState('');
  const [recusa, setRecusa] = useState<string | null>(null);

  // A recusa da API com frase própria (o 409 do teto de itens) aparece como veio.
  const avisar = (erro: unknown) =>
    mostrar({type: 'error', body: mensagemDoErro(erro, FALHA), uniqueID: `checklist-${id}`});

  const marcar = (item: ItemChecklist, feito: boolean) => {
    let recusada: unknown;
    const gravar = () =>
      fonte.marcarItem(id, item.item, feito).catch((erro: unknown) => {
        recusada = erro;
        throw erro;
      });
    const original = gravados.find(i => i.item === item.item) ?? item;
    void marcas
      .tocar(item.item, original, {...item, feito, por: ''}, gravar, {})
      .then(resultado => resultado === 'erro' && avisar(recusada));
  };

  /** Põe o item no fim da lista e grava; devolve se gravou (se não, o item sai e a tela avisa). */
  const acrescentar = (texto: string): Promise<boolean> => {
    // Um item com esse texto pode ter existido antes: as marcas dele não valem para o novo.
    marcas.esquecer(texto);
    const naHora = {item: texto, feito: false, por: '', em: new Date().toISOString()};
    setGravados(lista => repor(lista, lista.length, naHora, textoDoItem));
    return fonte.marcarItem(id, texto, false).then(
      gravado => {
        setGravados(lista => lista.map(i => (i.item === gravado.item ? gravado : i)));
        return true;
      },
      (erro: unknown) => {
        setGravados(lista => lista.filter(i => i.item !== texto));
        avisar(erro);
        return false;
      },
    );
  };

  const adicionar = () => {
    const texto = novo.trim();
    if (texto === '') return;
    if (texto.length > MAX_ITEM) {
      setRecusa(`O item pode ter até ${MAX_ITEM} caracteres (este tem ${texto.length}).`);
      return;
    }
    if (itens.some(i => i.item === texto)) {
      setRecusa('Esse item já está no checklist.');
      return;
    }
    setNovo('');
    void acrescentar(texto);
  };

  // A sugestão sai na hora; se a gravação falhar, volta para o lugar dela.
  const aceitar = (sugestao: SugestaoChecklist) => {
    const lugar = sugestoes.indexOf(sugestao);
    setSugestoes(lista => lista.filter(s => s.texto !== sugestao.texto));
    void acrescentar(sugestao.texto).then(
      gravou =>
        gravou || setSugestoes(lista => repor(lista, lugar, sugestao, textoDaSugestao)),
    );
  };

  // Quem sai da lista pode ter vindo de uma sugestão: a lista nova de sugestões vem da API. Se
  // a remoção falhar, o item volta para o lugar em que estava.
  const remover = (item: ItemChecklist) => {
    const lugar = gravados.findIndex(i => i.item === item.item);
    const removido = gravados[lugar] ?? item;
    setGravados(lista => lista.filter(i => i.item !== item.item));
    fonte.tirarItem(id, item.item).then(
      () =>
        // Se esta leitura falhar, as sugestões ficam como estavam até a aba abrir de novo.
        fonte.checklist(id).then(
          atual => atual !== null && setSugestoes(atual.sugestoes),
          () => undefined,
        ),
      (erro: unknown) => {
        setGravados(lista => repor(lista, lugar, removido, textoDoItem));
        avisar(erro);
      },
    );
  };

  const prontos = itens.filter(i => i.feito).length;
  return (
    <VStack gap={6}>
      <VStack gap={3}>
        <Heading level={2}>Checklist</Heading>
        {itens.length === 0 ? (
          <Text type="body" color="secondary">
            Nenhum item ainda. Liste o que precisa ficar pronto para a proposta.
          </Text>
        ) : (
          <>
            <VStack gap={1}>
              <Text type="body" weight="semibold">
                {`${prontos} de ${itens.length} ${itens.length === 1 ? 'pronto' : 'prontos'}`}
              </Text>
              <ProgressBar
                label="Itens prontos"
                isLabelHidden
                value={prontos}
                max={itens.length}
                variant={prontos === itens.length ? 'success' : 'accent'}
              />
            </VStack>
            <List hasDividers density="compact" aria-label="Itens do checklist">
              {itens.map(item => (
                <ListItem
                  key={item.item}
                  itemKey={item.item}
                  label={
                    <CheckboxInput
                      label={item.item}
                      description={quemFez(item)}
                      value={item.feito}
                      onChange={feito => marcar(item, feito)}
                    />
                  }
                  endContent={
                    <IconButton
                      label={`Remover: ${item.item}`}
                      icon={<Icon icon={X} size="sm" />}
                      variant="ghost"
                      onClick={() => remover(item)}
                    />
                  }
                />
              ))}
            </List>
          </>
        )}
        <HStack gap={2} vAlign="start">
          <TextInput
            label="Novo item"
            isLabelHidden
            placeholder="Novo item (ex.: certidão negativa de débitos)"
            value={novo}
            onChange={texto => {
              setNovo(texto);
              setRecusa(null);
            }}
            onEnter={adicionar}
            size="lg"
            containerXstyle={estilos.campo}
            status={recusa === null ? undefined : {type: 'error', message: recusa}}
          />
          <Button label="Adicionar item" variant="secondary" size="lg" onClick={adicionar} />
        </HStack>
      </VStack>
      {sugestoes.length > 0 && (
        <VStack gap={2}>
          <Heading level={3}>Sugestões da análise</Heading>
          <Text type="supporting" color="secondary">
            Exigências que a análise leu no edital e que ainda não estão no checklist.
          </Text>
          <List hasDividers density="compact" aria-label="Sugestões da análise">
            {sugestoes.map(sugestao => (
              <ListItem
                key={sugestao.texto}
                itemKey={sugestao.texto}
                label={sugestao.texto}
                endContent={
                  <Button
                    label="Adicionar"
                    variant="secondary"
                    size="sm"
                    onClick={() => aceitar(sugestao)}
                  />
                }
              />
            ))}
          </List>
        </VStack>
      )}
    </VStack>
  );
}

/**
 * Checklist do edital: itens livres com marca de pronto, campo para acrescentar e as sugestões
 * tiradas das exigências da análise. Carrega sozinho (só quando a aba que o mostra abre).
 */
export function ChecklistEdital({id}: {id: string}) {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(() => fonte.checklist(id), id);
  if (carga.estado === 'carregando') {
    return <Carregando rotulo="Carregando o checklist" alturas={[32, 160]} />;
  }
  if (carga.estado === 'erro' || carga.dados === null) {
    return (
      <ErroAoCarregar titulo="Não foi possível carregar o checklist" onTentarDeNovo={tentarDeNovo} />
    );
  }
  return <Lista id={id} inicial={carga.dados} />;
}
