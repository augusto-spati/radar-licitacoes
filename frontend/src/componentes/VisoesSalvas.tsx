import {useRef, useState} from 'react';
import {Bookmark, Trash2} from 'lucide-react';
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useToast} from '@astryxdesign/core/Toast';
import {mensagemDoErro, statusDoErro} from '../dados/fonteApi';
import {useFonte} from '../dados/FonteContext';
import type {Visao} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';
import {DialogoFormulario} from './DialogoFormulario';

/**
 * O que uma visão guarda: só os filtros da lista, nesta ordem (a de radar.api.modelos_visoes).
 * Ordenação, página e o resto da URL são apresentação e ficam de fora (a API daria 422).
 */
export const CHAVES_DE_FILTRO = [
  'linha',
  'uf',
  'encerra_em_dias',
  'novos',
  'veredito',
  'triagem',
  'nao_vamos',
  'adiados',
] as const;

/** A consulta só com os filtros, na ordem fixa. */
export function consultaDosFiltros(consulta: URLSearchParams): string {
  const filtros = new URLSearchParams();
  for (const chave of CHAVES_DE_FILTRO)
    for (const valor of consulta.getAll(chave)) filtros.append(chave, valor);
  return filtros.toString();
}

const assinatura = (consulta: string): string => {
  const lida = new URLSearchParams(consulta);
  return CHAVES_DE_FILTRO.map(chave => `${chave}=${lida.getAll(chave).sort().join(',')}`).join('&');
};

/** As duas consultas pedem os mesmos filtros (a ordem dos valores repetidos não importa). */
export const mesmosFiltros = (a: string, b: string): boolean => assinatura(a) === assinatura(b);

// O mesmo limite do back (radar.editais.modelos); maiúsculas não distinguem nomes.
const MAX_NOME = 40;
export const mesmoNome = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();
// A mesma frase da API (radar.editais.visoes): o navegador resolve `.` e `..` no caminho da
// URL antes de pedir, e a visão com esse nome não abriria nem seria apagada.
const NOME_SO_PONTO = 'O nome da visão não pode ser só ponto (“.” ou “..”).';
const FALHA_AO_SALVAR = 'Não foi possível salvar a visão. Tente de novo.';
const RECUSADA = 'A API não aceitou este nome ou estes filtros. Confira o nome e tente de novo.';
const FALHA_AO_EXCLUIR = 'Não foi possível excluir a visão. Ela voltou para as abas.';

export type UsoVisoes = {
  /** As visões de quem usa, na ordem em que foram criadas (a ordem das abas). */
  visoes: Visao[];
  /** Grava; devolve a frase da falha, ou null quando deu certo. */
  salvar(nome: string, consulta: string): Promise<string | null>;
  /** Tira a aba na hora e apaga; se falhar, a aba volta e um aviso diz. */
  excluir(visao: Visao): void;
};

/** As visões salvas da lista: carrega uma vez e acompanha o que for salvo ou excluído aqui. */
export function useVisoesSalvas(): UsoVisoes {
  const fonte = useFonte();
  const mostrar = useToast();
  // Se a leitura falhar, a lista segue sem as abas salvas: não é motivo para derrubar a tela.
  const {carga} = useCarga(() => fonte.visoes(), 'visoes');
  const [locais, setLocais] = useState<Visao[] | null>(null);
  const carregadas = carga.estado === 'pronto' ? carga.dados : [];
  const visoes = locais ?? carregadas;
  // Sempre sobre o estado de agora: uma resposta que chega tarde (a falha de uma exclusão, por
  // exemplo) não repõe um retrato antigo por cima do que mudou no meio.
  const mudar = (como: (atuais: Visao[]) => Visao[]) =>
    setLocais(atuais => como(atuais ?? carregadas));

  const salvar = (nome: string, consulta: string) =>
    fonte.salvarVisao(nome, consulta).then(
      gravada => {
        // Nome que já existe troca a consulta e fica no lugar; nome novo vai para o fim.
        mudar(atuais =>
          atuais.some(v => mesmoNome(v.nome, gravada.nome))
            ? atuais.map(v => (mesmoNome(v.nome, gravada.nome) ? gravada : v))
            : [...atuais, gravada],
        );
        return null;
      },
      // O teto de 10 visões (409) chega com a frase da API.
      (erro: unknown) =>
        statusDoErro(erro) === 422 ? RECUSADA : mensagemDoErro(erro, FALHA_AO_SALVAR),
    );

  const excluir = (visao: Visao) => {
    const lugar = visoes.findIndex(v => v.nome === visao.nome);
    mudar(atuais => atuais.filter(v => v.nome !== visao.nome));
    fonte.apagarVisao(visao.nome).catch(() => {
      // Volta só ela, para o lugar em que estava (a menos que já tenha sido salva de novo).
      mudar(atuais =>
        atuais.some(v => mesmoNome(v.nome, visao.nome))
          ? atuais
          : [...atuais.slice(0, lugar), visao, ...atuais.slice(lugar)],
      );
      mostrar({type: 'error', body: FALHA_AO_EXCLUIR, uniqueID: 'visao'});
    });
  };

  return {visoes, salvar, excluir};
}

