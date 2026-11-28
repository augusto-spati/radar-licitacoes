"""Sinal entre a coleta e a lista de abertos, sem coluna nova: a situação original.

Edital aberto cujo prazo a fonte sabe que mudou, mas não para quando (adiamento ou suspensão
publicado sem a data nova): a coleta grava o prazo nulo e esta situação original, e a lista de
abertos o mantém, com "data a confirmar", em vez de escondê-lo como os de prazo nulo.
"""

SITUACAO_DATA_A_CONFIRMAR = "Adiada ou suspensa: nova data a confirmar"
