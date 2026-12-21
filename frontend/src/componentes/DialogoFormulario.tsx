import type {ReactNode} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Layout, LayoutContent, LayoutFooter} from '@astryxdesign/core/Layout';
import {HStack} from '@astryxdesign/core/Stack';

type Props = {
  titulo: string;
  subtitulo?: string;
  /** O rótulo do botão que conclui ("Registrar resultado", "Salvar visão"). */
  rotuloConfirmar: string;
  aoConfirmar: () => void;
  aoFechar: () => void;
  /** Gravando: o botão de concluir mostra a espera e não aceita outro toque. */
  ocupado?: boolean;
  /** Os campos. */
  children: ReactNode;
};

/**
 * A moldura do diálogo de formulário do Astryx (`DialogFormDialog`): título, campos e rodapé com
 * "Cancelar" e o botão que conclui. Só existe enquanto aberto: quem usa monta e desmonta.
 */
export function DialogoFormulario(props: Props) {
  const {titulo, subtitulo, rotuloConfirmar, aoConfirmar, aoFechar, ocupado = false, children} = props;
  return (
    <Dialog isOpen onOpenChange={aberto => !aberto && aoFechar()} purpose="form">
      <Layout
        header={<DialogHeader title={titulo} subtitle={subtitulo} />}
        content={<LayoutContent>{children}</LayoutContent>}
        footer={
          <LayoutFooter>
            <HStack gap={2} hAlign="end">
              <Button label="Cancelar" variant="secondary" onClick={aoFechar} />
              <Button
                label={rotuloConfirmar}
                variant="primary"
                isLoading={ocupado}
                onClick={aoConfirmar}
              />
            </HStack>
          </LayoutFooter>
        }
      />
    </Dialog>
  );
}
