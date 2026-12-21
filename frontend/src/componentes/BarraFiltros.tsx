import type {ReactNode} from 'react';
import * as stylex from '@stylexjs/stylex';
import {Download} from 'lucide-react';
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {HStack} from '@astryxdesign/core/Stack';
import {ToggleButton, ToggleButtonGroup} from '@astryxdesign/core/ToggleButton';

// As ações ficam à direita da linha em que caírem, também quando descem para a de baixo.
const estilos = stylex.create({acoes: {marginInlineStart: 'auto'}});

type Props = {
  /** Os filtros, à esquerda, na ordem: período, linha de serviço, UF e os de ligar e desligar. */
  children: ReactNode;
  /** As ações sobre o que está filtrado, à direita: salvar visão, exportar. */
  acoes?: ReactNode;
};

/**
 * Barra de filtros acima de uma tabela: uma linha só, que quebra quando falta largura, com o
 * mesmo vão em todas as telas. Todo controle dela usa o tamanho `lg`.
 */
export function BarraFiltros({children, acoes}: Props) {
  return (
    <HStack gap={3} vAlign="center" wrap="wrap">
      {children}
      {acoes !== undefined && (
        <HStack gap={2} vAlign="center" wrap="wrap" xstyle={estilos.acoes}>
          {acoes}
        </HStack>
      )}
    </HStack>
  );
}

type PropsMeses = {
  /** Nome do grupo para o leitor de tela ("Período", "Vencem em até"). */
  rotulo: string;
  opcoes: readonly number[];
  valor: number;
  aoMudar: (meses: string[]) => void;
};

/** O filtro de período em meses, o primeiro da barra: um botão por opção, um só marcado. */
export function FiltroMeses({rotulo, opcoes, valor, aoMudar}: PropsMeses) {
  return (
    <ToggleButtonGroup
      label={rotulo}
      value={String(valor)}
      onChange={v => aoMudar(typeof v === 'string' ? [v] : [])}>
      <HStack gap={1} wrap="wrap">
        {opcoes.map(meses => (
          <ToggleButton key={meses} label={`${meses} meses`} value={String(meses)} size="lg" />
        ))}
      </HStack>
    </ToggleButtonGroup>
  );
}

type PropsCsv = {aoExportar: () => void; isDisabled?: boolean};

/** O botão de CSV das tabelas, com o mesmo rótulo em todas: o arquivo sai como está na tela. */
export function BotaoCsv({aoExportar, isDisabled = false}: PropsCsv) {
  return (
    <Button
      label="Exportar CSV"
      variant="secondary"
      size="lg"
      isDisabled={isDisabled}
      onClick={aoExportar}
      icon={<Icon icon={Download} />}
    />
  );
}
