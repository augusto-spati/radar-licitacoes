import {useState} from 'react';
import * as stylex from '@stylexjs/stylex';
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Button} from '@astryxdesign/core/Button';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextArea} from '@astryxdesign/core/TextArea';
import {useToast} from '@astryxdesign/core/Toast';
import {mensagemDoErro} from '../dados/fonteApi';
import {useFonte} from '../dados/FonteContext';
import {formatarDataHora} from '../dados/formatos';
import type {Anotacao} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';
import {Carregando, ErroAoCarregar} from './EstadoCarga';

// Os mesmos limites do back (radar.editais.modelos e radar.editais.acoes).
const MAX_ANOTACAO = 1000;
const FALHA_AO_ANOTAR = 'Não foi possível salvar a anotação. Tente de novo.';
const FALHA_AO_APAGAR = 'Não foi possível apagar a anotação. Ela voltou para a lista.';

const estilos = stylex.create({
  // A anotação aparece como foi escrita, com as quebras de linha.
  texto: {whiteSpace: 'pre-wrap', overflowWrap: 'anywhere'},
});

type PropsLista = {id: string; iniciais: Anotacao[]};

function Lista({id, iniciais}: PropsLista) {
  const fonte = useFonte();
  const mostrar = useToast();
  const [anotacoes, setAnotacoes] = useState(iniciais);
  const [texto, setTexto] = useState('');
  const [recusa, setRecusa] = useState<string | null>(null);
  const [gravando, setGravando] = useState(false);
  const [apagando, setApagando] = useState<Anotacao | null>(null);

  const anotar = async () => {
    const limpo = texto.trim();
    if (limpo === '' || gravando) return;
    if (limpo.length > MAX_ANOTACAO) {
      setRecusa(`A anotação pode ter até ${MAX_ANOTACAO} caracteres (esta tem ${limpo.length}).`);
      return;
    }
    setGravando(true);
    try {
      const nova = await fonte.anotar(id, limpo);
      setAnotacoes(lista => [...lista, nova]);
      setTexto('');
    } catch (erro) {
      // O teto de 50 anotações (409) chega com a frase da API; o resto, com a genérica.
      setRecusa(mensagemDoErro(erro, FALHA_AO_ANOTAR));
    } finally {
      setGravando(false);
    }
  };

  const apagar = (anotacao: Anotacao) => {
    setApagando(null);
    setAnotacoes(lista => lista.filter(a => a.id !== anotacao.id));
    fonte.apagarAnotacao(id, anotacao.id).catch((erro: unknown) => {
      // Volta para o lugar dela (a lista vai da mais antiga para a mais nova, por id).
      setAnotacoes(lista => [...lista, anotacao].sort((a, b) => a.id - b.id));
      mostrar({
        type: 'error',
        body: mensagemDoErro(erro, FALHA_AO_APAGAR),
        uniqueID: `anotacao-${id}`,
      });
    });
  };

  return (
    <VStack gap={3}>
      <Heading level={2}>Anotações</Heading>
      {anotacoes.length === 0 ? (
        <Text type="body" color="secondary">
          Nenhuma anotação ainda. O que for escrito aqui fica visível para toda a empresa.
        </Text>
      ) : (
        <VStack gap={3} role="list" aria-label="Anotações do edital">
          {anotacoes.map(a => (
            <VStack key={a.id} gap={1} role="listitem">
              <Text type="body" xstyle={estilos.texto}>
                {a.texto}
              </Text>
              <HStack gap={2} vAlign="center" wrap="wrap">
                <Text type="supporting" color="secondary">
                  {`${a.por} · ${formatarDataHora(a.em)}`}
                </Text>
                {a.minha && (
                  <Button label="Apagar" variant="ghost" size="sm" onClick={() => setApagando(a)} />
                )}
              </HStack>
            </VStack>
          ))}
        </VStack>
      )}
      <TextArea
        label="Nova anotação"
        isLabelHidden
        placeholder="Escreva uma anotação sobre este edital"
        value={texto}
        onChange={novo => {
          setTexto(novo);
          setRecusa(null);
        }}
        maxLength={MAX_ANOTACAO}
        htmlMaxLength={MAX_ANOTACAO}
        rows={3}
        width="100%"
        status={recusa === null ? undefined : {type: 'error', message: recusa}}
      />
      <HStack gap={2}>
        <Button
          label="Anotar"
          variant="secondary"
          size="lg"
          isLoading={gravando}
          onClick={() => void anotar()}
        />
      </HStack>
      {apagando !== null && (
        <AlertDialog
          isOpen
          onOpenChange={aberto => !aberto && setApagando(null)}
          title="Apagar a anotação?"
          description="Ela sai do edital para toda a empresa e não dá para trazer de volta."
          actionLabel="Apagar"
          cancelLabel="Cancelar"
          onAction={() => apagar(apagando)}
        />
      )}
    </VStack>
  );
}

/**
 * Anotações da empresa no edital: quem escreveu e quando, da mais antiga para a mais nova, o
 * campo para escrever outra (até 1000 caracteres) e "Apagar" só nas de quem está usando.
 */
export function AnotacoesEdital({id}: {id: string}) {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(() => fonte.anotacoes(id), id);
  if (carga.estado === 'carregando') {
    return <Carregando rotulo="Carregando as anotações" alturas={[96]} />;
  }
  if (carga.estado === 'erro' || carga.dados === null) {
    return (
      <ErroAoCarregar
        titulo="Não foi possível carregar as anotações"
        onTentarDeNovo={tentarDeNovo}
      />
    );
  }
  return <Lista id={id} iniciais={carga.dados} />;
}
