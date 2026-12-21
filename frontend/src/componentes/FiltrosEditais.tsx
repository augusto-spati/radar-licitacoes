import {MultiSelector} from '@astryxdesign/core/MultiSelector';
import {Selector} from '@astryxdesign/core/Selector';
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

// A linha de serviço num seletor e a UF num multisseletor: caixas, e não botões, para não
// parecerem uma segunda fileira de abas debaixo das abas da página. Entram soltos na
// `BarraFiltros`, que é quem os põe em linha e quebra quando falta largura.
export function FiltrosEditais({linha = null, ufs, onLinha, onUfs}: Props) {
  return (
    <>
      {onLinha !== undefined && (
        <Selector
          label="Linha de serviço"
          isLabelHidden
          options={[
            {value: TODAS, label: 'Todas as linhas'},
            ...Object.entries(LINHAS).map(([value, label]) => ({value, label})),
          ]}
          value={linha ?? TODAS}
          onChange={v => onLinha(v !== null && ehLinha(v) ? v : null)}
          size="lg"
        />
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
      />
    </>
  );
}
