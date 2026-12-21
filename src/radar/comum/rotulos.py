"""Nome legível dos campos da comparação da análise (`radar.analise.comparacao`).

Fica em `comum` porque dois módulos independentes precisam da mesma tabela: `editais` (a
sugestão do checklist diz de qual exigência é o valor) e `analise` (as pendências do perfil).
São os mesmos nomes da tela da análise (`CAMPOS` em frontend/src/dados/formatos.ts). Campo novo
sem nome aqui sai pelo próprio nome, sem os sublinhados (`rotulo_campo_analise`).
"""

ROTULOS_CAMPO_ANALISE = {
    "capital_social_minimo": "Capital social mínimo",
    "patrimonio_liquido_minimo": "Patrimônio líquido mínimo",
    "garantia_proposta_percentual": "Garantia da proposta",
    "garantia_contratual_percentual": "Garantia contratual",
    "visita_tecnica": "Visita técnica",
    "consorcio": "Consórcio",
    "me_epp": "Participação de ME/EPP",
    "prazo_execucao_dias": "Prazo de execução",
    "documentos": "Documentos de habilitação",
    "atestados": "Atestado técnico",
    "subcontratacao": "Subcontratação",
    "qualificacao_pessoal": "Qualificação do profissional",
    "indice_lg": "Liquidez geral (LG)",
    "indice_lc": "Liquidez corrente (LC)",
    "indice_sg": "Solvência geral (SG)",
    "indice_eg": "Endividamento geral (EG)",
}


def rotulo_campo_analise(campo: str) -> str:
    """Nome legível do campo da análise; o desconhecido sai pelo próprio nome ("indice_xy" vira
    "Índice XY", "novo_campo" vira "Novo campo")."""
    if campo in ROTULOS_CAMPO_ANALISE:
        return ROTULOS_CAMPO_ANALISE[campo]
    if campo.startswith("indice_") and len(campo) > len("indice_"):
        return f"Índice {campo.removeprefix('indice_').upper()}"
    solto = campo.replace("_", " ").strip()
    return solto[:1].upper() + solto[1:]
