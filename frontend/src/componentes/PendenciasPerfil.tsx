import {Button} from '@astryxdesign/core/Button';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {useFonte} from '../dados/FonteContext';
import {type SecaoPerfil, secaoDaPendencia, secaoPorId} from '../dados/perfil';
import type {PendenciaPerfil} from '../dados/tipos';
import {useCarga} from '../dados/useCarga';
import {Carregando} from './EstadoCarga';

const TITULO = 'O que os editais abertos pedem e a FR ainda não informou';

type Props = {
  /** Leva a tela à seção do formulário onde o dado é preenchido. */
  aoIrPara: (secao: SecaoPerfil) => void;
  /** Quantos dos dados que a comparação usa já estão no formulário. */
  preenchimento: {feitos: number; total: number};
};

function Pendencia({pendencia, aoIrPara}: {pendencia: PendenciaPerfil} & Pick<Props, 'aoIrPara'>) {
  const secao = secaoDaPendencia(pendencia.campo);
  const {editais} = pendencia;
  return (
    // Linha solta (e não `ListItem`, que recua o texto 8 px): alinha com o título e com os campos.
    <HStack gap={3} hAlign="between" vAlign="center" wrap="wrap" role="listitem">
      <VStack gap={1}>
        <Text type="body" weight="semibold">
          {pendencia.rotulo}
        </Text>
        <Text type="supporting" color="secondary">
          {`${editais} ${editais === 1 ? 'edital' : 'editais'}`}
        </Text>
      </VStack>
      {/* Campo que o perfil não tem onde informar fica sem atalho. */}
      {secao !== null && (
        <Button
          label={`Preencher em ${secaoPorId(secao).curto}`}
          variant="secondary"
          size="sm"
          onClick={() => aoIrPara(secao)}
        />
      )}
    </HStack>
  );
}

/**
 * O topo da tela do perfil: os campos que os editais abertos pedem e o perfil não informa (do
 * mais pedido para o menos, cada um com o atalho para a seção do formulário) e quanto do perfil
 * já está preenchido. Carrega sozinho; se a leitura falhar, só este bloco avisa.
 */
export function PendenciasPerfil({aoIrPara, preenchimento}: Props) {
  const fonte = useFonte();
  const {carga, tentarDeNovo} = useCarga(() => fonte.pendenciasDoPerfil(), 'pendencias-do-perfil');
  const {feitos, total} = preenchimento;
  return (
    <VStack gap={4} role="region" aria-label={TITULO}>
      <Heading level={2}>{TITULO}</Heading>
      {carga.estado === 'carregando' && (
        <Carregando rotulo="Carregando as pendências do perfil" alturas={[72]} />
      )}
      {carga.estado === 'erro' && (
        <HStack gap={3} vAlign="center" wrap="wrap">
          <Text type="body" color="secondary">
            Não foi possível carregar as pendências. O formulário abaixo funciona normalmente.
          </Text>
          <Button label="Tentar de novo" variant="secondary" size="sm" onClick={tentarDeNovo} />
        </HStack>
      )}
      {carga.estado === 'pronto' &&
        (carga.dados.length === 0 ? (
          <Text type="body" color="secondary">
            Não falta nada: nenhum edital aberto pede um dado que o perfil não informe.
          </Text>
        ) : (
          <VStack gap={3} role="list" aria-label="Pendências do perfil">
            {carga.dados.map(pendencia => (
              <Pendencia key={pendencia.campo} pendencia={pendencia} aoIrPara={aoIrPara} />
            ))}
          </VStack>
        ))}
      <VStack gap={1}>
        <Text type="supporting" color="secondary">
          {`${feitos} de ${total} dados informados`}
        </Text>
        <ProgressBar
          label="Dados do perfil informados"
          isLabelHidden
          value={feitos}
          max={total}
          variant={feitos === total ? 'success' : 'accent'}
        />
      </VStack>
    </VStack>
  );
}
