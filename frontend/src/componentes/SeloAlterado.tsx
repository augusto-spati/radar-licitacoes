import {Token} from '@astryxdesign/core/Token';
import {instante} from '../dados/formatos';

// Janela do selo: a mudança (prazo, situação, valor, documento novo) dos últimos 7 dias.
export const DIAS_ALTERADO = 7;
const JANELA_MS = DIAS_ALTERADO * 24 * 60 * 60 * 1000;

/** A última mudança percebida (`mudou_em` da API) caiu nos últimos `DIAS_ALTERADO` dias? */
export const ehAlterado = (mudouEm: string | null | undefined, agora: Date): boolean =>
  mudouEm !== null && mudouEm !== undefined && agora.getTime() - instante(mudouEm) <= JANELA_MS;

type Props = {mudouEm: string | null | undefined; agora: Date};

/** Selo "alterado" do cartão (e de qualquer visão da lista): nada fora da janela. */
export function SeloAlterado({mudouEm, agora}: Props) {
  if (!ehAlterado(mudouEm, agora)) return null;
  return <Token label="alterado" size="sm" color="orange" />;
}
