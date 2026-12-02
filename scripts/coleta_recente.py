"""Diz se uma fonte de retrato precisa de coleta: sai 0 (coletar) ou 3 (recente, pular).

Usado pelo workflow `coletar-dae.yml`, que tem vários horários por dia porque o GitHub descarta
execuções agendadas (02/12/2026: a das 06:40 não rodou). Só a primeira rodada do dia acessa o site.

Uso:
    uv run python scripts/coleta_recente.py dae_jundiai --horas 12
"""

import argparse
import sys
from datetime import UTC, datetime

from radar.cli import _criar_sessao
from radar.coleta.frescor import mais_novo, precisa_coletar

RECENTE = 3


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fonte")
    parser.add_argument("--horas", type=float, default=12.0)
    args = parser.parse_args()
    agora = datetime.now(UTC)
    with _criar_sessao() as sessao:
        ultimo = mais_novo(sessao, args.fonte)
    if precisa_coletar(ultimo, agora, args.horas):
        print(f"{args.fonte}: coletar (dado mais novo: {ultimo})")
        return 0
    print(f"{args.fonte}: recente (dado mais novo: {ultimo}), nada a fazer")
    return RECENTE


if __name__ == "__main__":
    sys.exit(main())