type PropsSalvar = {
  salvar: UsoVisoes['salvar'];
  /** Os filtros em vigor, como a visão vai guardá-los. */
  consulta: string;
  aoFechar: () => void;
};

function DialogoSalvarVisao({salvar, consulta, aoFechar}: PropsSalvar) {
  const [nome, setNome] = useState('');
  const [recusa, setRecusa] = useState<string | null>(null);
  const [gravando, setGravando] = useState(false);
  // Enter duas vezes (ou Enter e o botão): o segundo não grava de novo enquanto o primeiro está
  // no ar. Em ref, porque os dois toques podem vir antes de o estado redesenhar.
  const noAr = useRef(false);
  const confirmar = async () => {
    if (noAr.current) return;
    const limpo = nome.trim().split(/\s+/).join(' ');
    if (limpo === '') {
      setRecusa('Dê um nome à visão.');
      return;
    }
    if (limpo === '.' || limpo === '..') {
      setRecusa(NOME_SO_PONTO);
      return;
    }
    if ([...limpo].length > MAX_NOME) {
      setRecusa(`O nome pode ter até ${MAX_NOME} caracteres (este tem ${[...limpo].length}).`);
      return;
    }
    noAr.current = true;
    setGravando(true);
    const falha = await salvar(limpo, consulta);
    noAr.current = false;
    setGravando(false);
    if (falha === null) aoFechar();
    else setRecusa(falha);
  };
  return (
    <DialogoFormulario
      titulo="Salvar visão"
      subtitulo="Guarda os filtros de agora (linha, UF e recorte) numa aba sua. A ordenação não entra."
      rotuloConfirmar="Salvar"
      aoConfirmar={() => void confirmar()}
      aoFechar={aoFechar}
      ocupado={gravando}>
      <TextInput
        label="Nome da visão"
        description={`Até ${MAX_NOME} caracteres. Um nome que já existe é substituído.`}
        placeholder="Ex.: Redes em SP"
        value={nome}
        onChange={novo => {
          setNome(novo);
          setRecusa(null);
        }}
        onEnter={() => void confirmar()}
        hasAutoFocus
        width="100%"
        status={recusa === null ? undefined : {type: 'error', message: recusa}}
      />
    </DialogoFormulario>
  );
}

type Props = {
  uso: UsoVisoes;
  /** Os filtros em vigor (só eles), para salvar. */
  consulta: string;
  /** A visão salva cuja aba está marcada; `null` numa aba fixa ou em outro recorte. */
  ativa: Visao | null;
};

/**
 * As ações das visões salvas, ao lado dos filtros: "Salvar visão" (pede o nome) e, com a aba de
 * uma visão salva marcada, "Excluir visão" (com confirmação).
 */
export function AcoesDeVisao({uso, consulta, ativa}: Props) {
  const [salvando, setSalvando] = useState(false);
  const [excluindo, setExcluindo] = useState(false);
  return (
    <>
      <Button
        label="Salvar visão"
        variant="ghost"
        size="lg"
        icon={<Icon icon={Bookmark} />}
        onClick={() => setSalvando(true)}
      />
      {ativa !== null && (
        <Button
          label="Excluir visão"
          variant="ghost"
          size="lg"
          icon={<Icon icon={Trash2} />}
          onClick={() => setExcluindo(true)}
        />
      )}
      {salvando && (
        <DialogoSalvarVisao
          salvar={uso.salvar}
          consulta={consulta}
          aoFechar={() => setSalvando(false)}
        />
      )}
      {excluindo && ativa !== null && (
        <AlertDialog
          isOpen
          onOpenChange={aberto => !aberto && setExcluindo(false)}
          title={`Excluir a visão “${ativa.nome}”?`}
          description="A aba some das suas visões. Os editais e os filtros continuam como estão."
          actionLabel="Excluir"
          cancelLabel="Cancelar"
          onAction={() => {
            setExcluindo(false);
            uso.excluir(ativa);
          }}
        />
      )}
    </>
  );
}

type PropsAviso = {
  /** A recusa é de uma visão salva (a aba marcada), e não de um endereço qualquer. */
  daVisao: boolean;
  aoMostrarTodos: () => void;
};

const MOTIVO = 'Uma linha de serviço ou UF pode ter saído da configuração.';

/** O aviso de uma visão salva (ou de um endereço) com filtro que não vale mais. */
export function AvisoFiltroRecusado({daVisao, aoMostrarTodos}: PropsAviso) {
  return (
    <Banner
      status="warning"
      title={
        daVisao
          ? 'Esta visão usa um filtro que não existe mais'
          : 'Este endereço usa um filtro que não existe mais'
      }
      description={
        daVisao
          ? `${MOTIVO} Exclua a visão e salve outra com os filtros de agora.`
          : `${MOTIVO} Mostre todos e filtre de novo.`
      }
      endContent={<Button label="Mostrar todos" variant="secondary" onClick={aoMostrarTodos} />}
      collapsible={false}
    />
  );
}
