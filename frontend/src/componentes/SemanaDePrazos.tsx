import * as stylex from '@stylexjs/stylex';
import {Card} from '@astryxdesign/core/Card';
import {Grid} from '@astryxdesign/core/Grid';
import {Link} from '@astryxdesign/core/Link';
import {VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {borderVars, colorVars} from '@astryxdesign/core/theme/tokens.stylex';
import {formatarDia, hojeEmBrasilia, somarDias} from '../dados/formatos';
import type {PrazoDaSemana} from '../dados/tipos';

type Props = {
  prazos: PrazoDaSemana[];
  agora: Date;
  /** Tela estreita: só os dias com prazo, um embaixo do outro. */
  estreita: boolean;
};

const DIAS = 7;
const DIAS_DA_SEMANA = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'];
// Nomes curtos: a célula do dia é estreita e a hora vai na mesma linha.
const TIPOS: Record<PrazoDaSemana['tipo'], string> = {
  encerramento: 'Propostas',
  sessao: 'Sessão',
  visita_tecnica: 'Visita',
  impugnacao: 'Impugnação',
  esclarecimento: 'Dúvidas',
};

const estilos = stylex.create({
  // Hoje leva o contorno na cor de destaque. A largura e o traço vão juntos: o cartão apagado
  // (dia sem prazo) não tem borda, e só a cor não desenhava nada.
  hoje: {
    borderWidth: borderVars['--border-width'],
    borderStyle: 'solid',
    borderColor: colorVars['--color-accent'],
  },
});

const diaMes = (dia: string): string => formatarDia(dia).slice(0, 5);
const nomeDoDia = (dia: string, hoje: string): string =>
  dia === hoje
    ? `Hoje · ${diaMes(dia)}`
    : `${DIAS_DA_SEMANA[new Date(`${dia}T00:00:00Z`).getUTCDay()]} · ${diaMes(dia)}`;

// `quando` é data e hora de Brasília sem fuso ("2026-11-27T08:00:00") ou, com `dia_inteiro`, só
// a data; `ate` fecha um período, que aparece em todos os dias dele.
const caiNoDia = (p: PrazoDaSemana, dia: string): boolean =>
  p.quando.slice(0, 10) <= dia && dia <= (p.ate ?? p.quando).slice(0, 10);

function horaDoPrazo(p: PrazoDaSemana): string {
  if (p.ate !== null) return `até ${diaMes(p.ate.slice(0, 10))}`;
  return p.dia_inteiro ? 'dia todo' : p.quando.slice(11, 16);
}

function Prazo({prazo}: {prazo: PrazoDaSemana}) {
  return (
    <VStack gap={0}>
      <Text type="supporting" weight="semibold">
        {`${horaDoPrazo(prazo)} · ${TIPOS[prazo.tipo]}${prazo.a_conferir ? ' (a conferir)' : ''}`}
      </Text>
      <Link
        href={`/edital/${encodeURIComponent(prazo.id_publico)}`}
        type="supporting"
        maxLines={2}
        tooltip={prazo.orgao_nome}>
        {prazo.objeto}
      </Link>
    </VStack>
  );
}

/**
 * Faixa "Próximos 7 dias" do Acompanhamento: uma célula por dia a partir de hoje (Brasília), com
 * a hora e o nome de cada prazo; o dia com prazo fica em destaque.
 */
export function SemanaDePrazos({prazos, agora, estreita}: Props) {
  const hoje = hojeEmBrasilia(agora);
  const dias = Array.from({length: DIAS}, (_, i) => somarDias(hoje, i)).map(dia => ({
    dia,
    doDia: prazos.filter(p => caiNoDia(p, dia)),
  }));
  const visiveis = estreita ? dias.filter(d => d.doDia.length > 0) : dias;
  return (
    <VStack gap={2} role="region" aria-label="Próximos 7 dias">
      <Heading level={2}>Próximos 7 dias</Heading>
      {visiveis.length === 0 ? (
        <Text type="body" color="secondary">
          Nenhum prazo nos próximos 7 dias.
        </Text>
      ) : (
        <Grid columns={estreita ? 1 : DIAS} gap={2} role="list">
          {visiveis.map(({dia, doDia}) => (
            <Card
              key={dia}
              role="listitem"
              padding={2}
              variant={doDia.length > 0 ? 'default' : 'muted'}
              xstyle={dia === hoje ? estilos.hoje : undefined}
              aria-current={dia === hoje ? 'date' : undefined}>
              <VStack gap={2}>
                <Text
                  type="supporting"
                  weight={dia === hoje ? 'bold' : 'medium'}
                  color={dia === hoje ? 'primary' : 'secondary'}>
                  {nomeDoDia(dia, hoje)}
                </Text>
                {doDia.map((prazo, i) => (
                  <Prazo key={i} prazo={prazo} />
                ))}
              </VStack>
            </Card>
          ))}
        </Grid>
      )}
    </VStack>
  );
}
