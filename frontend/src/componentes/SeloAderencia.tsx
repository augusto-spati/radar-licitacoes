import {Token} from '@astryxdesign/core/Token';
import {rotuloAderencia} from '../dados/formatos';
import type {AderenciaEmpresa, EditalResumo} from '../dados/tipos';

/** Selo de aderência do resumo: veredito da análise ou, sem ela, "conferir edital". */
type PropsAderencia = {veredito: EditalResumo['veredito']; motivo: string | null};

const CORES_ADERENCIA = {apto: 'green', inapto: 'red', verificar: 'yellow'} as const;

export function SeloAderencia({veredito, motivo}: PropsAderencia) {
  const cor = veredito === null ? 'gray' : CORES_ADERENCIA[veredito];
  return <Token label={rotuloAderencia(veredito, motivo)} size="sm" color={cor} />;
}

/** Valor ou município que a IA leu no edital (a fonte não publica), sem acerto medido. */
export function SeloAConferir({dado}: {dado: 'valor' | 'local'}) {
  return <Token label={`${dado} a conferir`} size="sm" color="gray" />;
}

/** Nota de encaixe com a empresa (0-100); vermelha e "fora" com porta que impede entrar. */
export function SeloEncaixe({encaixe}: {encaixe: AderenciaEmpresa}) {
  const fora = encaixe.portas.some(porta => porta.fora);
  const rotulo = `encaixe ${encaixe.pontos}${fora ? ' · fora' : ''}`;
  return <Token label={rotulo} size="sm" color={fora ? 'red' : 'blue'} />;
}
