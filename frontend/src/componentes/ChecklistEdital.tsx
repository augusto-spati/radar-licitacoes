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
import {useFonte} from '../dados/FonteContext';
import {formatarDataHora} from '../dados/formatos';
import type {Checklist, ItemChecklist, SugestaoChecklist} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';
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

function Lista({id, inicial}: PropsLista) {
  const fonte = useFonte();
  const mostrar = useToast();
  const [itens, setItens] = useState(inicial.itens);
  const [sugestoes, setSugestoes] = useState(inicial.sugestoes);
  const [novo, setNovo] = useState('');
  const [recusa, setRecusa] = useState<string | null>(null);

  const falhou = (voltar: () => void) => {
    voltar();
    mostrar({type: 'error', body: FALHA, uniqueID: `checklist-${id}`});
  };
  const trocar = (gravado: ItemChecklist) =>
    setItens(lista => lista.map(i => (i.item === gravado.item ? gravado : i)));

  const marcar = (item: ItemChecklist, feito: boolean) => {
    trocar({...item, feito, por: ''});
    fonte.marcarItem(id, item.item, feito).then(trocar, () => falhou(() => trocar(item)));
  };

  const acrescentar = (texto: string) => {
    setItens(lista => [...lista, {item: texto, feito: false, por: '', em: new Date().toISOString()}]);
    return fonte
      .marcarItem(id, texto, false)
      .then(trocar, () => falhou(() => setItens(lista => lista.filter(i => i.item !== texto))));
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

  const aceitar = (sugestao: SugestaoChecklist) => {
    setSugestoes(lista => lista.filter(s => s.texto !== sugestao.texto));
    void acrescentar(sugestao.texto);
  };

  // Quem sai da lista pode ter vindo de uma sugestão: a lista nova de sugestões vem da API.
  const remover = (item: ItemChecklist) => {
    setItens(lista => lista.filter(i => i.item !== item.item));
    fonte.tirarItem(id, item.item).then(
      () =>
        // Se esta leitura falhar, as sugestões ficam como estavam até a aba abrir de novo.
        fonte.checklist(id).then(
          atual => atual !== null && setSugestoes(atual.sugestoes),
          () => undefined,
        ),
      () => falhou(() => setItens(lista => [...lista, item])),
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
