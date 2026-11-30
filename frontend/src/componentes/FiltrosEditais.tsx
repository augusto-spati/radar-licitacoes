import {MultiSelector} from '@astryxdesign/core/MultiSelector';
import {HStack, VStack} from '@astryxdesign/core/Stack';
import {ToggleButton, ToggleButtonGroup} from '@astryxdesign/core/ToggleButton';
import {LINHAS, UFS, ehLinha, ehUF} from '../dados/formatos';
import type {Linha, UF} from '../dados/tipos';

const TODAS = 'todas';

type Props = {
  ufs: UF[];
  onUfs: (ufs: UF[]) => void;
  /** Sem `onLinha`, só o seletor de UF (a página de contratos não filtra por linha). */
  linha?: Linha | null;
  onLinha?: (linha: Linha | null) => void;
};

// Abas de filtro do template `library`: os botões quebram linha no celular
// (HStack com wrap no lugar do OverflowList) e a UF vem num multisseletor.
export function FiltrosEditais({linha = null, ufs, onLinha, onUfs}: Props) {
  return (
    <VStack gap={3}>
      {onLinha !== undefined && (
        <ToggleButtonGroup
          label="Linha de serviço"
          value={linha ?? TODAS}
          onChange={v => onLinha(typeof v === 'string' && ehLinha(v) ? v : null)}>
          <HStack gap={1} wrap="wrap">
            <ToggleButton label="Todas" value={TODAS} size="lg" />
            {Object.entries(LINHAS).map(([valor, nome]) => (
              <ToggleButton key={valor} label={nome} value={valor} size="lg" />
            ))}
          </HStack>
        </ToggleButtonGroup>
      )}
      <MultiSelector
        label="UF"
        isLabelHidden
        placeholder="Todas as UFs"
        options={UFS}
        value={ufs}
        onChange={u => onUfs(u.filter(ehUF))}
        triggerDisplay="labels"
        hasClear
        size="lg"
        width="100%"
      />
    </VStack>
  );
}
