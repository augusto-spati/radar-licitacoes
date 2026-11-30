"""Faixa plausível de desconto, comum ao histórico (editais) e aos preços de referência.

Valor final (homologado ou contratado) ÷ estimado fora de [0,3; 1,5] é erro no dado
(estimado por unidade numa ata, contratado zero, fator de unidade trocado): o desconto fica
de fora. É a mesma faixa do TCE-PE e do `suspeito` da 7b.1.
"""

from decimal import Decimal

RAZAO_PLAUSIVEL_MIN = Decimal("0.3")
RAZAO_PLAUSIVEL_MAX = Decimal("1.5")
# O mesmo em desconto (1 − razão): de −50% a 70%.
DESCONTO_MINIMO = 1 - RAZAO_PLAUSIVEL_MAX
DESCONTO_MAXIMO = 1 - RAZAO_PLAUSIVEL_MIN
