"""Do achado à exigência: ancoragem no texto, normalização e junção. Código puro, sem LLM."""

import bisect
import logging
import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal
from difflib import SequenceMatcher

from pydantic import BaseModel

from radar.analise.datas import datas_do_texto, horas_do_texto
from radar.analise.exigencias import (
    CAMPOS_RISCO,
    DOCUMENTOS,
    DOCUMENTOS_POR_TRECHO,
    INDICES,
    QUALIFICACOES,
    TIPOS_PRAZO,
    Achado,
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    ItemRisco,
    Operador,
    PrazoProcesso,
    Subcontratacao,
    ValorEvidencia,
)
from radar.analise.hifenizacao import sem_hifenizacao, tem_hifenizacao

logger = logging.getLogger(__name__)

_MARCADOR = re.compile(r"\[\[pagina (\d+)\]\]")
_ESPACOS = re.compile(r"\s+")


@dataclass(frozen=True)
class AchadoAncorado:
    achado: Achado
    pagina: int
    # O número citado não confere com o edital e foi zerado: a comparação dá `verificar`, nunca
    # "sem quantidade" (que no atestado casaria pelo termo e daria `atende`).
    numero_sem_lastro: bool = False
    # O trecho fala do assunto, mas não sustenta o valor com clareza (consórcio "vedado" sem
    # frase de vedação do consórcio em si): a comparação dá `verificar`.
    duvida: bool = False
    # Ancorado em página de comunicado, errata ou resposta da Sanepar (quem marca é o extrator).
    # É achado comum: nunca substitui o do edital (`juntar`).
    comunicado: bool = False
    # Atestado sem menção de habilitação técnica por perto (`_em_habilitacao_tecnica`): parece
    # cláusula de execução. Fica sem quantidade e com `numero_sem_lastro`; na junção, vale
    # também para o mesmo trecho ancorado em outro pedaço (a página de sobreposição).
    fora_da_habilitacao: bool = False


@dataclass(frozen=True)
class Sinal:
    """O que o código lê direto do texto, sem o modelo (`sinais_do_texto`): `tipo` é
    `consorcio` (valor `permitido`), `soma_em_consorcio` (valor: o campo somável) ou
    `alternativa_aos_indices`."""

    tipo: str
    valor: str
    trecho: str
    pagina: int


# Muda quando muda o código que transforma a resposta do modelo em exigências (guardas,
# limpeza, leitura de comunicados): entra na versão da análise (`versao_prompt_atual`), para os
# editais abertos serem analisados de novo. As respostas pagas continuam no cache: a chave
# (`cache.chave_cache`) é feita do modelo, do prompt, do esquema e do texto enviado, e esta
# versão não entra nela. Reanalisar por causa dela não chama a IA de novo.
# 2026-11-30.2: guarda de habilitação técnica do atestado (`_em_habilitacao_tecnica`).
# 2026-11-30.3: a guarda marca em vez de descartar; vocabulário e quadro por lotes.
# 2026-11-30.4: "capacidade operacional" de ficha de produto não vale; o trecho da vedação
# de consórcio vai até a justificativa da mesma frase.
# 2026-11-30.5: faturamento e rentabilidade (`faturamento_ou_rentabilidade`) ficam um por trecho;
# atestado sem linguagem de habilitação é descartado (`atestado_sem_habilitacao`), com ela só
# na janela longa fica marcado; a janela atravessa o começo do pedaço.
# 2026-11-30.6: travas genéricas. Pertinência por campo (`PERTINENCIA`, motivo `fora_do_campo`,
# que absorve `atestado_sem_habilitacao`); resumo do modelo só com palavras do trecho
# (`resumo_sustentado`); trecho sem hifenização de fim de linha. O texto que vai ao modelo
# também perdeu a hifenização (`pipeline.preparar_paginas`), e isso muda a chave do cache por
# outro caminho: a primeira análise depois do deploy chama a IA de novo.
# 2026-11-30.7: achados da auditoria do gabarito de referência. Consórcio do impedimento do
# autor do projeto (art. 14, II) não é permitido nem vedado (`consorcio_do_autor_do_projeto`);
# metro de altura, profundidade ou diâmetro não vira km; penalidade em percentual é multa;
# quantidade com lastro em km e m trocados e por extenso.
# 2026-11-30.8: armadilhas do código. Soma em consórcio do texto condicional ("quando permitida
# a participação de consórcio") só com consórcio permitido; "custo estimado ... sigiloso" é
# orçamento sigiloso; hora colada no rótulo ("pública:10h") e "08H00M" (`datas.horas_do_texto`).
# 2026-11-30.9: revisão do PR #85. Diâmetro citado ao lado da extensão não deixa a rede em
# metros; "250 mil" não dá lastro a 1000 e "cinco e dez" não é 15; "responsável pelo projeto"
# também é o impedimento do art. 14.
# 2026-11-30.10: armadilhas do código com Sonnet e Haiku 5.5. Prazo do processo com o nome no
# começo da frase e índice "acima referido" têm lastro antes do trecho
# (`_lastro_antes_do_trecho`); "(LOTE 01)" na descrição não zera a quantidade do atestado;
# "01 (um) atestado" não é quantidade (`_so_conta_atestados`); garantia em reais ou acima de
# 100% fica sem número.
# 2026-11-30.11: revisão do .10. Quebra de linha antes de rótulo ou item corta a frase do
# prazo; manifestação ou análise do órgão é resposta; remissão que nomeia índices só vale
# para eles; "1 CAT" sem extenso não é contagem de atestados; unidade com "%" nunca é garantia
# em reais.
# 2026-12-01.1: consórcio "permitido" do modelo em frase só hipotética ou condicional (atestado
# de contrato executado em consórcio, "na hipótese de participação sob o regime de consórcio",
# "quando permitida a participação de consórcio") é descartado (`consorcio_hipotetico`): não
# põe mais em conflito a vedação do 12.2 e da Sanepar.
# 2026-12-01.2: garantia acima do teto legal (30%, art. 99 da Lei 14.133) é descartada (o 85%
# da garantia adicional da proposta inexequível); campo em conflito guarda um candidato por
# valor (`candidatos`), o que a arbitragem de conflitos (`arbitragem.py`) recebe.
VERSAO_DO_POS_PROCESSAMENTO = "2026-12-01.2"


def sem_acento(texto: str) -> str:
    """Minúsculo, sem acento e sem espaços nas pontas."""
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).lower().strip()


def _colapsar(texto: str) -> str:
    return _ESPACOS.sub(" ", texto).strip().casefold()


# Trecho mais curto que isso ancora em qualquer lugar ("de", "R$") e não é lastro de nada.
MINIMO_TRECHO = 20
# Campos em que `numero` é o valor exigido: ele precisa estar escrito no trecho citado.
CAMPOS_NUMERICOS = frozenset(
    {
        "atestado_tecnico",
        "capital_social_minimo",
        "patrimonio_liquido_minimo",
        "garantia_proposta",
        "garantia_contratual",
        "prazo_execucao",
        "valor_estimado",
        "subcontratacao",
        "indice_contabil",
        "pagamento",
        "penalidade",
        "mobilizacao",
        "exigencia_operacional",
        "reajuste",
        "prazo_processo",
        "bdi_referencia",
    }
)
_NUMERO_NO_TEXTO = re.compile(r"(\d[\d.,]*)(\s*(?:mil|milh(?:ao|oes)|bilh(?:ao|oes))\b)?")
_MULTIPLICADORES = {"mil": 1000, "milh": 1_000_000, "bilh": 1_000_000_000}
_MILHAR = re.compile(r"^\d{1,3}(\.\d{3})+$")


def _leituras(numeral: str) -> set[Decimal]:
    """Os valores que um numeral do texto pode ter ("250.000" é milhar ou decimal)."""
    bruto = numeral.rstrip(".,")
    valores: set[Decimal] = set()
    if "," in bruto:
        candidatos = [bruto.replace(".", "").replace(",", ".")]
    elif _MILHAR.match(bruto):
        candidatos = [bruto.replace(".", ""), bruto]
    else:
        candidatos = [bruto]
    for candidato in candidatos:
        try:
            valores.add(Decimal(candidato))
        except ArithmeticError:
            continue
    return valores


_POR_EXTENSO = {
    "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6,
    "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13,
    "quatorze": 14, "catorze": 14, "quinze": 15, "dezesseis": 16, "dezessete": 17,
    "dezoito": 18, "dezenove": 19, "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50,
    "sessenta": 60, "setenta": 70, "oitenta": 80, "noventa": 90, "cem": 100, "cento": 100,
    "duzentos": 200, "duzentas": 200, "trezentos": 300, "trezentas": 300,
    "quatrocentos": 400, "quatrocentas": 400, "quinhentos": 500, "quinhentas": 500,
    "seiscentos": 600, "seiscentas": 600, "setecentos": 700, "setecentas": 700,
    "oitocentos": 800, "oitocentas": 800, "novecentos": 900, "novecentas": 900,
}  # fmt: skip
_ESCALAS_POR_EXTENSO = {"mil": 1000, "milhao": 1_000_000, "milhoes": 1_000_000}
_PALAVRA = re.compile(r"[a-z]+")


# Palavra que faz do número por extenso uma fração: "0,5% (cinco décimos por cento)" não é 5.
_FRACAO_POR_EXTENSO = re.compile(r"^(?:decim|centesim|milesim|inteir|virgula)")


def _numeros_por_extenso(plano: str) -> set[Decimal]:
    """Números escritos só com palavras ("mil e quinhentos metros", "quinhentos metros"). Só
    espaço separa as palavras de um número ("6 (seis) e mil" são dois); depois do "e" vem parte
    menor que a anterior ("mil e quinhentos", "trinta e cinco"; "cinco e dez" são dois), nunca
    "mil". "Mil" logo depois de algarismo é o multiplicador de `numeros_do_texto` ("250 mil"),
    não 1000. "Um" ou "uma" sozinho é artigo, "cento" sozinho é o "por cento", e o número de
    uma fração ("cinco décimos", "vírgula cinco") não conta."""
    achados: set[Decimal] = set()
    total = grupo = 0
    palavras: list[str] = []
    fim_anterior = ordem = 0
    depois_do_e = fracao = False

    def fechar(seguinte: str = "") -> None:
        nonlocal total, grupo, depois_do_e
        inteiro = not fracao and not _FRACAO_POR_EXTENSO.match(seguinte)
        if palavras and palavras not in (["um"], ["uma"], ["cento"]) and inteiro:
            achados.add(Decimal(total + grupo))
        total = grupo = 0
        depois_do_e = False
        palavras.clear()

    for casamento in _PALAVRA.finditer(plano):
        palavra = casamento.group()
        if palavras and plano[fim_anterior : casamento.start()].strip():
            fechar()
        fim_anterior = casamento.end()
        if palavra == "e" and palavras and not depois_do_e:
            depois_do_e = True
            continue
        if depois_do_e and palavra in _ESCALAS_POR_EXTENSO:
            fechar()  # "seis e mil e quinhentos": o "mil" começa outro número
        elif depois_do_e and _POR_EXTENSO.get(palavra, 0) >= ordem:
            fechar()  # "entre cinco e dez": a parte depois do "e" não é menor
        multiplicador = not palavras and re.search(r"\d\s*$", plano[: casamento.start()])
        if palavra in _POR_EXTENSO:
            grupo += _POR_EXTENSO[palavra]
            ordem = _POR_EXTENSO[palavra]
        elif (
            palavra in _ESCALAS_POR_EXTENSO and (palavras or palavra == "mil") and not multiplicador
        ):
            total += (grupo or 1) * _ESCALAS_POR_EXTENSO[palavra]
            grupo = 0
            ordem = _ESCALAS_POR_EXTENSO[palavra]
        else:
            fechar(palavra)
            fracao = palavra == "virgula"
            continue
        depois_do_e = False
        palavras.append(palavra)
    fechar()
    return achados


def numeros_do_texto(texto: str) -> set[Decimal]:
    """Todo número escrito no texto: "R$ 250.000,00", "250 mil", "6 (seis)", "mil e
    quinhentos"."""
    plano = sem_acento(texto)
    achados: set[Decimal] = set()
    for casamento in _NUMERO_NO_TEXTO.finditer(plano):
        leituras = _leituras(casamento.group(1))
        achados |= leituras
        if casamento.group(2):
            palavra = casamento.group(2).strip()
            fator = next(v for k, v in _MULTIPLICADORES.items() if palavra.startswith(k))
            achados |= {valor * fator for valor in leituras}
    return achados | _numeros_por_extenso(plano)


def _numero_tem_lastro(achado: Achado) -> bool:
    """O número (cru ou já na unidade canônica) aparece escrito no trecho citado."""
    if achado.numero is None or achado.campo not in CAMPOS_NUMERICOS:
        return True
    numero = Decimal(str(achado.numero))
    if achado.campo == "indice_contabil":
        return _numero_do_indice_tem_lastro(achado.valor, numero, achado.trecho)
    aceitos = {numero}
    if achado.campo == "atestado_tecnico" and achado.unidade.strip():
        unidade, fator = normalizar_unidade(achado.unidade)
        aceitos.add(numero * fator)
        if unidade == "km":
            # O prompt aceita km para o que o edital escreve em metros ("5.038,50 m" vem como
            # 5,0385 km), e o contrário.
            aceitos |= {numero * 1000, numero / 1000}
    escritos = numeros_do_texto(achado.trecho)
    return any(a == e for a in aceitos for e in escritos)


# Como o edital cita cada índice contábil. O número do índice é o primeiro escrito depois da
# menção dele e antes da menção de outro: em "LG ≥ 1,00 e EG ≤ 0,50", 1,00 não é lastro do EG.
_MENCAO_DO_INDICE = {
    "lg": re.compile(r"\bi?lg\b|liquidez geral"),
    # "LC 123/2006" é a lei complementar, não a liquidez corrente.
    "lc": re.compile(r"\bi?lc\b(?!\s*(?:n[o.º]*\s*)?\d{2,3}\s*/)|liquidez corrente"),
    "sg": re.compile(r"\bi?sg\b|solvencia geral"),
    "eg": re.compile(r"\bi?eg\b|\bge\b|\biet\b|endividamento"),
}
_SIGLAS_DO_INDICE = {"ge": "eg", "iet": "eg", "ilg": "lg", "ilc": "lc", "isg": "sg", "ieg": "eg"}


def _nome_do_indice(valor: str) -> str:
    nome = _categoria(valor)
    return _SIGLAS_DO_INDICE.get(nome, nome)


def _numero_do_indice_tem_lastro(valor: str, numero: Decimal, trecho: str) -> bool:
    """O número está escrito no trecho; se o trecho cita vários índices, logo depois deste."""
    plano = sem_acento(_colapsar(trecho))
    mencao = _MENCAO_DO_INDICE.get(_nome_do_indice(valor))
    if mencao is None:
        return numero in numeros_do_texto(plano)
    for casamento in mencao.finditer(plano):
        fim = len(plano)
        for outra in _MENCAO_DO_INDICE.values():
            if outra is mencao:
                continue
            seguinte = outra.search(plano, casamento.end())
            if seguinte is not None:
                fim = min(fim, seguinte.start())
        do_indice = numeros_do_texto(plano[casamento.end() : fim])
        if do_indice:
            return numero in do_indice
    # "LG, LC e SG superiores a 1,00": o número vem depois da lista toda.
    return numero in numeros_do_texto(plano)


SIGILOSO = "sigiloso"
_UF_NO_FIM = re.compile(r"\s*[-/–(]\s*[A-Za-z]{2}\)?$")
_MINUSCULAS = frozenset({"de", "da", "do", "das", "dos", "e"})


def nome_municipio(valor: str) -> str:
    """O nome como o edital escreve, sem a UF no fim ("Curitiba/PR"); caixa alta vira título."""
    nome = _UF_NO_FIM.sub("", _ESPACOS.sub(" ", valor).strip()).strip(" ,.;:")
    if nome.isupper():
        palavras = nome.lower().split(" ")
        nome = " ".join(
            p if i and p in _MINUSCULAS else p[:1].upper() + p[1:] for i, p in enumerate(palavras)
        )
    return nome


# O trecho do valor estimado precisa falar de valor da contratação e não de outro valor do
# edital (garantia, capital, seguro... costumam ser maiores ou menores e passariam no lastro).
_TRECHO_DE_VALOR = re.compile(
    r"valor(es)? (estimado|global|total|maximo|de referencia|da contratacao|da licitacao)"
    r"|orcament|preco (maximo|global|total|de referencia|estimado)"
)
# Trecho que fala de outro valor (garantia, capital, BDI...) não sustenta valor estimado, em
# qualquer parte dele: na dúvida, nada ("—") em vez de um número errado.
_OUTRO_VALOR = re.compile(r"garantia|capital|patrimonio|multa|seguro|\bbdi\b|atestado|caucao")
# "incluído o BDI", "com BDI": o BDI só é mencionado, o número continua sendo o valor.
_MENCAO_DE_BDI = re.compile(
    r"\b(com|incluid[oa]s?|inclus[oa]s?|inclusive|incluindo|contemplando|ja incluso)"
    r"( o| os)? (bdi|encargos)\b"
)
# Orçamento sigiloso: o orçamento (ou valor estimado) vem antes de "sigiloso", sem ";" no meio.
# O sigilo da proposta, da oferta ou do lance ("sigilo das propostas", "preços ofertados
# sigilosos") não conta; a proposta citada como o momento da divulgação, sim. "O custo estimado
# da contratação possui caráter sigiloso" (pncp 002388, TR 9.1) é o orçamento; o "valor final
# mínimo parametrizado ... sigiloso" (o mesmo edital, 3.12) é do lance e fica de fora.
_ORCAMENTO_SIGILOSO = re.compile(
    r"(orcament|valor(es)? (estimado|de referencia|global|total|maximo)"
    r"|custos? (estimado|de referencia|global|total)"
    r"|precos? (estimado|de referencia|maximo))[^;]{0,200}?sigilos"
)
_PROPOSTA_SIGILOSA = re.compile(
    r"(propost|ofert|lance)\w*[^.;,]{0,30}sigil|sigil\w* d[aeo]s? (propost|ofert|lance)"
)
# Onde o objeto é executado; e o que é sede, foro ou endereço de sessão.
_TRECHO_DE_EXECUCAO = re.compile(
    r"local d[aeo]s? (execucao|obras?|servicos?|prestacao|entrega)"
    r"|\bexecu(cao|tad[oa]s?|tar|tara|tarao)\b|municipios? de execucao"
    r"|(obras?|servicos?) (em|no|na|nos|nas) "
)
_TRECHO_DE_SEDE = re.compile(
    r"\bsede\b|\bforo\b|comarca|endereco d[aeo]s? (sessao|sede|orgao|companhia)"
    r"|sessao publica|protocolo|sala d[aeo]s? (reuni|licita|sess)"
)
# Mais de um município num achado ("Cambé e Ibiporã", "Cambé, Ibiporã").
_VARIOS = re.compile(r",|;| e |/")
# Um "13.303" (lei, lido como decimal) com lastro não é valor estimado.
VALOR_MINIMO = Decimal(1000)


# O que o trecho precisa dizer para sustentar cada valor categórico dos campos novos.
_LASTRO_DA_QUALIFICACAO = {
    "registro_crea": re.compile(r"\bcrea\b|conselho regional de engenharia"),
    "registro_cau": re.compile(r"\bcau\b|conselho de arquitetura"),
    "certificacao_abendi": re.compile(r"\babendi\b"),
    "outra_certificacao": re.compile(r"certific"),
    "responsavel_tecnico": re.compile(r"responsave(l|is) tecnic"),
    "vinculo_profissional": re.compile(
        r"vincul|quadro permanente|contrato de prestacao|carteira de trabalho|\bctps\b|\bsocio"
    ),
}
_LASTRO_DO_CRITERIO = {
    "menor_preco": re.compile(r"menor(es)? (preco|valor)"),
    "maior_desconto": re.compile(r"maior(es)? (percentual de )?desconto"),
    "tecnica_e_preco": re.compile(r"tecnica e (de )?preco"),
    "melhor_tecnica": re.compile(r"melhor tecnica"),
    "maior_lance": re.compile(r"maior (lance|oferta)"),
    "maior_retorno_economico": re.compile(r"maior retorno economico"),
}
CRITERIOS_DE_JULGAMENTO = tuple(_LASTRO_DO_CRITERIO)
MODOS_DE_DISPUTA = ("aberto", "fechado", "aberto_fechado", "fechado_aberto")
_LASTRO_DO_PRAZO = {
    "impugnacao": re.compile(r"impugn"),
    "esclarecimento": re.compile(r"esclarec"),
    "sessao": re.compile(r"sessao|abertura|disputa|lances"),
    "visita_tecnica": re.compile(r"visita|vistoria"),
}
TIPOS_DE_MOBILIZACAO = ("prazo", "equipe", "equipamento", "veiculo")
TIPOS_OPERACIONAIS = (
    "aplicativo",
    "gps",
    "relatorio",
    "sla",
    "produtividade",
    "quilometragem",
)
_LASTRO_OPERACIONAL = {
    "aplicativo": re.compile(r"aplicativo|\bapp\b|software|sistema|plataforma"),
    "gps": re.compile(r"\bgps\b|rastre|georref|geolocal"),
    "relatorio": re.compile(r"relatorio"),
    "quilometragem": re.compile(r"\bkm\b|quilomet"),
}
_LASTRO_DA_MOBILIZACAO = {
    "prazo": re.compile(r"mobiliza|inici|ordem de servico"),
    "veiculo": re.compile(r"veicul|caminh|\bcarros?\b|motociclet|utilitario"),
}
_LASTRO_POR_VALOR: dict[str, dict[str, re.Pattern[str]]] = {
    "qualificacao_pessoal": _LASTRO_DA_QUALIFICACAO,
    "criterio_julgamento": _LASTRO_DO_CRITERIO,
    "prazo_processo": _LASTRO_DO_PRAZO,
    "exigencia_operacional": _LASTRO_OPERACIONAL,
    "mobilizacao": _LASTRO_DA_MOBILIZACAO,
}


# Pagamento: "medição" sozinha não basta, e "efetuar a medição das pressões através de
# manômetros portáteis" (cláusula técnica do SeMAE São Carlos, 30/11/2026) virava condição de
# pagamento. Vale o vocabulário de pagamento, ou a medição dos serviços com periodicidade ou
# base de quantidades ("As medições serão em período mensal, contemplando somente os serviços
# efetivamente executados"): na obra pública a medição periódica é a base do pagamento, e a
# periodicidade dela é o fluxo de caixa de quem executa. Medição de grandeza física (pressão,
# vazão, nível) sem nada disso é `fora_do_campo`.
_VOCABULARIO_DE_PAGAMENTO = re.compile(
    r"pagament|\bpag[oa]s?\b|\bpag(?:ar|ara|arao|avel|aveis)\b|fatura|nota fiscal|\bnf-?e\b"
    r"|liquidac|adimplemento|\b(?:credit|deposit)\w* em conta|ordem bancaria|\bremunera|desembolso"
)
_MEDICAO_DOS_SERVICOS = re.compile(
    r"\bbolet(?:im|ins) de medic|\b(?:planilha|periodo|ciclo) de medic"
    r"|\bmedic(?:ao|oes)\b[^.;]{0,80}?(?:\bmensa|\bquinzena|\bsemana|\bperiodo"
    r"|\b(?:servicos|obras|quantidades|quantitativos|parcelas?)\b[^.;]{0,30}?"
    r"\b(?:efetivamente )?(?:executad|realizad|prestad))"
    r"|\b(?:mensa\w*|quinzena\w*|periodo)\b[^.;]{0,40}?\bmedi(?:c|d[oa]s?\b)"
    r"|\bmedid[oa]s (?:mensa|quinzena|semana)"
)


def _modo_tem_lastro(valor: str, trecho: str) -> bool:
    aberto = re.search(r"\babert[oa]\b", trecho) is not None
    fechado = re.search(r"\bfechad[oa]\b", trecho) is not None
    if valor in ("aberto_fechado", "fechado_aberto"):
        return aberto and fechado
    return (aberto and not fechado) if valor == "aberto" else (fechado and not aberto)


def _campo_novo_tem_lastro(campo: str, valor: str, trecho: str) -> bool:
    """Campos de habilitação novos e ficha de risco: o trecho fala do que o achado diz. Valor
    fora do vocabulário passa aqui e cai na junção (`fora_do_vocabulario`)."""
    if campo == "indice_contabil":
        mencao = _MENCAO_DO_INDICE.get(_nome_do_indice(valor))
        return mencao is None or mencao.search(trecho) is not None
    if campo == "modo_disputa":
        return valor not in MODOS_DE_DISPUTA or _modo_tem_lastro(valor, trecho)
    if campo in _LASTRO_POR_VALOR:
        padrao = _LASTRO_POR_VALOR[campo].get(valor)
        return padrao is None or padrao.search(trecho) is not None
    return True


# Vedação do consórcio em si: "vedada a participação de empresas reunidas em consórcio", "não
# será admitida a participação de consórcios", o item "que estejam constituídas sob a forma de
# consórcio" da lista de quem não pode participar.
_VEDACAO_DO_CONSORCIO = re.compile(
    r"(vedad|proibid|impedid)\w*[^.;]{0,100}consorcio"
    r"|nao (se |sera |serao |e |sao |podera |poderao )?(permit|admit|aceit)\w*[^.;]{0,100}consorcio"
    r"|nao poder(a|ao)[^.;]{0,140}consorcio"
    r"|consorcios?[^.;]{0,80}nao (sera |serao |e |sao )?(permit|admit|aceit)"
    r"|(constituid|reunid|organizad)\w* (sob a forma de|em|sob o regime de|na forma de) consorcio"
)
# Regra para quem participa em consórcio, que só existe porque o consórcio é admitido (OE-269/26,
# 12.1.2: "Não será permitida a participação em consórcio de empresa que esteja participando
# como Proponente isolada ... de uma mesma empresa como consorciada em mais de 1 (um) consórcio").
# Só vale quando a própria oração fala da empresa em mais de um consórcio ou da consorciada:
# "simultânea", "mais de uma empresa" e "de empresa que" soltos não bastam (aparecem ao lado de
# vedações de verdade, e descartar a vedação daria "apto" a quem depende de consórcio).
_REGRA_DE_CONSORCIADA = re.compile(
    r"em consorcio de (empresa|pessoa|licitante|proponente)"
    r"|como consorciad[ao]|(empresa|pessoa|licitante|proponente) consorciad[ao]"
    r"|mais de (1|um)( \((um|hum)\))? consorcio|outro consorcio"
    r"|consorciad[ao]s?[^.;]{0,60}isoladamente"
)
_ORACAO = re.compile(r"[.;]\s+")
# Impedimento do art. 14, II, da Lei 14.133 na lista de quem não pode participar: "empresa,
# isoladamente ou em consórcio, responsável pela elaboração do projeto básico ou do projeto
# executivo" (pncp 000070, 3.5.8; 000677, 2.6.3; 000249, 3.2.4; 000284, 2.5.3; 001007, 3.3.5;
# 000076, 2.8.3). O consórcio ali qualifica o autor do projeto: não diz se o consórcio é
# admitido nem o veda. Lido como "permitido", dava "apto" a quem depende de consórcio em
# edital que não trata do assunto (auditoria do gabarito de referência, 30/11/2026).
_CONSORCIO_DO_AUTOR_DO_PROJETO = re.compile(
    r"\b(?:isoladamente|individualmente) ou (?:em|reunid[ao]s? em|sob a forma de) consorcio,?"
    r" (?:e |que (?:seja|for|tenha sido) )?responsave(?:l|is)"
    r" pel[ao] (?:elaboracao|autoria|projeto)"
)


def consorcio_so_do_autor_do_projeto(texto: str) -> bool:
    """O texto só fala de consórcio no impedimento do autor do projeto (art. 14, II)."""
    plano = _juntar_consorcio(texto)
    return bool(_CONSORCIO_DO_AUTOR_DO_PROJETO.search(plano)) and (
        "consorci" not in _CONSORCIO_DO_AUTOR_DO_PROJETO.sub(" ", plano)
    )


# Consórcio só em hipótese ou condição, que não diz se ele é admitido (Haiku 5.5, 01/12/2026,
# lido como "permitido"; com a vedação do 12.2 e da Sanepar, o campo ia a conflito e o edital a
# `verificar`): o atestado de contrato executado em consórcio ("No caso de a Proponente
# utilizar ... atestado(s) de obras, referente(s) a contratos executados sob o regime de
# consórcio", Sanepar 22.2.2.1.3), a Resolução de habilitação anexada ("Na hipótese de
# participação sob o regime de consórcio", OE-337) e o texto-padrão "Quando permitida a
# participação de consórcio" (pncp 001039, 7.3, que veda no 2.6.8).
_CONSORCIO_HIPOTETICO = re.compile(
    r"\b(?:quando|caso|se) (?:for |forem |seja |sejam |estiver )?(?:permitid|admitid|aceit)\w*"
    r"[^.;]{0,80}consorci"
    r"|\b(?:na hipotese|no caso|em caso|em se tratando)\b[^.;]{0,160}consorci"
    r"|\bexecutad[ao]s?[^.;]{0,40}(?:sob o regime de|sob a forma de|em) consorcio"
)


def consorcio_so_hipotetico(texto: str) -> bool:
    """O texto só fala de consórcio em hipótese ou condição, sem admiti-lo com todas as
    letras ("isoladamente ou sob o regime de consórcio", "será permitida a participação de
    empresas em consórcio")."""
    plano = _juntar_consorcio(texto)
    return bool(_CONSORCIO_HIPOTETICO.search(plano)) and not _CONSORCIO_PERMITIDO.search(plano)


# A justificativa da vedação costuma estar na mesma frase, fora do pedaço que o modelo cita:
# depois ("..., pelas seguintes razões: I – o objeto ...", Pains) ou antes ("Considerando que
# ..., entende-se que é conveniente a vedação", CESAMA). Com ela na frase, o trecho gravado
# vai até o fim (ou o começo) da frase, e a regra de pontos contestáveis vê a justificativa.
_JUSTIFICATIVA_DA_VEDACAO = re.compile(
    r"\bjustific|\btendo em vista\b|\bem razao d|\bem virtude d|\bconsiderando\b"
    r"|\bpel[ao]s? (?:seguintes? )?(?:razoes|razao|motivos?)\b|\bja que\b|\buma vez que\b"
    r"|\bvisto que\b|\bhaja vista\b|\bentende-se\b|\bporquanto\b|\bpois\b"
)


def _juntar_consorcio(trecho: str) -> str:
    """Sem acento e com "con sórcio" e "consór- cios" (pypdf) de volta a uma palavra."""
    plano = sem_acento(_colapsar(trecho))
    return re.sub(r"con\s?sor-?\s?cio", "consorcio", plano)


def classe_da_vedacao_de_consorcio(trecho: str) -> str:
    """`consorciada` (regra para quem participa em consórcio: não é vedação), `vedacao` (o
    consórcio em si é vedado) ou `duvida` (fala de consórcio, mas não diz que é vedado)."""
    plano = _juntar_consorcio(trecho)
    oracoes = [o for o in _ORACAO.split(plano) if o]
    regras = [bool(_REGRA_DE_CONSORCIADA.search(o)) for o in oracoes]
    # Uma oração que veda o consórcio e não é regra de consorciada decide, mesmo com a regra
    # em outra oração do trecho.
    if any(
        _VEDACAO_DO_CONSORCIO.search(o) and not regra
        for o, regra in zip(oracoes, regras, strict=True)
    ):
        return "vedacao"
    return "consorciada" if any(regras) else "duvida"


# Garantia do contrato (ou de execução) devolvida como garantia de proposta: o trecho decide.
_GARANTIA_DE_PROPOSTA = re.compile(
    r"garantia d[ae] (manutencao d[ae] )?proposta|garantia de participacao"
    r"|manutencao d[ae] proposta"
)
# Expressão de execução do contrato; só mencionar o contrato ou a contratada não basta
# ("garantia de 1% para participar, devolvida após a assinatura do contrato" é de proposta).
_GARANTIA_DO_CONTRATO = re.compile(
    r"garantia (de execucao|contratual|d[oe] contrato)|execucao (contratual|do contrato)"
    r"|valor (total |global |inicial |atualizado )?do contrato"
)


def garantia_e_do_contrato(trecho: str) -> bool:
    plano = sem_acento(_colapsar(trecho))
    return bool(_GARANTIA_DO_CONTRATO.search(plano)) and not _GARANTIA_DE_PROPOSTA.search(plano)


# Errata: "onde se lê: <texto antigo> leia-se: <texto novo>". O texto antigo é descartado só
# quando o fecho correspondente está escrito adiante, a até `ALCANCE_DO_FECHO` caracteres do
# "onde se lê"; sem fecho reconhecido, nada é descartado (descartar o que não devia apaga
# exigência do edital e dá "apto" sem lastro). O texto NOVO não ganha nenhum tratamento: é
# achado comum, como tudo o que vem de comunicado.
ALCANCE_DO_FECHO = 1500
_ONDE_SE_LE = re.compile(r"\bonde se le\b")
_FECHO_DA_ERRATA = re.compile(
    r"\bleia\s*[-–—]?\s*se\b|\ble\s*[-–—]\s*se\b"
    r"|\bpass[ae]m?(-se)? a (ter|constar|vigorar|ler|ser)\b"
    r"|\bficam? alterad[oa]s? para\b|\bnova redacao\b"
)


def _substituido(dobrado: str, inicio: int, tamanho: int = 0) -> bool:
    """O trecho [inicio, inicio + tamanho) fica entre um "onde se lê" e o fecho que vem logo
    depois: é o texto antigo, que a errata tirou do edital."""
    piso = max(0, inicio - ALCANCE_DO_FECHO)
    ondes = list(_ONDE_SE_LE.finditer(dobrado, piso, inicio))
    if not ondes:
        return False
    onde = ondes[-1].end()
    if _FECHO_DA_ERRATA.search(dobrado, onde, inicio):
        return False  # já depois do fecho: texto novo
    return _FECHO_DA_ERRATA.search(dobrado, inicio + tamanho, onde + ALCANCE_DO_FECHO) is not None


def _achar(dobrado: str, citado: str) -> int:
    """A primeira ocorrência que não está em texto substituído; sem nenhuma assim, a primeira."""
    primeira = posicao = dobrado.find(citado)
    while posicao >= 0 and _substituido(dobrado, posicao, len(citado)):
        posicao = dobrado.find(citado, posicao + 1)
    return posicao if posicao >= 0 else primeira


def _sigiloso_tem_lastro(trecho: str) -> bool:
    """O trecho diz que o orçamento é sigiloso, e o que é sigiloso não é a proposta."""
    return bool(_ORCAMENTO_SIGILOSO.search(trecho)) and not _PROPOSTA_SIGILOSA.search(trecho)


def _dado_tem_lastro(achado: Achado) -> bool:
    """Valor estimado, orçamento sigiloso e município: o trecho precisa sustentar o dado
    (que o trecho é do campo, a tabela `PERTINENCIA` já conferiu).

    Valor: o trecho fala do valor da contratação (`_TRECHO_DE_VALOR`) e de nenhum outro valor
    (garantia, capital, BDI...; "com BDI" é só menção). Sigiloso: o orçamento é o que é
    sigiloso. Município: o nome está no trecho, que não é de sede, foro ou endereço de sessão,
    e é um município só.
    """
    trecho = sem_acento(_colapsar(achado.trecho))
    if achado.campo == "municipio_execucao":
        nome = sem_acento(nome_municipio(achado.valor))
        return (
            len(nome) >= 3
            and nome in trecho
            and not _VARIOS.search(nome)
            and not _TRECHO_DE_SEDE.search(trecho)
        )
    if achado.campo == "valor_estimado":
        if _categoria(achado.valor) == SIGILOSO:
            return _sigiloso_tem_lastro(trecho)
        return bool(_TRECHO_DE_VALOR.search(trecho)) and not _OUTRO_VALOR.search(
            _MENCAO_DE_BDI.sub(" ", trecho)
        )
    return _campo_novo_tem_lastro(achado.campo, _categoria(achado.valor), trecho)


# Ancoragem quase literal: o Nova Lite copia o trecho perdendo letras ("detção" por "detecção",
# "prestaá" por "prestará") ou acentos, e a busca exata descartava a exigência (OE-306/26: o
# atestado de 4.500.000 m). Aceita até 1 edição a cada `CARACTERES_POR_EDICAO` caracteres
# (mínimo 1), comparando sem acento, sem caixa e com espaços colapsados; o trecho guardado
# passa a ser o do edital, então continua literal. A distância de edição não vê sentido, então
# cada palavra que difere precisa ser erro de digitação da mesma palavra (`_mesma_palavra`):
# nenhuma palavra inteira a mais ou a menos ("não"), nenhum número diferente ("5%" e "50%"),
# nenhum antônimo ("autorizada" e "desautorizada", "poderá" e "deverá"). Uma lista de palavras
# de polaridade não fecha essa classe (revisão do PR #65). Os campos categóricos, em que uma
# palavra muda o valor, nem passam pelo aproximado (`_SO_ENCAIXE_EXATO`).
CARACTERES_POR_EDICAO = 25
_SEMENTE = 10
_MAX_CANDIDATOS_POR_SEMENTE = 50
_MAX_ENCAIXES = 3
# Acima disso a distância de edição fica cara e o trecho já não é "uma ou duas frases".
_MAX_TRECHO_APROXIMADO = 600
_SO_ENCAIXE_EXATO = frozenset(
    {
        "consorcio",
        "visita_tecnica",
        "me_epp",
        "subcontratacao",
        "qualificacao_pessoal",
        "criterio_julgamento",
        "modo_disputa",
    }
)
_MAX_EDICOES_NA_PALAVRA = 2
# Proteção a mais: pares curtos que um erro de até 2 letras transformaria um no outro.
_NUNCA_TROCAR = frozenset({"nao", "nem", "sem", "maior", "menor", "mais", "menos"})
_PONTUACAO = ".,;:!?()[]\"'“”‘’–—-•"
_NEGACAO = {"nao", "nem"}
# Vírgula também fecha: "isoladas ou não, inclusive reunidas em consórcio" admite consórcio.
_FIM_DE_ORACAO = re.compile(r"[.;:!?,]\s|\]\]")
_PALAVRAS_ANTES = 3
# O verbo logo depois do "não" diz o sentido: "não ... permitida" veda; "não ... exigida" libera.
_VERBO_PERMISSIVO = re.compile(r"^(permit|admit|aceit|autoriz|pode|poder|facult)")
_VERBO_RESTRITIVO = re.compile(r"^(exig|obrigat|dev|vedad|veda|proib|imped)")
_VALORES_PERMISSIVOS = {
    "consorcio": {"permitido"},
    "visita_tecnica": {"facultativa", "nao_exigida"},
    # `parcial` fica fora dos dois: "não será permitida a subcontratação total" é parcial.
    "subcontratacao": {"permitida"},
}
_VALORES_RESTRITIVOS = {
    "consorcio": {"vedado"},
    "visita_tecnica": {"obrigatoria"},
    "subcontratacao": {"vedada"},
}


_PLURAL = re.compile(r"\((?:s|es|ns|is|as|os)\)", re.IGNORECASE)


def _dobrar(texto: str) -> tuple[str, list[int]]:
    """Texto sem acento, minúsculo e com espaços colapsados; e, por caractere, o índice no
    original."""
    saida: list[str] = []
    indices: list[int] = []
    espaco = hifen = False
    for indice, caractere in enumerate(texto):
        if caractere.isspace():
            espaco = bool(saida) and not hifen
            continue
        hifen = False
        if caractere == "-" and not espaco and saida and saida[-1].isalpha():
            # Hifenização de fim de linha do pypdf: "consór-\ncios" vira "consorcios".
            seguinte = texto[indice + 1 : indice + 41].lstrip()
            if texto[indice + 1 : indice + 2] == "\n" and seguinte[:1].islower():
                hifen = True
                continue
        if espaco and caractere == "(" and saida[-1].isalpha() and _PLURAL.match(texto, indice):
            # "atestado (s)" e "atestado(s)" são a mesma coisa: o edital escreve de um jeito e
            # o modelo copia do outro (rodada 2, percentual-da-quantidade).
            espaco = False
        if espaco:
            saida.append(" ")
            indices.append(indice)
            espaco = False
        decomposto = unicodedata.normalize("NFKD", caractere)
        for c in decomposto:
            if not unicodedata.combining(c):
                saida.append(c.lower())
                indices.append(indice)
    return "".join(saida), indices


def _melhor_encaixe(padrao: str, janela: str, limite: int) -> tuple[int, int, int] | None:
    """(edições, início, fim) do trecho de `janela` mais parecido com `padrao` (Sellers); None
    assim que nenhuma linha da matriz fica dentro do `limite`."""
    anterior = [(0, j) for j in range(len(janela) + 1)]  # (custo, início) com começo livre
    for i in range(1, len(padrao) + 1):
        atual = [(i, 0)]
        for j in range(1, len(janela) + 1):
            troca = anterior[j - 1][0] + (padrao[i - 1] != janela[j - 1])
            opcoes = (
                (troca, anterior[j - 1][1]),
                (anterior[j][0] + 1, anterior[j][1]),
                (atual[j - 1][0] + 1, atual[j - 1][1]),
            )
            atual.append(min(opcoes))
        if min(custo for custo, _ in atual) > limite:
            return None
        anterior = atual
    custo, fim = min((anterior[j][0], j) for j in range(len(janela) + 1))
    return custo, anterior[fim][1], fim


def _encaixe_aproximado(trecho: str, texto: str) -> tuple[int, int] | None:
    """Início e fim, em `texto` dobrado, do trecho quase igual a `trecho` (já dobrado)."""
    limite = max(1, len(trecho) // CARACTERES_POR_EDICAO)
    # Sementes de `_SEMENTE` caracteres sem sobreposição votam no início provável: com até
    # `limite` edições, a maioria delas fica intacta no lugar certo, e só os inícios mais votados
    # passam pela distância de edição (que é quadrática no tamanho do trecho).
    votos: Counter[int] = Counter()
    for deslocamento in range(0, len(trecho) - _SEMENTE + 1, _SEMENTE):
        semente = trecho[deslocamento : deslocamento + _SEMENTE]
        posicao = texto.find(semente)
        vistos = 0
        while posicao >= 0 and vistos < _MAX_CANDIDATOS_POR_SEMENTE:
            balde = (posicao - deslocamento) // (2 * limite + 1)
            votos[balde] += 1  # e no vizinho: início perto da borda não divide os votos
            votos[balde + 1] += 1
            posicao = texto.find(semente, posicao + 1)
            vistos += 1
    sementes = max(1, (len(trecho) - _SEMENTE) // _SEMENTE + 1)
    minimo_de_votos = max(1, sementes // 3)
    inicios = [
        max(0, (balde - 1) * (2 * limite + 1))
        for balde, total in votos.most_common(_MAX_ENCAIXES)
        if total >= minimo_de_votos
    ]
    melhor: tuple[int, int, int] | None = None
    for inicio in inicios:
        janela = texto[inicio : inicio + len(trecho) + 6 * limite + 2]
        encaixe = _melhor_encaixe(trecho, janela, limite)
        if encaixe is not None and encaixe[0] <= limite:
            if melhor is None or encaixe[0] < melhor[0]:
                melhor = (encaixe[0], inicio + encaixe[1], inicio + encaixe[2])
    return None if melhor is None else (melhor[1], melhor[2])


def _palavras(texto_dobrado: str) -> list[str]:
    return [p for p in (bruta.strip(_PONTUACAO) for bruta in texto_dobrado.split()) if p]


def _tem_digito(palavra: str) -> bool:
    return any(c.isdigit() for c in palavra)


def _distancia(a: str, b: str) -> int:
    """Distância de edição (Levenshtein) entre duas palavras."""
    anterior = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        atual = [i]
        for j, cb in enumerate(b, start=1):
            atual.append(min(anterior[j] + 1, atual[j - 1] + 1, anterior[j - 1] + (ca != cb)))
        anterior = atual
    return anterior[-1]


def _mesma_palavra(citada: str, literal: str) -> bool:
    """`citada` é erro de digitação de `literal`: mesma primeira letra, tamanho e distância até
    `_MAX_EDICOES_NA_PALAVRA`, sem dígito (número tem de ser igual) e fora de `_NUNCA_TROCAR`."""
    return (
        not _tem_digito(citada)
        and not _tem_digito(literal)
        and citada[:1] == literal[:1]
        and abs(len(citada) - len(literal)) <= _MAX_EDICOES_NA_PALAVRA
        and _distancia(citada, literal) <= _MAX_EDICOES_NA_PALAVRA
        and not {citada, literal} & _NUNCA_TROCAR
    )


def _so_erros_de_digitacao(citado: str, literal: str) -> tuple[bool, bool]:
    """(encaixa, número diferente). Cada palavra que difere entre a citação e o literal
    (dobrados) é erro de digitação da palavra do edital no mesmo lugar, ou um número no lugar
    de outro número; nenhuma palavra inteira entra ou sai. Número trocado encaixa, mas o achado
    perde o número (`numero_sem_lastro`)."""
    a, b = _palavras(citado), _palavras(literal)
    numero_diferente = False
    for operacao, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if operacao == "equal":
            continue
        if operacao != "replace" or i2 - i1 != j2 - j1:
            return False, False
        for x, y in zip(a[i1:i2], b[j1:j2], strict=True):
            if _tem_digito(x) and _tem_digito(y):
                numero_diferente = True
            elif not _mesma_palavra(x, y):
                return False, False
    return True, numero_diferente


# Hifenização de fim de linha no trecho que o painel mostra (`hifenizacao`): o texto que vai
# ao modelo já sai do pipeline sem ela (`pipeline.preparar_paginas`); o trecho guardado a
# partir de texto cru (evals, análise antiga) é limpo aqui com a regra local. Citação com o
# hífen ("aplica-se" de "aplica-" no fim da linha, ou "executa- dos") ancora pelo candidato
# sem ele.
_HIFEN_ENTRE_LETRAS = re.compile(r"(?<=[a-z])- ?(?=[a-z])")


@dataclass(frozen=True)
class _Texto:
    """O texto do trecho dobrado uma vez por chamada de `ancorar`."""

    original: str
    dobrado: str
    indices: list[int]

    @classmethod
    def de(cls, texto: str) -> "_Texto":
        # O marcador `[[pagina N]]` vira espaços (os índices continuam os do texto enviado): a
        # exigência que atravessa a quebra de página ancora, e o trecho guardado sai sem ele.
        mascarado = _MARCADOR.sub(lambda m: " " * len(m.group()), texto)
        dobrado, indices = _dobrar(mascarado)
        return cls(mascarado, dobrado, indices)

    def palavras_inteiras(self, inicio: int, fim: int) -> tuple[int, int]:
        """[inicio, fim) estendido até as bordas das palavras das pontas."""
        while inicio > 0 and self.dobrado[inicio - 1].isalnum():
            inicio -= 1
        while fim < len(self.dobrado) and self.dobrado[fim].isalnum():
            fim += 1
        return inicio, fim

    def _bruto(self, inicio: int, fim: int) -> str:
        return self.original[self.indices[inicio] : self.indices[fim - 1] + 1]

    def literal(self, inicio: int, fim: int) -> str:
        """O original entre as posições dobradas [inicio, fim), espaços colapsados e a
        hifenização de fim de linha desfeita (`sem_hifenizacao`)."""
        return _ESPACOS.sub(" ", sem_hifenizacao(self._bruto(inicio, fim))).strip()

    def tem_hifenizacao(self, inicio: int, fim: int) -> bool:
        """O original entre as posições dobradas tem hífen de fim de linha."""
        return tem_hifenizacao(self._bruto(inicio, fim))


def _ancorar_aproximado(trecho: str, texto: _Texto) -> tuple[int, int, bool] | None:
    """Início e fim (dobrados) do literal do edital quase igual ao trecho, sem mudar o sentido,
    e se algum número citado difere do edital."""
    citado, _ = _dobrar(trecho)
    if len(citado) > _MAX_TRECHO_APROXIMADO:
        return None
    encaixe = _encaixe_aproximado(citado, texto.dobrado)
    if encaixe is None:
        return None
    inicio, fim = encaixe
    # O começo livre da distância pode cair no meio de uma palavra.
    inicio, fim = texto.palavras_inteiras(inicio, fim)
    literal = texto.dobrado[inicio:fim]
    encaixa, numero_diferente = _so_erros_de_digitacao(citado, literal)
    if not encaixa:
        return None
    return inicio, fim, numero_diferente


def _negacao_antes(texto: _Texto, inicio: int) -> int | None:
    """Posição dobrada de um "não"/"nem" entre as `_PALAVRAS_ANTES` palavras antes de `inicio`,
    na mesma oração ("Não será permitida ..." citado como "Será permitida ...")."""
    antes = texto.dobrado[max(0, inicio - 80) : inicio]
    cortes = list(_FIM_DE_ORACAO.finditer(antes))
    deslocamento = max(0, inicio - 80) + (cortes[-1].end() if cortes else 0)
    oracao = texto.dobrado[deslocamento:inicio]
    for casamento in reversed(list(re.finditer(r"\S+", oracao))[-_PALAVRAS_ANTES:]):
        if casamento.group().strip(_PONTUACAO) in _NEGACAO:
            return deslocamento + casamento.start()
    return None


def _numeros_do_valor_no_trecho(valor: str, trecho: str) -> bool:
    """Toda palavra com dígito do `valor` (texto do modelo) está escrita no trecho do edital."""
    palavras = set(_palavras(_dobrar(trecho)[0]))
    return all(p in palavras for p in _palavras(_dobrar(valor)[0]) if _tem_digito(p))


# "(LOTE 01)" ou "item 2" na descrição é a referência do modelo ao lote, que o trecho do item
# ("a) Sub base ...: 530,40m³.") não repete: não é número da descrição (atestado-quantidades-
# por-lote, Sonnet 5.5, 30/11/2026, que perdia as 4 quantidades).
_REFERENCIA_AO_LOTE = re.compile(
    r"\b(?:lotes?|itens|item|grupos?)\s*(?:n[o.º°]*\s*)?\d+\b", re.IGNORECASE
)


# Quantos atestados o edital pede ("no mínimo, 01 (um) atestado de capacidade técnica") não é
# quantidade do serviço: os dois modelos devolviam quantidade 1 "un" (atestado-um-atestado-nao-
# e-quantidade, Sonnet e Haiku 5.5, 30/11/2026), e a comparação cobrava 1 unidade de quem tem
# o atestado. Vale só quando o número não aparece em mais nenhum lugar do trecho, e só na
# contagem inequívoca: "N (extenso) atestado(s)" ou "um atestado". "Vazão mínima de 50 l/s
# 1 CAT" pode ser contagem ou quantidade cortada, e fica como veio (revisão do d826541). O item
# não é marcado: marcado, sairia das regras de pontos contestáveis ("2 (dois) atestados" é
# número mínimo de atestados, `contestaveis.atestado_com_numero_minimo`).
_CONTAGEM_DE_ATESTADOS = re.compile(
    r"(?:\b\d+\s*\([a-z ]+\)|\b(?:um|uma|dois|duas|tres))\s*atestados?\b"
)


def _so_conta_atestados(achado: Achado) -> bool:
    """O número do atestado só tem lastro na contagem de atestados do trecho."""
    if achado.numero is None:
        return False
    plano = sem_acento(_colapsar(achado.trecho))
    sem_contagem = _CONTAGEM_DE_ATESTADOS.sub(" ", plano)
    return (
        sem_contagem != plano
        and _numero_tem_lastro(achado)
        and not _numero_tem_lastro(achado.model_copy(update={"trecho": sem_contagem}))
    )


def _valor_do_atestado_no_literal(achado: Achado) -> bool:
    """Número escrito na descrição do atestado ("DN150") precisa estar no trecho do edital."""
    return _numeros_do_valor_no_trecho(_REFERENCIA_AO_LOTE.sub(" ", achado.valor), achado.trecho)


def _negacao_contradiz(campo: str, valor: str, texto: _Texto, negacao: int, fim: int) -> bool:
    """O "não" antes do trecho inverte o sentido contra o `valor`? O primeiro verbo depois dele
    decide: "não ... permitida" é restritivo, "não ... exigida/vedada" é permissivo. ME/EPP não
    tem esse verbo: qualquer "não" antes derruba. Sem verbo reconhecido, o valor fica (com o
    "não" no trecho, quem lê vê a negação)."""
    if campo == "me_epp":
        return True
    for palavra in _palavras(texto.dobrado[negacao:fim])[1:]:
        if _VERBO_PERMISSIVO.match(palavra):
            return valor in _VALORES_PERMISSIVOS.get(campo, set())
        if _VERBO_RESTRITIVO.match(palavra):
            return valor in _VALORES_RESTRITIVOS.get(campo, set())
    return False


def _pagina_em(texto: str, posicao: int, pagina_inicial: int) -> int:
    pagina = pagina_inicial
    for marcador in _MARCADOR.finditer(texto):
        if marcador.start() > posicao:
            break
        pagina = int(marcador.group(1))
    return pagina


def sem_paginas(texto_trecho: str, pagina_inicial: int, excluidas: frozenset[int]) -> str:
    """O texto do trecho com as páginas `excluidas` vazias; os marcadores ficam, então a
    numeração das outras páginas não muda."""
    partes: list[str] = []
    pagina = pagina_inicial
    inicio = 0
    for marcador in _MARCADOR.finditer(texto_trecho):
        if pagina not in excluidas:
            partes.append(texto_trecho[inicio : marcador.start()])
        partes.append(marcador.group())
        pagina, inicio = int(marcador.group(1)), marcador.end()
    if pagina not in excluidas:
        partes.append(texto_trecho[inicio:])
    return "\n".join(partes)


# Atestado só é exigência de habilitação técnica. O modelo às vezes devolve como
# `atestado_tecnico` uma cláusula de execução com número ("cabos de aço ... mais de 5% de fios
# partidos", "serviços com mais de 50 funcionários", multa, aditivo, meta). O trecho sozinho
# nem sempre separa as duas coisas ("vala de 100 m" é física nas duas); a seção separa: o
# quadro de atestados vem logo depois de "atestado", "capacidade técnica", "qualificação
# técnica", "acervo técnico", "parcelas de maior relevância", "comprovação de aptidão"... Nos
# editais reais conferidos (auditoria de 2026-11-30) os atestados verdadeiros ficam a até
# 1.500 caracteres de uma dessas menções, e as cláusulas de execução, a mais de 3.000.
#
# O achado sem a menção NÃO é descartado: perde a quantidade e fica com `numero_sem_lastro`
# (a comparação dá `verificar`; os pontos contestáveis o ignoram). Descartar tiraria o item da
# comparação, e um atestado verdadeiro de seção com outro título viraria "apto" por omissão.
JANELA_DE_HABILITACAO = 3000
# Quadro de quantitativos por lote, com o título só no alto: os itens dos últimos lotes ficam
# além da janela. Com um cabeçalho de lote na janela, a busca do título vai mais longe.
JANELA_COM_LOTES = 4 * JANELA_DE_HABILITACAO
_CABECALHO_DE_LOTE = re.compile(r"\blote (?:n[o.º]* ?)?\d+\b")
# Linhas numeradas de um quadro ("Item 12.4 ...", "Item 03 - ..."): duas ou mais na janela
# curta. Com elas (ou com um cabeçalho de lote), o atestado sem linguagem nem na janela longa
# cai em marcado, não em descarte: quadro com mais de 20 mil caracteres (re-revisão 2, R2).
_ITEM_DE_QUADRO = re.compile(r"\bitem (?:n[o.º]* ?)?\d+(?:\.\d+)*\b")
# A sigla CAO (Certidão de Acervo Operacional). "Execu ção" cortado na quebra de página vira
# " cao " no dobrado: só vale entre parênteses, com pontos, ou seguida de emissão/registro.
_CAO = (
    r"\bc\.a\.o\b|\(cao\)"
    r"|\bcao\b(?=\s*(?:[-:(]|emitid|registrad|expedid|d[oe] crea|no crea|junto))"
)
# "Atestado de visita", atestado médico e o "Atestado de Execução dos Serviços" (ou "de
# Obras") que a contratante emite no fim do contrato não são habilitação técnica.
_HABILITACAO_TECNICA = re.compile(
    r"\batestad[oa]s?\b"
    r"(?! de (?:visita|vistoria|saude|execucao d[eao]s? (?:servicos|obras))\b| medic"
    r"| (?:da|pela) fiscalizacao)"
    # "Capacidade operacional" solta é ficha de produto ("Capacidade operacional: dosador com
    # carga máxima...", Turvo, 30/11/2026): só vale a técnico-operacional, ou a operacional
    # quando a frase fala de quem licita ou da comprovação.
    r"|\bcapacidade tecnic"
    r"|\bcapacidade operacional\b(?=[^.;]{0,80}"
    r"\b(?:licitante|proponente|empresa|concorrente|comprov|atestad))"
    r"|\bcapacitacao tecnic|\bqualificacao tecnic"
    r"|\bhabilitacao tecnic|\bacervo (?:tecnic|operacional)|\bcat\b|" + _CAO + r""
    r"|\bcomprovacao de aptidao|\baptidao (?:tecnic|para (?:o )?desempenho|para (?:a )?execucao)"
    r"|\bparcelas? de maior relevancia|\bquantitativos? minimos?\b|\bquadro de quantitativos\b"
    r"|\bexperiencia (?:anterior|previa|d[ao]s? (?:proponente|licitante|profissiona|empresa))"
)


def _janela(texto: _Texto, inicio: int, fim: int, tamanho: int, anterior: str) -> tuple[str, bool]:
    """Do começo da janela de `tamanho` caracteres antes do trecho até o fim dele, já dobrado.
    Quando a janela passa do começo do pedaço, completa com o fim de `anterior` (o texto que
    vem antes do pedaço, já dobrado: só contexto, nunca enviado ao modelo nem lastro). O
    segundo valor diz se a janela esbarrou no começo do texto disponível (do documento, ou do
    pedaço quando não há `anterior`)."""
    piso = inicio - tamanho
    if piso >= 0:
        return texto.dobrado[piso:fim], False
    falta = -piso
    antes = anterior[-falta:] if anterior else ""
    return f"{antes} {texto.dobrado[:fim]}", len(antes) < falta


def _em_habilitacao_tecnica(
    texto: _Texto, inicio: int, fim: int, anterior: str = ""
) -> bool | None:
    """Há menção de habilitação técnica no próprio trecho ou nos `JANELA_DE_HABILITACAO`
    caracteres antes dele (`JANELA_COM_LOTES` quando o trecho está num quadro por lotes)?
    A janela atravessa o começo do pedaço pelo texto `anterior`. `None`: não há, mas a janela
    esbarrou no começo do texto disponível, então não dá para dizer."""
    janela, no_comeco = _janela(texto, inicio, fim, JANELA_DE_HABILITACAO, anterior)
    if _HABILITACAO_TECNICA.search(janela):
        return True
    if _CABECALHO_DE_LOTE.search(janela):
        janela, no_comeco = _janela(texto, inicio, fim, JANELA_COM_LOTES, anterior)
        if _HABILITACAO_TECNICA.search(janela):
            return True
    return None if no_comeco else False


# Trava (rodada 2 do P3): o prompt sozinho não segurou o Nova Lite (evals de 2026-11-30, US$
# 0,05: "As ferramentas deverão ser apropriadas...", "30.13 Os serviços com mais de 50
# funcionários..." voltaram como atestado). Sem NENHUMA linguagem de comprovação de
# habilitação no trecho nem na janela anterior, o achado é descartado. O vocabulário é mais
# largo que o da guarda acima (`_HABILITACAO_TECNICA`, que só marca): comprovação de
# execução, serviço similar, técnico-operacional... Quem passa aqui e não lá fica marcado.
_COMPROVACAO_DE_HABILITACAO = re.compile(
    r"\batestad[oa]s?\b(?! de (?:visita|vistoria|saude)\b| medic)"
    r"|\bacervo\b|\bcat\b|" + _CAO + r"|\bcertidao de acervo|\baptidao\b"
    # "Experiência" solta é larga ("o encarregado deverá ter experiência em obras", re-revisão
    # N3): só a anterior, prévia, mínima, comprovada ou a da licitante.
    r"|\bexperiencia (?:anterior|previa|minima|comprovada|similar|compativel"
    r"|d[aoe]s? (?:licitante|proponente|empresa|profissiona|concorrente))"
    r"|\bcapacidade (?:tecnic|operacional|profissional)|\btecnico[- ](?:operacional|profissional)"
    r"|\b(?:qualificacao|capacitacao|habilitacao) tecnic"
    r"|\bmaior relevancia\b|\bquantitativos? minimos?\b|\bquadro de quantitativos\b"
    r"|\bcomprovacao minima\b|\bunidades?\W{1,5}quantidades? minimas?\b"
    r"|\bquantidades? minimas? (?:exigid|a (?:ser )?comprovad|comprovad)"
    r"|\b(?:ter|haver|tenha|tenham|ja) (?:executado|realizado|prestado|fornecido)"
    r"|\bja (?:prestou|executou|forneceu|realizou)\b"
    r"|\bdeclaracao\b[^.;]{0,60}?\b(?:executou|prestou|forneceu|realizou)\b"
    r"|\b(?:servicos?|obras?|fornecimentos?) (?:similares|semelhantes|compativeis|equivalentes)"
    r"|\bcaracteristicas (?:similares|semelhantes)"
    r"|\b(?:prova|certificado|comprovante) de (?:execucao|fornecimento|prestacao)\b"
    r"|\bcontratos (?:ja |anteriormente )?executados\b"
    # "que demonstre(m) a execução de": o subjuntivo é da habilitação; o "demonstrar" da
    # contratada (relatório) fica de fora.
    r"|\bdemonstrem?\b[^.;]{0,80}?\b(?:execu|forneci|prest)\w*"
    # "comprove que a empresa licitante forneceu", "comprovação de execução de ...": o verbo
    # sozinho é largo demais (recolhimento do FGTS, medição), e "comprovar a realização dos
    # ensaios" é da contratada (re-revisão N3).
    r"|\bcomprov\w*\b[^.;]{0,80}?\b(?:aptidao|capacidade|experiencia|execu\w*|execut\w*"
    r"|fornec\w*|desempenh\w*)"
)


def _vocabulario_do_atestado() -> re.Pattern[str]:
    """O vocabulário do atestado na tabela de pertinência (definida mais abaixo)."""
    return PERTINENCIA["atestado_tecnico"].vocabulario


def _com_linguagem_de_habilitacao(texto: _Texto, inicio: int, fim: int, anterior: str = "") -> bool:
    """Há linguagem de comprovação de habilitação no trecho ou na janela antes dele (a mesma
    da guarda de seção, mais longa em quadro por lotes)? A janela atravessa o começo do
    pedaço pelo texto `anterior` (re-revisão B1: o item de um quadro por lotes da segunda
    página do pedaço em diante não está em nenhum outro pedaço, e o título ficou no
    anterior). Sem `anterior` (começo do documento, ou texto curto), conta o que houver."""
    janela, _ = _janela(texto, inicio, fim, JANELA_DE_HABILITACAO, anterior)
    if _vocabulario_do_atestado().search(janela):
        return True
    if _CABECALHO_DE_LOTE.search(janela):
        janela, _ = _janela(texto, inicio, fim, JANELA_COM_LOTES, anterior)
        return bool(_vocabulario_do_atestado().search(janela))
    return False


# Gradação da trava (rodada 4, re-revisão N2): sem linguagem de habilitação na janela curta,
# mas com ela até `JANELA_LONGA` caracteres para trás (o quadro longo sem cabeçalho de lote,
# com o título só no alto), o atestado fica marcado, como a guarda da P2 fazia (sem
# quantidade, `verificar`). Só sem linguagem nenhuma também na janela longa ele é descartado.
# Nenhum caminho fica pior que a P2.
JANELA_LONGA = 20000


def _em_quadro(texto: _Texto, inicio: int, fim: int, anterior: str = "") -> bool:
    janela, _ = _janela(texto, inicio, fim, JANELA_DE_HABILITACAO, anterior)
    return bool(_CABECALHO_DE_LOTE.search(janela)) or len(_ITEM_DE_QUADRO.findall(janela)) >= 2


def _linguagem_na_janela_longa(texto: _Texto, inicio: int, fim: int, anterior: str = "") -> bool:
    janela, _ = _janela(texto, inicio, fim, JANELA_LONGA, anterior)
    return bool(_vocabulario_do_atestado().search(janela))


# Pertinência: o trecho (ou a janela antes dele) fala do campo? Um lugar só, campo a campo,
# com o vocabulário mínimo e a janela. O modelo devolve cláusula de outro assunto com o campo
# errado (medição de pressão como pagamento, cláusula de execução como atestado, "suspensão
# do abastecimento" como penalidade); sem o vocabulário do campo, o achado é descartado
# (`fora_do_campo`, com o campo no log). O vocabulário é o mínimo que todo trecho verdadeiro
# do campo tem: o lastro de cada valor (`_dado_tem_lastro`, `_LASTRO_POR_VALOR`) continua
# depois, mais estrito. Calibrado nos 12 gabaritos e nas respostas gravadas dos evals
# (relatório da frente "travas genéricas", 30/11/2026).
#
# `janela`: quantos caracteres antes do trecho também valem (o título "DA GARANTIA" acima de
# "5% do valor do contrato"). Zero onde a vizinhança engana: pagamento, penalidade, reajuste e
# BDI ficam ao lado uns dos outros nas cláusulas do contrato, e a medição de pressão do SeMAE
# fica a poucas linhas de "pagamento". As janelas atravessam o começo do pedaço pelo texto
# anterior (`Trecho.antes`), como a do atestado. `compacto`: confere também sem espaços nem
# hífens ("con sórcio" do pypdf). O atestado usa a mesma entrada, com a gradação própria
# (janela com lotes, janela longa e quadro: `_com_linguagem_de_habilitacao`).
@dataclass(frozen=True)
class Pertinencia:
    vocabulario: re.Pattern[str]
    janela: int = 0
    compacto: bool = False
    # O que, no próprio trecho, diz que ele é de outro assunto mesmo com o vocabulário.
    excecao: re.Pattern[str] | None = None


# Campos que decidem o veredito: sem o vocabulário, o achado fica marcado (sem número, em
# dúvida, `verificar`), não é descartado. Consórcio e subcontratação ficam de fora: o
# vocabulário deles é a própria palavra, sem a qual o trecho não pode ser a regra (OE-345/26,
# "a subcontratação não será permitida" lida como vedação de consórcio). O atestado tem a
# gradação própria.
CAMPOS_MARCADOS_FORA_DO_CAMPO = frozenset(
    {
        "capital_social_minimo",
        "patrimonio_liquido_minimo",
        "garantia_proposta",
        "garantia_contratual",
        "visita_tecnica",
        "me_epp",
        "documento_habilitacao",
    }
)
_VOCABULARIO_DE_GARANTIA = re.compile(
    r"garantia|cauca|seguro|fianca|titulos? da divida|apolice|\bart\.? ?96\b|modalidades"
    r"|recolhimento|\bquantia\b"
)
_JANELA_CURTA = 400
PERTINENCIA: dict[str, Pertinencia] = {
    "atestado_tecnico": Pertinencia(_COMPROVACAO_DE_HABILITACAO, JANELA_DE_HABILITACAO),
    "capital_social_minimo": Pertinencia(
        re.compile(r"\bcapita(?:l|is)\b|integraliz"), _JANELA_CURTA
    ),
    "patrimonio_liquido_minimo": Pertinencia(re.compile(r"patrimonio|\bp\.? ?l\b"), _JANELA_CURTA),
    "garantia_proposta": Pertinencia(_VOCABULARIO_DE_GARANTIA, _JANELA_CURTA),
    "garantia_contratual": Pertinencia(_VOCABULARIO_DE_GARANTIA, _JANELA_CURTA),
    "prazo_execucao": Pertinencia(
        re.compile(
            r"prazo|execu|entreg|conclu|cronograma|duracao|vigencia|fornec|realiza|ordem de servico"
            r"|periodo d[aeo] (?:obra|projeto|servico|contrato)"
        ),
        _JANELA_CURTA,
    ),
    "visita_tecnica": Pertinencia(
        re.compile(
            r"visita|vistoria|conhecimento d[aeo]s? (?:local|locais|condicoes)"
            r"|(?:avaliacao|inspecao) previa do local|percorr|reconhecimento"
            r"|conhecimento d[aeo]s? objeto|pleno conhecimento"
        ),
        _JANELA_CURTA,
    ),
    "consorcio": Pertinencia(re.compile(r"consorci"), compacto=True),
    "me_epp": Pertinencia(
        re.compile(
            r"\bme\b|\bepp?\b|\bmei\b|microempre|pequeno porte|\b123/(?:20)?06\b"
            r"|(?:complementar|\blc)\W*(?:no?\W*)?123\b"
            r"|tratamento (?:diferenciado|favorecido)|cota|exclusiv|ampla (?:participacao"
            r"|concorrencia)|participacao ampla"
        ),
        _JANELA_CURTA,
    ),
    "documento_habilitacao": Pertinencia(
        re.compile(
            r"certid|certificad|\bprova\b|comprova|declarac|balanc|demonstrac|registr|inscric"
            r"|contrato social|estatut|ato constitutivo|regularidade|habilita|\bcrf\b|\bcndt\b"
            r"|faturamento|rentabilidade|alvara|\bcnpj\b|cadastr|\bsicaf\b|document|falenc"
            r"|fgts|trabalhist|tribut|fiscal|fazenda|receita|menor|cedula|\bcpf\b|\brg\b"
            r"|procurac|empresari|sociedade|junta comercial|conselho|crea\b|indice|liquidez"
            r"|fundo de garantia|xxxiii|licenc|ambiental|outorga|atestad|vistoria|visita"
        ),
        _JANELA_CURTA,
    ),
    "valor_estimado": Pertinencia(
        re.compile(r"valor|orcament|preco|r\$|sigil|estimad|montante|import|custo|dotac"),
        _JANELA_CURTA,
    ),
    # O nome do município no trecho já é exigido (`_dado_tem_lastro`).
    "subcontratacao": Pertinencia(re.compile(r"subcontrat"), compacto=True),
    "qualificacao_pessoal": Pertinencia(
        re.compile(
            r"profission|responsav|tecnic|\bcrea\b|\bcau\b|conselho|engenh|arquitet|certifica"
            r"|abendi|vincul|quadro permanente|empregad|\bsocio|contrato de prestacao|carteira"
            r"|\bctps\b|registr|equipe|pessoal|habilitad"
        ),
        _JANELA_CURTA,
    ),
    "indice_contabil": Pertinencia(
        re.compile(
            r"liquidez|solvencia|endividamento|indice|\bi?(?:lg|lc|sg|eg|ge|iet)\b|ativo"
            r"|passivo|balanc|contab"
        ),
        _JANELA_CURTA,
    ),
    "pagamento": Pertinencia(
        re.compile(f"{_VOCABULARIO_DE_PAGAMENTO.pattern}|{_MEDICAO_DOS_SERVICOS.pattern}")
    ),
    # "Suspensão" e "impedimento" soltos são da operação no saneamento ("suspensão do
    # abastecimento", "impedimento de acesso ao local"): só a sanção de licitar ou contratar.
    # Com janela: as alíneas da multa ("a) de 0,5% ao dia, para atraso de até 15 dias") não
    # repetem a palavra. A atualização do valor pago com atraso pela Administração não é
    # penalidade da contratada.
    "penalidade": Pertinencia(
        re.compile(
            r"multa|rescis|rescin|penalidade|sanc|advertencia|glosa|inidon|morator"
            r"|compensatori|inexecu|infrac|descumpri|fraud|declaracao falsa"
            r"|(?:impedimento|suspensao)(?: temporaria)?(?: d[eo] direito)? de (?:licitar"
            r"|contratar|participa)|suspensao temporaria"
        ),
        300,
        excecao=re.compile(
            r"atualiza\w* monetari|correcao pel[oa]|compensacao financeira"
            r"|atraso (?:no|do) pagamento|atraso pel[oa] (?:contratante|administracao|municipio)"
        ),
    ),
    "mobilizacao": Pertinencia(
        re.compile(
            r"mobiliza|inici|ordem de servico|equipe|equipament|veicul|caminh|maquin|pessoal"
            r"|profission|mao de obra|frota|dispo|motociclet|utilitario|\bcarros?\b|empregad"
        ),
        _JANELA_CURTA,
    ),
    "exigencia_operacional": Pertinencia(
        re.compile(
            r"aplicativo|\bapp\b|software|sistema|plataforma|\bgps\b|rastre|georref|geolocal"
            r"|relatorio|\bsla\b|nivel de servico|acordo de nivel|atendiment|produtividade"
            r"|\bmeta|\bkm\b|quilomet|tempo de resposta|prazo de (?:atendimento|resposta|reparo)"
        ),
        _JANELA_CURTA,
    ),
    # "IPCA ... após a ocorrência da anualidade" é reajuste; "atraso no pagamento acarretará a
    # correção pelo IPCA" não (fica sem vocabulário, e é descartado).
    "reajuste": Pertinencia(re.compile(r"reajust|repactua|anualidade|interregno")),
    "criterio_julgamento": Pertinencia(
        re.compile(r"julgament|criterio|menor|maior|melhor|desconto|tecnica e preco"),
        _JANELA_CURTA,
    ),
    "modo_disputa": Pertinencia(re.compile(r"disputa|abert|fechad|lance"), _JANELA_CURTA),
    "prazo_processo": Pertinencia(
        re.compile(
            r"impugn|esclarec|sessao|abertura|disputa|lance|visita|vistoria|prazo|\bdata\b"
            r"|horario|propostas"
        ),
        _JANELA_CURTA,
    ),
    "bdi_referencia": Pertinencia(re.compile(r"\bbdi\b|bonificacao e despesas indiretas")),
}


def _pertinente(campo: str, texto: _Texto, inicio: int, fim: int, anterior: str = "") -> bool:
    """O trecho [inicio, fim) (ou a janela da tabela antes dele) tem o vocabulário do campo?
    Campo fora da tabela passa."""
    regra = PERTINENCIA.get(campo)
    if regra is None:
        return True
    if regra.janela:
        alvo, _ = _janela(texto, inicio, fim, regra.janela, anterior)
    else:
        alvo = texto.dobrado[inicio:fim]
    trecho = texto.dobrado[inicio:fim]
    if regra.excecao is not None and regra.excecao.search(trecho):
        # A exceção não vence o vocabulário escrito no próprio trecho ("multa de 0,5% por dia
        # em caso de atraso no pagamento dos salários", revisão I3).
        return bool(regra.vocabulario.search(trecho))
    if regra.vocabulario.search(alvo):
        return True
    return regra.compacto and bool(regra.vocabulario.search(re.sub(r"[-\s]", "", alvo)))


# Lastro do valor antes do trecho. O modelo cita só a parte da frase com o número: "devendo
# protocolar o pedido até 3 (três) dias úteis antes da data da abertura" (pncp 000076, 11.1),
# com "impugnar" no começo da frase; "até o 3º (terceiro) dia útil que anteceder a data de"
# (Pains/MG, 4.1), com "impugnar" e "esclarecimentos" antes do e-mail. E o limite dos índices
# fica longe do nome: "resultado IGUAL OU MAIOR A 1,00 (UM), nos índices acima referidos"
# (pncp 000017, 16.6.3.1), com LC, LG e SG nas fórmulas da página anterior. Sem isso o achado
# certo saía como `dado_sem_lastro` (bateria de armadilhas, Sonnet e Haiku 5.5, 30/11/2026).
# Prazo: vale o começo da mesma frase (só ponto, ponto e vírgula, "!" ou "?" a cortam; o "e-
# mail:" não), salvo se ele fala da resposta do órgão ("A resposta à impugnação ... no prazo de
# até 3 dias úteis" é prazo da Administração, não do licitante). Índice: só com remissão no
# trecho ("acima", "referidos"), e o nome do índice nos `JANELA_DOS_INDICES` caracteres antes.
#
# Revisão do d826541: a quebra de linha antes de um rótulo ou de um item também corta a frase
# (no cronograma "Impugnações e esclarecimentos: até 25/01/2027\nRecebimento das propostas: até
# 28/01/2027", a linha de cima não dá lastro à de baixo). Corta a linha que começa com número
# de item ("9.1.", "4.1.Qualquer", "16.6.3.1 -"), alínea ("a)") ou marcador ("•", "-"); e a que
# começa com maiúscula, salvo quando a linha de cima (a última não vazia) termina em minúscula
# ou vírgula (a quebra do pypdf no meio da frase: "na aplicação da \nLei nº 14.133", "enviados
# à \nPregoeira") ou é título em caixa alta ("DATA DA SESSÃO PÚBLICA \nDia 04/12/2026"). Linha
# que começa com minúscula ou número solto ("na \naplicação", "nº \n14.133, de 2021") não
# corta. Na dúvida corta, e o achado cai como antes. A manifestação, apreciação ou análise do
# órgão também é resposta. Remissão que já nomeia índices ("Os índices LG, LC e SG acima
# referidos") só dá lastro a eles.
JANELA_DOS_INDICES = 600
_CORTE_DE_FRASE = re.compile(r"[.;!?]\s")
_QUEBRA = re.compile(r"\n[ \t]*")
_INICIO_DE_ITEM = re.compile(
    r"(?:\d+(?:\.\d+)*[.)]|\d+(?:\.\d+)+|\d+\s*[-–])\s*[A-Za-zÀ-ÿ]|[a-z]\)|[•\-–—*▪]\s"
)
_FIM_DE_LINHA_QUEBRADA = re.compile(r"[a-zà-ÿ,]\s*$")
_RESPOSTA_DO_ORGAO = re.compile(
    r"respost|respond|\bdecid|\bdecisao|julgad|julgament|manifest|aprecia|analis|examin"
)
_REMISSAO = re.compile(r"\bacima\b|\bsupra\b|\bretro\b|\banteriormente\b|referid|mencionad|\bcitad")


def _quebra_corta(original: str, quebra: re.Match[str]) -> bool:
    """A quebra de linha `quebra` começa outra frase (item, alínea, rótulo)?"""
    if _INICIO_DE_ITEM.match(original, quebra.end()):
        return True
    seguinte = original[quebra.end() : quebra.end() + 1]
    if not (seguinte.isalpha() and seguinte.isupper()):
        return False
    antes = original[max(0, quebra.start() - 1000) : quebra.start()]
    linhas = [linha for linha in antes.split("\n") if linha.strip()]
    if not linhas:
        return True
    de_cima = linhas[-1]
    titulo = any(c.isalpha() for c in de_cima) and not any(c.islower() for c in de_cima)
    return not (titulo or _FIM_DE_LINHA_QUEBRADA.search(de_cima))


def _comeco_da_linha(texto: _Texto, inicio: int, piso: int) -> int:
    """Posição dobrada logo depois da última quebra de linha que corta a frase entre `piso` e
    `inicio`; `piso` se não houver."""
    if inicio <= 0:
        return piso
    fim_original = texto.indices[inicio]
    piso_original = texto.indices[max(0, piso)]
    quebras = [
        q
        for q in _QUEBRA.finditer(texto.original, piso_original, fim_original)
        if _quebra_corta(texto.original, q)
    ]
    if not quebras:
        return piso
    return max(piso, bisect.bisect_left(texto.indices, quebras[-1].end()))


def _lastro_antes_do_trecho(achado: Achado, texto: _Texto, inicio: int, anterior: str) -> bool:
    """O valor do prazo do processo ou do índice contábil tem lastro logo antes do trecho."""
    trecho = sem_acento(_colapsar(achado.trecho))
    valor = _categoria(achado.valor)
    if achado.campo == "prazo_processo":
        linha = _comeco_da_linha(texto, inicio, inicio - _JANELA_CURTA)
        if linha > inicio - _JANELA_CURTA:
            antes = texto.dobrado[linha:inicio]
        else:
            antes, _ = _janela(texto, inicio, inicio, _JANELA_CURTA, anterior)
        cortes = list(_CORTE_DE_FRASE.finditer(antes))
        comeco = antes[cortes[-1].end() :] if cortes else antes
        if _RESPOSTA_DO_ORGAO.search(comeco):
            return False
        return _campo_novo_tem_lastro(achado.campo, valor, f"{comeco} {trecho}")
    if achado.campo == "indice_contabil" and _REMISSAO.search(trecho):
        if any(mencao.search(trecho) for mencao in _MENCAO_DO_INDICE.values()):
            return False  # o próprio trecho nomeia os índices: o nome deste teria de estar nele
        antes, _ = _janela(texto, inicio, inicio, JANELA_DOS_INDICES, anterior)
        return _campo_novo_tem_lastro(achado.campo, valor, f"{antes} {trecho}")
    return False


# Atestado citado com uma palavra trocada no fim ("item(ns) oferecido(s)" por "ofertado(s)",
# rodada 5 do P3, 11040912-000017): o quase literal só aceita erro de digitação da mesma
# palavra, e o achado inteiro sumia, e com ele o item da comparação ("apto" por omissão).
# Para o atestado, vale a frase inicial mais longa que ancora exata: o achado fica com o
# trecho do edital e sem lastro (a quantidade só fica se estiver nesse prefixo; sempre
# `verificar`).
_FRASES_DO_CITADO = re.compile(r"(?<=[.;:])\s+")
PREFIXO_MINIMO = 2 * MINIMO_TRECHO
# O prefixo precisa ser a maior parte do citado: um pedaço curto do começo pode ser o fim do
# item anterior ("perdas reais em Sistemas de Abastecimento de Água; E • Execução de ...").
FRACAO_MINIMA_DO_PREFIXO = 0.6


def _prefixo_que_ancora(citado: str, texto: _Texto) -> tuple[int, int] | None:
    frases = _FRASES_DO_CITADO.split(citado)
    for k in range(len(frases) - 1, 0, -1):
        prefixo = " ".join(frases[:k]).rstrip(".;:, ")
        if len(prefixo) < max(PREFIXO_MINIMO, FRACAO_MINIMA_DO_PREFIXO * len(citado)):
            return None
        inicio = _achar(texto.dobrado, prefixo)
        if inicio >= 0:
            return texto.palavras_inteiras(inicio, inicio + len(prefixo))
    return None


def _descartar(motivo: str, campo: str) -> None:
    logger.info("achado_descartado", extra={"motivo": motivo, "campo": campo})


def ancorar(
    achados: list[Achado], texto_trecho: str, pagina_inicial: int, anterior: str = ""
) -> tuple[list[AchadoAncorado], int]:
    """Mantém só os achados cujo trecho existe no texto enviado; a página sai da posição.

    A comparação ignora acento, maiúsculas, espaços e hifenização; sem encaixe exato, fora dos
    campos categóricos, vale o quase literal (`_ancorar_aproximado`, só erro de digitação da
    mesma palavra), e o achado fica com o trecho do edital. O trecho pode atravessar a quebra
    de página (o marcador não conta); a página é a do começo dele. Trecho dentro de "onde se
    lê ... leia-se" (o texto que a errata substituiu) é descartado, só quando o fecho está
    escrito adiante (`_substituido`). Garantia de
    proposta cujo
    trecho fala da garantia do contrato vira `garantia_contratual`; consórcio "vedado" tirado de
    regra para consorciadas é descartado, e sem frase de vedação fica com `duvida`. Trecho com
    menos de `MINIMO_TRECHO` caracteres é descartado (ancoraria em qualquer lugar). Nos campos
    categóricos, um "não" até
    3 palavras antes do trecho, na mesma oração, entra no trecho; se ele inverte o sentido
    contra o valor (`_negacao_contradiz`), o achado é descartado. Atestado sem nenhuma
    linguagem de comprovação de habilitação no trecho nem na janela anterior
    (`_com_linguagem_de_habilitacao`) é descartado se ela também falta na janela longa
    (`JANELA_LONGA`); se só a longa a tem, fica marcado, sem quantidade. As janelas atravessam
    o começo do pedaço pelo texto `anterior` (só contexto). Atestado com ela, mas sem título de
    habilitação técnica no trecho nem na janela anterior (`_em_habilitacao_tecnica`), parece
    cláusula de execução classificada errado: fica, sem quantidade e marcado
    (`fora_da_habilitacao`), para a comparação dar `verificar`. Nos campos numéricos, número
    que não está escrito no trecho vira nulo (a comparação dá `verificar`). A página é a do
    último marcador `[[pagina N]]` antes do trecho (ou `pagina_inicial`), nunca a que o modelo
    disser.
    Município que não está escrito no trecho e orçamento "sigiloso" sem a palavra no trecho
    são descartados.
    """
    texto = _colapsar(texto_trecho)
    dobrado: _Texto | None = None  # só quando preciso: o caminho exato é o comum
    # O texto antes do pedaço, dobrado: só para a janela das guardas do atestado.
    contexto = _dobrar(_MARCADOR.sub(" ", anterior))[0] if anterior else ""
    ancorados: list[AchadoAncorado] = []
    descartados = 0
    for achado in achados:
        trecho = _colapsar(achado.trecho)
        if len(trecho) < MINIMO_TRECHO:
            descartados += 1
            _descartar("trecho_curto", achado.campo)
            continue
        dobrado = dobrado or _Texto.de(texto_trecho)
        citado = _dobrar(achado.trecho)[0]
        sem_lastro = False
        # Encaixe exato depois de dobrar (acento, caixa, espaços, hifenização do pypdf). O ponto
        # que o modelo põe ao cortar a frase ("...vistoriar o local.") não conta.
        # Por último, sem o hífen entre letras: "aplica-se" (guardado por `sem_hifenizacao`) ou
        # "executa- dos" (a quebra que o modelo copiou como espaço) de "aplica-" e "executa-"
        # no fim da linha, que o dobrado do edital junta em "aplicase" e "executados".
        cortado = citado.rstrip(".;:, ")
        candidatos = [citado]
        if cortado != citado and len(cortado) >= MINIMO_TRECHO:
            candidatos.append(cortado)
        candidatos += [
            _HIFEN_ENTRE_LETRAS.sub("", c) for c in candidatos if _HIFEN_ENTRE_LETRAS.search(c)
        ]
        inicio = -1
        for candidato in candidatos:
            inicio = _achar(dobrado.dobrado, candidato)
            if inicio >= 0:
                citado = candidato
                break
        else:
            # Como antes: o prefixo do atestado parte do citado sem o ponto final.
            citado = cortado if cortado in candidatos else citado
        if inicio >= 0:
            fim = inicio + len(citado)
            inteiro = dobrado.palavras_inteiras(inicio, fim)
            if (
                inteiro != (inicio, fim)
                or texto.find(trecho) < 0
                or dobrado.tem_hifenizacao(*inteiro)
            ):
                # "xecução de rede..." citado de "Execução de rede...", ou sem acento: guarda o
                # trecho do edital, com a palavra inteira. Com hífen de fim de linha, o do
                # edital sem ele ("efe- tuar" vira "efetuar").
                inicio, fim = inteiro
                achado = achado.model_copy(update={"trecho": dobrado.literal(inicio, fim)})
        elif achado.campo in _SO_ENCAIXE_EXATO:
            descartados += 1
            _descartar("trecho_sem_lastro", achado.campo)
            continue
        else:
            encaixe = _ancorar_aproximado(achado.trecho, dobrado)
            prefixo = (
                _prefixo_que_ancora(citado, dobrado)
                if encaixe is None and achado.campo == "atestado_tecnico"
                else None
            )
            if prefixo is not None:
                encaixe = (*prefixo, True)
                logger.info("atestado_ancorado_pelo_prefixo", extra={"campo": achado.campo})
            if encaixe is None:
                descartados += 1
                _descartar("trecho_sem_lastro", achado.campo)
                continue
            inicio, fim, sem_lastro = encaixe
            achado = achado.model_copy(update={"trecho": dobrado.literal(inicio, fim)})
            logger.info("trecho_quase_literal", extra={"campo": achado.campo})
        if _substituido(dobrado.dobrado, inicio, fim - inicio):
            # "Onde se lê: ... leia-se: ..." de comunicado ou errata: o texto antigo não é
            # exigência. Só com o fecho escrito logo adiante.
            descartados += 1
            _descartar("texto_substituido", achado.campo)
            continue
        if achado.campo == "garantia_proposta" and garantia_e_do_contrato(achado.trecho):
            # OE-306/26: a garantia de execução do contrato (5%) vinha como garantia de proposta.
            achado = achado.model_copy(update={"campo": "garantia_contratual"})
            logger.info("garantia_reclassificada", extra={"campo": "garantia_contratual"})
        if achado.campo == "atestado_tecnico" and not _valor_do_atestado_no_literal(achado):
            # "DN1500" na descrição e "DN150" no edital: fica, sem número, para conferir.
            sem_lastro = True
        if achado.campo in _PRECEDENCIA:
            negacao = _negacao_antes(dobrado, inicio)
            if negacao is not None:
                valor = _categoria(achado.valor)
                if _negacao_contradiz(achado.campo, valor, dobrado, negacao, fim):
                    descartados += 1
                    _descartar("negacao_fora_do_trecho", achado.campo)
                    continue
                inicio = negacao
                achado = achado.model_copy(update={"trecho": dobrado.literal(inicio, fim)})
        fora_marcado = False
        if achado.campo != "atestado_tecnico" and not _pertinente(
            achado.campo, dobrado, inicio, fim, contexto
        ):
            if achado.campo not in CAMPOS_MARCADOS_FORA_DO_CAMPO:
                descartados += 1
                _descartar("fora_do_campo", achado.campo)
                continue
            # Campo que decide o veredito: descartar tiraria o item da comparação (e daria
            # "apto" por omissão). Fica sem número e em dúvida: a comparação dá `verificar`.
            fora_marcado = sem_lastro = True
            logger.info("fora_do_campo_marcado", extra={"campo": achado.campo})
        if not _dado_tem_lastro(achado) and not _lastro_antes_do_trecho(
            achado, dobrado, inicio, contexto
        ):
            descartados += 1
            _descartar("dado_sem_lastro", achado.campo)
            continue
        fora_da_habilitacao = False
        so_na_janela_longa = False
        if achado.campo == "atestado_tecnico" and not _com_linguagem_de_habilitacao(
            dobrado, inicio, fim, contexto
        ):
            if not _linguagem_na_janela_longa(dobrado, inicio, fim, contexto) and not _em_quadro(
                dobrado, inicio, fim, contexto
            ):
                descartados += 1
                _descartar("fora_do_campo", achado.campo)
                continue
            so_na_janela_longa = True
        if achado.campo == "atestado_tecnico":
            na_habilitacao = _em_habilitacao_tecnica(dobrado, inicio, fim, contexto)
            if so_na_janela_longa:
                # Linguagem de habilitação só longe (quadro longo, título no alto): fica,
                # marcado, como a P2 fazia; nunca com a quantidade.
                fora_da_habilitacao = sem_lastro = True
                logger.info("atestado_so_na_janela_longa", extra={"campo": achado.campo})
            elif na_habilitacao is False:
                # Não descarta: sem quantidade e marcado, o item continua na comparação.
                fora_da_habilitacao = sem_lastro = True
                logger.info("atestado_fora_da_habilitacao", extra={"campo": achado.campo})
            elif na_habilitacao is None:
                # Começo do pedaço: sem como conferir a seção, o achado fica (as regras de
                # pontos contestáveis ainda conferem o vocabulário e a unidade do trecho).
                logger.info("atestado_sem_janela_de_habilitacao", extra={"campo": achado.campo})
        duvida = fora_marcado
        if achado.campo == "consorcio":
            # O modelo pode citar só "isoladamente ou em consórcio": vale a frase do edital.
            comeco, termino = _frase(dobrado.dobrado, inicio, fim)
            frase = dobrado.dobrado[min(comeco, inicio) : max(termino, fim)]
            if consorcio_so_do_autor_do_projeto(frase):
                descartados += 1
                _descartar("consorcio_do_autor_do_projeto", achado.campo)
                continue
            if _categoria(achado.valor) == "permitido" and consorcio_so_hipotetico(frase):
                descartados += 1
                _descartar("consorcio_hipotetico", achado.campo)
                continue
        if achado.campo == "consorcio" and _categoria(achado.valor) == "vedado":
            classe = classe_da_vedacao_de_consorcio(achado.trecho)
            if classe == "consorciada":
                descartados += 1
                _descartar("regra_de_consorciada", achado.campo)
                continue
            duvida = duvida or classe == "duvida"
            comeco, termino = _frase(dobrado.dobrado, inicio, fim)
            depois = _JUSTIFICATIVA_DA_VEDACAO.search(dobrado.dobrado, fim, termino)
            antes = _JUSTIFICATIVA_DA_VEDACAO.search(dobrado.dobrado, comeco, inicio)
            if depois or antes:
                inicio = comeco if antes else inicio
                fim = termino if depois else fim
                while inicio < fim and dobrado.dobrado[inicio] == " ":
                    inicio += 1
                achado = achado.model_copy(update={"trecho": dobrado.literal(inicio, fim)})
                logger.info("consorcio_com_justificativa_na_frase", extra={"campo": achado.campo})
        if achado.campo == "atestado_tecnico" and _so_conta_atestados(achado):
            # "01 (um) atestado": o atestado não tem quantidade escrita (não é "sem lastro").
            logger.info("quantidade_de_atestados", extra={"campo": achado.campo})
            achado = achado.model_copy(update={"numero": None})
        if achado.campo in CAMPOS_NUMERICOS and achado.numero is not None:
            sem_lastro = sem_lastro or not _numero_tem_lastro(achado)
        if sem_lastro:
            logger.info("numero_sem_lastro", extra={"campo": achado.campo})
            achado = achado.model_copy(update={"numero": None})
        pagina = _pagina_em(texto_trecho, dobrado.indices[inicio], pagina_inicial)
        ancorados.append(
            AchadoAncorado(
                achado,
                pagina,
                numero_sem_lastro=sem_lastro,
                duvida=duvida,
                fora_da_habilitacao=fora_da_habilitacao,
            )
        )
    return ancorados, descartados


_UNIDADES: dict[str, tuple[str, Decimal]] = {
    "m": ("km", Decimal("0.001")),
    "metro": ("km", Decimal("0.001")),
    "metros": ("km", Decimal("0.001")),
    "metros lineares": ("km", Decimal("0.001")),
    "km": ("km", Decimal("1")),
    "quilometro": ("km", Decimal("1")),
    "quilometros": ("km", Decimal("1")),
    "un": ("un", Decimal("1")),
    "und": ("un", Decimal("1")),
    "unidade": ("un", Decimal("1")),
    "unidades": ("un", Decimal("1")),
    "hidrometro": ("un", Decimal("1")),
    "hidrometros": ("un", Decimal("1")),
    "leitura": ("leitura", Decimal("1")),
    "leituras": ("leitura", Decimal("1")),
    "ligacao": ("ligacao", Decimal("1")),
    "ligacoes": ("ligacao", Decimal("1")),
}


def normalizar_unidade(unidade: str) -> tuple[str, Decimal]:
    """Unidade canônica e o fator que converte a quantidade para ela."""
    chave = _ESPACOS.sub(" ", sem_acento(unidade)).rstrip(".")
    return _UNIDADES.get(chave, (chave, Decimal("1")))


# Metro que não é extensão: "barragem de nível: mínimo de 2,90 m de altura" (pncp 000039,
# 14.9.2), profundidade de poço, diâmetro de travessia. Só extensão (rede, adutora, linha) vira
# km; o resto fica em metros, e "0,0029 km" de altura não aparece na tela nem no CSV. A
# palavra vem logo depois da unidade, no máximo com "de" no meio ("2,90 m de altura"), ou
# antes do número, sem outro número nem "extensão", "comprimento" ou "rede" no meio. Diâmetro
# citado ao lado da extensão ("2.500 metros de qualquer diâmetro", "1.200 m com diâmetro
# mínimo de 150 mm", "diâmetro variável extensão de 1.500 m") não faz dela medida. Na dúvida,
# converte.
_MEDIDA_SEM_EXTENSAO = r"(?:altura|profundidade|diametro|largura|espessura|desnivel)"
_MEDIDA_DEPOIS = re.compile(
    rf"^\s*(?:m|metros?|mts?)\b\.?\s*(?:de |da |do )?{_MEDIDA_SEM_EXTENSAO}\b"
)
_MEDIDA_ANTES = re.compile(
    rf"\b{_MEDIDA_SEM_EXTENSAO}\b(?:(?!extensao|comprimento|rede)[^,;.\d]){{0,30}}$"
)


def _metro_sem_extensao(numero: Decimal | None, trecho: str) -> bool:
    """O número em metros do trecho é altura, profundidade, diâmetro (não extensão)."""
    if numero is None:
        return False
    plano = sem_acento(_colapsar(trecho))
    for casamento in _NUMERO_NO_TEXTO.finditer(plano):
        if numero not in _leituras(casamento.group(1)):
            continue
        depois = plano[casamento.end() : casamento.end() + 40]
        antes = plano[max(0, casamento.start() - 40) : casamento.start()]
        if _MEDIDA_DEPOIS.search(depois) or _MEDIDA_ANTES.search(antes):
            return True
    return False


def _decimal(numero: float | None) -> Decimal | None:
    return None if numero is None else Decimal(str(numero))


def _texto_numero(numero: Decimal) -> str:
    return f"{numero.normalize():f}"


def _categoria(valor: str) -> str:
    return re.sub(r"[\s-]+", "_", sem_acento(valor))


# Ordem de precedência: o primeiro é o mais restritivo.
_PRECEDENCIA: dict[str, tuple[str, ...]] = {
    "visita_tecnica": ("obrigatoria", "facultativa", "nao_exigida"),
    "consorcio": ("vedado", "permitido"),
    "me_epp": ("exclusiva", "cota", "ampla"),
    "subcontratacao": ("vedada", "parcial", "permitida"),
}


def _prazo_em_dias(numero: Decimal, unidade: str) -> Decimal | None:
    u = sem_acento(unidade)
    if u == "" or u.startswith("dia"):
        return numero
    if u.startswith("mes"):
        return numero * 30
    if u.startswith("ano"):
        return numero * 365
    return None


def _juntar_valores(candidatos: list[ValorEvidencia]) -> ValorEvidencia | None:
    """Fica com o maior número (o mais restritivo); números diferentes marcam conflito. Um
    candidato cujo número não conferiu com o edital (`numero_sem_lastro`) também marca
    conflito: o valor dele é desconhecido e pode ser o maior (a comparação dá `verificar`)."""
    if not candidatos:
        return None
    com_numero = [c for c in candidatos if c.numero is not None]
    if not com_numero:
        sem_lastro = [c for c in candidatos if c.numero_sem_lastro]
        return (sem_lastro or candidatos)[0]
    distintos = {c.numero for c in com_numero}
    maior = max(com_numero, key=lambda c: c.numero or Decimal(0))
    duvida = any(c.numero_sem_lastro for c in candidatos)
    if len(distintos) > 1 or duvida:
        # Candidato sem número e sem marca de lastro não diz valor nenhum: fica de fora.
        com_valor = [c for c in candidatos if c.numero is not None or c.numero_sem_lastro]
        return maior.model_copy(
            update={
                "conflito": True,
                "candidatos": _um_por_valor(
                    [maior, *com_valor], lambda c: (c.numero, c.numero_sem_lastro)
                ),
            }
        )
    return maior


def _um_por_valor[T: BaseModel](candidatos: list[T], chave: Callable[[T], object]) -> list[T]:
    """Um candidato por valor (o primeiro que aparece), sem marca de conflito: o que a
    arbitragem (`arbitragem.py`) recebe para escolher. O vencedor da junção vem primeiro."""
    vistos: dict[object, T] = {}
    for candidato in candidatos:
        vistos.setdefault(chave(candidato), candidato)
    return [c.model_copy(update={"conflito": False, "candidatos": []}) for c in vistos.values()]


def _juntar_categorias(
    campo: str, candidatos: list[CategoriaEvidencia]
) -> CategoriaEvidencia | None:
    if not candidatos:
        return None
    ordem = _PRECEDENCIA[campo]
    distintos = {c.valor for c in candidatos}
    if campo == "me_epp" and {"exclusiva", "cota"} <= distintos:
        # Itens exclusivos num trecho e cota reservada em outro: edital misto, que é `cota`
        # (critério 8 de evals/revisao). Não pode virar `exclusiva`: afastaria quem não é ME/EPP
        # dos itens abertos.
        ordem = ("cota", "exclusiva", "ampla")
    # Entre dois do mesmo valor, o que não tem dúvida.
    vencedor = min(candidatos, key=lambda c: (ordem.index(c.valor), c.duvida))
    if len(distintos) > 1:
        sem_duvida_antes = sorted(candidatos, key=lambda c: c.duvida)
        return vencedor.model_copy(
            update={
                "conflito": True,
                "candidatos": _um_por_valor([vencedor, *sem_duvida_antes], lambda c: c.valor),
            }
        )
    return vencedor


@dataclass(frozen=True)
class BaseDoPercentual:
    """O valor estimado sobre o qual incide capital ou patrimônio em percentual."""

    valor: Decimal | None
    # Tirado do texto do edital (a fonte não publica o valor).
    do_edital: bool = False
    # Sem `valor`: por que o percentual fica sem número.
    motivo: str = "que o edital não informa"


# Sobre o que incide o percentual de capital ou patrimônio. "20% do valor da sua proposta"
# (Sanepar, 22.3.3) e "10% do valor estimado do lote" não são 20% nem 10% do valor estimado
# total: o total só serve de teto (a proposta não passa do preço máximo; o lote, do total).
_BASE_PROPOSTA = re.compile(
    r"valor[^.;%]{0,25}\b(d[ae]s?|su[ae]s?|respectiv[ao]s?) "
    r"(su[ae]s? |respectiv[ao]s? )?propostas?\b"
    r"|valor (ofertado|proposto)|\bpropostas? (de precos? )?(apresentad|ofertad)"
)
# "do lote", "dos lotes", "do(s) lote(s)", "de cada item", "para o respectivo lote", "referente
# ao lote", "relativo ao lote", "correspondente ao(s) lote(s)" e ", por lote". Fora disso, a
# vírgula corta: "..., vedada a soma de parcelas" e "..., conforme item 9.3" não são base de
# cálculo, nem "referente ao lote 2" (número do lote é referência, não base).
_UNIDADE_DE_LOTE = r"(lote|item|grupo|parcela)(\(s\)|s)?|itens"
_SEM_NUMERO = r"\b(?!\s*(n[o.º]*\s*)?\d)"
_BASE_LOTE = re.compile(
    r"valor[^.;%,]{0,60}?\b("
    r"d[oe](\(s\)|s)?|de cada|por|para (o|os|cada)( respectivos?)?|d[oe] respectivo"
    r"|(referente|relativ[oa]|correspondente) a?[oa]?(\(s\)|s)?"
    rf") ({_UNIDADE_DE_LOTE}){_SEM_NUMERO}"
    rf"|valor[^.;%]{{0,60}}?, por ({_UNIDADE_DE_LOTE}){_SEM_NUMERO}"
)
_TEXTO_DA_BASE = {"proposta": "do valor da proposta", "lote": "do valor do lote ou item"}


def base_do_percentual(trecho: str) -> str:
    """`lote`, `proposta` ou "" (o valor estimado da contratação)."""
    plano = sem_acento(_colapsar(trecho))
    if _BASE_LOTE.search(plano):
        return "lote"
    return "proposta" if _BASE_PROPOSTA.search(plano) else ""


def _evidencia_monetaria(item: AchadoAncorado, base: BaseDoPercentual) -> ValorEvidencia:
    a = item.achado
    numero = _decimal(a.numero)
    percentual = (
        _categoria(a.valor) == "percentual"
        or "%" in a.unidade
        or (sem_acento(a.unidade).startswith("percent"))
    )
    if not percentual or numero is None:
        return ValorEvidencia(numero=numero, trecho=a.trecho, pagina=item.pagina)
    if numero > 100:
        # "Percentual" maior que 100 é valor em reais mal rotulado: fica sem número, a conferir.
        return ValorEvidencia(
            numero=None, trecho=a.trecho, pagina=item.pagina, numero_sem_lastro=True
        )
    sobre = base_do_percentual(a.trecho)
    if sobre:
        # O número em reais é o teto (percentual do valor estimado total), nunca o exigido.
        texto = f"{_texto_numero(numero)}% {_TEXTO_DA_BASE[sobre]}"
        if base.valor is None:
            return ValorEvidencia(
                numero=None,
                trecho=a.trecho,
                pagina=item.pagina,
                observacao=f"{texto}; sem valor estimado para calcular o teto",
                percentual=numero,
                base_percentual=sobre,
            )
        origem = " tirado do edital" if base.do_edital else ""
        return ValorEvidencia(
            numero=base.valor * numero / 100,
            trecho=a.trecho,
            pagina=item.pagina,
            observacao=f"{texto}; teto calculado com o valor estimado total{origem}",
            percentual=numero,
            base_percentual=sobre,
            teto_do_edital=base.do_edital,
        )
    percentual_texto = f"{_texto_numero(numero)}% do valor estimado"
    if base.valor is None:
        return ValorEvidencia(
            numero=None,
            trecho=a.trecho,
            pagina=item.pagina,
            observacao=f"{percentual_texto}, {base.motivo}",
            percentual=numero,
        )
    return ValorEvidencia(
        numero=base.valor * numero / 100,
        trecho=a.trecho,
        pagina=item.pagina,
        observacao=f"{percentual_texto} tirado do edital" if base.do_edital else percentual_texto,
        percentual=numero,
    )


@dataclass(frozen=True)
class DadosDoEdital:
    """Valor estimado, orçamento sigiloso e município tirados do texto do edital."""

    valor_estimado: ValorEvidencia | None
    orcamento_sigiloso: CategoriaEvidencia | None
    municipio: CategoriaEvidencia | None
    descartados: int


def _escolher_valor(valores: list[ValorEvidencia]) -> ValorEvidencia | None:
    """Um valor só; ou o maior, se ele for a soma dos outros (o total e o de cada lote, com 1% de
    folga; cada trecho conta uma vez, então dois lotes de mesmo valor somam os dois e a
    repetição da sobreposição entre pedaços não soma). Senão, o mais citado (empate: o maior)
    com `conflito`: quem lê não usa valor em conflito."""
    contagem = Counter(v.numero for v in valores if v.numero is not None)
    if not contagem:
        return None
    maior = max(contagem)
    por_trecho = {(_colapsar(v.trecho), v.numero) for v in valores if v.numero is not None}
    outros = sum(n for _, n in por_trecho if n is not None and n != maior)
    if len(contagem) == 1 or abs(outros - maior) <= maior / 100:
        return next(v for v in valores if v.numero == maior)
    escolhido = max(contagem, key=lambda n: (contagem[n], n))
    vencedor = next(v for v in valores if v.numero == escolhido)
    return vencedor.model_copy(update={"conflito": True})


def _escolher_municipio(municipios: list[CategoriaEvidencia]) -> CategoriaEvidencia | None:
    """Os trechos de execução (local da obra, executado em...) valem mais que os outros. Um
    nome só nesses (ou, sem eles, em todos) é o município; mais de um fica com `conflito` (vários
    municípios ou dúvida): quem lê não usa município em conflito."""
    if not municipios:
        return None
    de_execucao = [m for m in municipios if _TRECHO_DE_EXECUCAO.search(sem_acento(m.trecho))]
    considerados = de_execucao or municipios
    nomes = {sem_acento(m.valor) for m in considerados}
    return considerados[0].model_copy(update={"conflito": len(nomes) > 1})


def _dados_do_edital(achados: list[AchadoAncorado]) -> DadosDoEdital:
    """Valor estimado (`_escolher_valor`), sigiloso só sem nenhum valor, e município
    (`_escolher_municipio`). Valor abaixo de `VALOR_MINIMO` é descartado."""
    valores: list[ValorEvidencia] = []
    sigilosos: list[CategoriaEvidencia] = []
    municipios: list[CategoriaEvidencia] = []
    descartados = 0
    for item in achados:
        a = item.achado
        if a.campo == "valor_estimado" and item.comunicado:
            # Valor citado em comunicado ("considerando o valor estimado de R$ 5 milhões para o
            # lote 1...") nunca é a base do percentual de capital ou patrimônio nem o valor do
            # edital: um valor menor que o real daria `atende` sem lastro.
            descartados += 1
            logger.info(
                "achado_descartado", extra={"motivo": "valor_de_comunicado", "campo": a.campo}
            )
        elif a.campo == "valor_estimado":
            numero = _decimal(a.numero)
            if _categoria(a.valor) == SIGILOSO and numero is None:
                sigilosos.append(
                    CategoriaEvidencia(valor=SIGILOSO, trecho=a.trecho, pagina=item.pagina)
                )
            elif numero is not None and numero >= VALOR_MINIMO:
                valores.append(ValorEvidencia(numero=numero, trecho=a.trecho, pagina=item.pagina))
            else:
                descartados += 1
                logger.info("achado_descartado", extra={"motivo": "sem_numero", "campo": a.campo})
        elif a.campo == "municipio_execucao":
            municipios.append(
                CategoriaEvidencia(
                    valor=nome_municipio(a.valor), trecho=a.trecho, pagina=item.pagina
                )
            )
    valor = _escolher_valor(valores)
    municipio = _escolher_municipio(municipios)
    return DadosDoEdital(
        valor_estimado=valor,
        orcamento_sigiloso=sigilosos[0] if sigilosos and valor is None else None,
        municipio=municipio,
        descartados=descartados,
    )


_SO_PARTE_VEDADA = re.compile(
    r"subcontrat\w+ (total|integral)\b(?!,? (ou|e|e/ou) parcial)"
    r"|subcontrat\w+ (d[ae] )?(totalidade|integralidade)"
    r"|subcontrat\w+ (total|integral)mente"
    r"|parcelas? de maior relevancia"
)


def _juntar_subcontratacao(candidatos: list[Subcontratacao]) -> Subcontratacao | None:
    """Vedada vence (com `conflito` se outro trecho permite); depois parcial, com o menor teto.
    Permitida ao lado de parcial é a mesma regra dita duas vezes: fica parcial, sem conflito."""
    if not candidatos:
        return None
    distintos = {c.valor for c in candidatos}
    if "vedada" in distintos:
        vencedor = next(c for c in candidatos if c.valor == "vedada")
        if len(distintos) == 1:
            return vencedor
        return _subcontratacao_em_conflito(vencedor, candidatos)
    parciais = [c for c in candidatos if c.valor == "parcial"]
    if not parciais:
        return candidatos[0]
    com_teto = [c for c in parciais if c.percentual_maximo is not None]
    duvida = any(c.numero_sem_lastro for c in parciais)
    if not com_teto:
        return next((c for c in parciais if c.numero_sem_lastro), parciais[0])
    menor = min(com_teto, key=lambda c: c.percentual_maximo or Decimal(0))
    tetos = {c.percentual_maximo for c in com_teto}
    if len(tetos) > 1 or duvida:
        return _subcontratacao_em_conflito(menor, parciais)
    return menor


def _subcontratacao_em_conflito(
    vencedor: Subcontratacao, candidatos: list[Subcontratacao]
) -> Subcontratacao:
    """O vencedor com `conflito` e um candidato por (valor, teto). "Permitida" ao lado de
    "parcial" é a mesma regra dita duas vezes e não entra como valor à parte."""
    com_parcial = any(c.valor == "parcial" for c in candidatos)
    distintos = [c for c in candidatos if not (com_parcial and c.valor == "permitida")]
    return vencedor.model_copy(
        update={
            "conflito": True,
            "candidatos": _um_por_valor(
                [vencedor, *distintos],
                lambda c: (c.valor, c.percentual_maximo, c.numero_sem_lastro),
            ),
        }
    )


_OPERADORES: dict[str, Operador] = {
    ">=": ">=",
    "≥": ">=",
    "=>": ">=",
    "maiorouigual": ">=",
    "igualoumaior": ">=",
    "igualousuperior": ">=",
    "superiorouigual": ">=",
    "minimo": ">=",
    ">": ">",
    "maior": ">",
    "superior": ">",
    "<=": "<=",
    "≤": "<=",
    "=<": "<=",
    "menorouigual": "<=",
    "igualoumenor": "<=",
    "igualouinferior": "<=",
    "inferiorouigual": "<=",
    "maximo": "<=",
    "<": "<",
    "menor": "<",
    "inferior": "<",
}


def operador_do_indice(indice: str, unidade: str) -> Operador | None:
    """O operador devolvido pelo modelo, se for o do sentido usual do índice: liquidez e
    solvência (LG, LC, SG) têm mínimo; endividamento (EG) tem máximo. Fora disso, None (a
    comparação dá `verificar`): "inferior a 1" costuma ser a hipótese de inabilitação."""
    chave = re.sub(r"[\s_]+|que$|a$", "", sem_acento(unidade.replace("≥", ">=").replace("≤", "<=")))
    operador = _OPERADORES.get(chave) or _OPERADORES.get(re.sub(r"[\s_]", "", sem_acento(unidade)))
    if operador is None:
        return None
    minimo = operador in (">=", ">")
    return operador if minimo == (indice != "eg") else None


_OPERADOR_COM_IGUAL = re.compile(
    r"igual|>=|≥|=>|<=|≤|=<|minim|maxim|pelo menos|nao (inferior|superior|menor|maior)|\bate\b"
)


def _operador_do_trecho(indice: str, operador: Operador | None, trecho: str) -> Operador | None:
    """ "Superior a 1,00" devolvido como `>=` vira `>` (e "inferior a" como `<=` vira `<`): com
    o perfil igual ao limite, a comparação dá `verificar` em vez de `atende`. Só o texto depois
    da menção do índice conta, até a menção de outro."""
    if operador not in (">=", "<="):
        return operador
    plano = sem_acento(_colapsar(trecho))
    mencao = _MENCAO_DO_INDICE[indice].search(plano)
    inicio = 0 if mencao is None else mencao.end()
    fim = len(plano)
    for nome, outra in _MENCAO_DO_INDICE.items():
        seguinte = None if nome == indice else outra.search(plano, inicio)
        if seguinte is not None:
            fim = min(fim, seguinte.start())
    depois = plano[inicio:fim]
    if _OPERADOR_COM_IGUAL.search(depois):
        return operador
    if operador == ">=" and re.search(r"superior|maior|acima|>", depois):
        return ">"
    if operador == "<=" and re.search(r"inferior|menor|abaixo|<", depois):
        return "<"
    return operador


def _juntar_indice(candidatos: list[IndiceContabil]) -> IndiceContabil:
    """O mais restritivo (maior mínimo; no EG, o menor máximo). Valores diferentes, operador
    fora do usual ou número que não conferiu em algum trecho marcam `conflito`."""
    completos = [c for c in candidatos if c.numero is not None and c.operador is not None]
    if not completos:
        return next((c for c in candidatos if c.numero_sem_lastro), candidatos[0])
    duvida = len(completos) < len(candidatos)
    numeros = {c.numero for c in completos}
    escolher = min if completos[0].indice == "eg" else max
    vencedor = escolher(completos, key=lambda c: c.numero or Decimal(0))
    if len(numeros) > 1 or duvida:
        return vencedor.model_copy(
            update={
                "conflito": True,
                "candidatos": _um_por_valor(
                    [vencedor, *candidatos], lambda c: (c.numero, c.operador)
                ),
            }
        )
    return vencedor


MAX_RISCOS_POR_CAMPO = 8
MAX_PRAZOS_POR_TIPO = 3
_MAX_RESUMO = 160
_UM_SO_VALOR = ("criterio_julgamento", "modo_disputa")
_DATA_BASE = {
    "orcamento": re.compile(r"orcament"),
    "proposta": re.compile(r"proposta"),
    "assinatura": re.compile(r"assinatura"),
}
_TIPOS_DO_CAMPO: dict[str, tuple[str, ...]] = {
    "mobilizacao": TIPOS_DE_MOBILIZACAO,
    "exigencia_operacional": TIPOS_OPERACIONAIS,
    "criterio_julgamento": CRITERIOS_DE_JULGAMENTO,
    "modo_disputa": MODOS_DE_DISPUTA,
}
_PRAZO_ANTES = re.compile(r"\bantes\b|anterior|antece")


# Resumo sustentado: o texto livre do modelo só aparece se cada palavra de conteúdo dele está
# no trecho. O Nova Lite corrompe palavras ("meção mensal" por "medição mensal", "Dotção" por
# "Dotação") e copia o exemplo do prompt ("medição mensal" num trecho que só fala de pagamento
# em 30 dias após a entrega, São Manuel); o número já era conferido (`_numeros_do_valor_no_
# trecho`). A palavra confere com uma do trecho que comece igual (5 letras, ou a palavra
# inteira se menor: "mensal" e "mensalmente", "rejeição" e "rejeitados"); palavras curtas
# (até 3 letras) e as genéricas do campo não contam.
_PALAVRAS_GENERICAS_DO_RESUMO = frozenset(
    {"prazo", "dias", "uteis", "corridos", "pagamento", "multa", "penalidade", "valor"}
)
_PREFIXO_DO_RESUMO = 5


def _palavra_no_trecho(palavra: str, do_trecho: set[str]) -> bool:
    if palavra in do_trecho:
        return True
    for outra in do_trecho:
        prefixo = min(_PREFIXO_DO_RESUMO, len(palavra), len(outra))
        if prefixo >= 4 and palavra[:prefixo] == outra[:prefixo]:
            return True
    return False


def resumo_sustentado(valor: str, trecho: str) -> bool:
    """Toda palavra de conteúdo e todo número do `valor` (texto livre do modelo) estão no
    trecho do edital (sem acento, sem caixa, sem a hifenização de fim de linha)."""
    if "_" in valor or not _numeros_do_valor_no_trecho(valor, trecho):
        return False  # "atestado_tecnico": nome de campo do esquema, não texto
    do_trecho = {p for bruta in _palavras(_dobrar(trecho)[0]) for p in re.split(r"[\W_]+", bruta)}
    for bruta in _palavras(_dobrar(valor)[0]):
        for palavra in re.split(r"[\W_]+", bruta):
            if len(palavra) < 4 or _tem_digito(palavra):
                continue
            if palavra in _PALAVRAS_GENERICAS_DO_RESUMO:
                continue
            if not _palavra_no_trecho(palavra, do_trecho):
                return False
    return True


_MAX_DESCRICAO_DO_TRECHO = 240


def descricao_do_trecho(trecho: str) -> str:
    """O trecho do edital como descrição: espaços colapsados, só a primeira oração (até o
    primeiro ";" ou ". "), cortado na palavra."""
    texto = _ESPACOS.sub(" ", trecho).strip()
    texto = re.split(r";|\.\s", texto, maxsplit=1)[0].strip()
    if len(texto) <= _MAX_DESCRICAO_DO_TRECHO:
        return texto
    return texto[:_MAX_DESCRICAO_DO_TRECHO].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _resumo(valor: str, trecho: str, campo: str) -> str:
    """O texto livre do modelo, se curto e sustentado pelo trecho (`resumo_sustentado`); senão
    vazio: a ficha mostra o tipo e o número (que vêm conferidos) e o trecho literal, nunca
    texto do modelo que não está no edital."""
    texto = _ESPACOS.sub(" ", valor).strip()
    if len(texto) > _MAX_RESUMO or not resumo_sustentado(texto, trecho):
        if texto:
            logger.info("resumo_sem_lastro", extra={"campo": campo})
        return ""
    return texto


def _unidade_do_trecho(unidade: str, trecho: str) -> str:
    """A unidade que o modelo deu, só se está escrita no trecho ("km", "equipes")."""
    texto = _ESPACOS.sub(" ", unidade).strip()
    if not texto or len(texto) > 30 or _dobrar(texto)[0] not in _dobrar(trecho)[0]:
        return ""
    return texto


def _unidade_de_tempo(unidade: str, trecho: str) -> str:
    u = sem_acento(unidade)
    if u.startswith("mes"):
        return "meses"
    if u.startswith("ano"):
        return "anos"
    if u.startswith("hora"):
        return "horas"
    return "dias úteis" if re.search(r"\b(util|uteis)\b", sem_acento(trecho)) else "dias"


def _item_de_risco(item: AchadoAncorado) -> ItemRisco | None:
    """Um achado da ficha de risco e caixa → `ItemRisco`; None se o valor é de fora do
    vocabulário do campo ou não sobra nada além do nome do campo."""
    a = item.achado
    plano = sem_acento(_colapsar(a.trecho))
    numero = _decimal(a.numero)
    tipo = descricao = unidade = ""
    if a.campo == "pagamento":
        descricao = _resumo(a.valor, a.trecho, a.campo)
        unidade = "" if numero is None else _unidade_de_tempo(a.unidade, a.trecho)
    elif a.campo == "penalidade":
        descricao = _resumo(a.valor, a.trecho, a.campo)
        percentual = "%" in a.unidade or sem_acento(a.unidade).startswith("percent")
        # Percentual é multa: "15% ... em caso de recusa ... ou rescisão do contrato" (pncp
        # 000034) cita a rescisão como hipótese da multa, e a moratória "0,5% ao dia ... pelo
        # atraso" (pncp 001039) não escreve a palavra. Rescisão e impedimento não têm
        # percentual. Sem ele, vale a palavra do trecho.
        if percentual:
            tipo = "multa"
        else:
            tipo = "rescisao" if "rescis" in plano else "multa" if "multa" in plano else "outra"
        if numero is not None:
            unidade = "%" if percentual else _unidade_do_trecho(a.unidade, a.trecho)
    elif a.campo in ("mobilizacao", "exigencia_operacional"):
        tipo = _categoria(a.valor)
        if tipo not in _TIPOS_DO_CAMPO[a.campo]:
            return None
        if numero is not None:
            unidade = (
                _unidade_de_tempo(a.unidade, a.trecho)
                if tipo == "prazo"
                else _unidade_do_trecho(a.unidade, a.trecho)
            )
    elif a.campo == "reajuste":
        nome = _ESPACOS.sub(" ", a.valor).strip()
        if nome and len(nome) <= 40 and _dobrar(nome)[0] in _dobrar(a.trecho)[0]:
            descricao = nome
        bases = [nome_base for nome_base, padrao in _DATA_BASE.items() if padrao.search(plano)]
        tipo = bases[0] if len(bases) == 1 else ""
        if numero is not None:
            if sem_acento(a.unidade).startswith("ano"):
                numero *= 12
            unidade = "meses"
    elif a.campo in _UM_SO_VALOR:
        tipo = _categoria(a.valor)
        if tipo not in _TIPOS_DO_CAMPO[a.campo]:
            return None
        numero = None
    elif a.campo == "bdi_referencia":
        if (numero is None or numero > 100) and not item.numero_sem_lastro:
            return None
        unidade = "%"
    return ItemRisco(
        campo=a.campo,  # type: ignore[arg-type]
        tipo=tipo,
        descricao=descricao,
        numero=numero,
        unidade=unidade,
        trecho=a.trecho,
        pagina=item.pagina,
        numero_sem_lastro=item.numero_sem_lastro,
    )


def _juntar_riscos(itens: list[ItemRisco]) -> list[ItemRisco]:
    """Critério de julgamento e modo de disputa: um valor só (o mais citado; `conflito` se o
    edital traz mais de um). Os demais: sem repetição (a sobreposição entre pedaços repete o
    achado), na ordem do edital, até `MAX_RISCOS_POR_CAMPO` por campo."""
    saida: list[ItemRisco] = []
    for campo in _UM_SO_VALOR:
        do_campo = [i for i in itens if i.campo == campo]
        if do_campo:
            contagem = Counter(i.tipo for i in do_campo)
            tipo = max(contagem, key=lambda t: contagem[t])
            vencedor = next(i for i in do_campo if i.tipo == tipo)
            saida.append(vencedor.model_copy(update={"conflito": len(contagem) > 1}))
    vistos: set[tuple[object, ...]] = set()
    por_campo: Counter[str] = Counter()
    for item in sorted(itens, key=lambda i: i.pagina):
        if item.campo in _UM_SO_VALOR:
            continue
        chave: tuple[object, ...] = (item.campo, item.tipo, item.numero, _colapsar(item.trecho))
        if item.campo == "bdi_referencia":
            chave = (item.campo, item.numero)
        if chave in vistos or por_campo[item.campo] >= MAX_RISCOS_POR_CAMPO:
            continue
        vistos.add(chave)
        por_campo[item.campo] += 1
        saida.append(item)
    return saida


def _prazo_do_processo(item: AchadoAncorado) -> PrazoProcesso | None:
    """Data e hora saem do trecho: uma data só é a data; duas, só na visita técnica, são o
    período. Prazo relativo ("3 dias úteis antes") fica em `dias_antes`. Sem data nem prazo
    relativo, None."""
    a = item.achado
    tipo = _categoria(a.valor)
    if tipo not in TIPOS_PRAZO:
        return None
    plano = sem_acento(_colapsar(a.trecho))
    datas = datas_do_texto(a.trecho)
    horas = horas_do_texto(a.trecho)
    data = data_fim = None
    if len(datas) == 1:
        data = datas[0]
    elif len(datas) == 2 and tipo == "visita_tecnica":
        data, data_fim = min(datas), max(datas)
    numero = _decimal(a.numero)
    dias_antes = None
    if (
        numero is not None
        and numero == numero.to_integral_value()
        and 0 < numero <= 60
        and _PRAZO_ANTES.search(plano)
    ):
        dias_antes = int(numero)
    if dias_antes is not None:
        # "Até 3 dias úteis antes da abertura, marcada para 10/12/2026 às 09h00": a data do
        # trecho é a da abertura, não a do prazo. O prazo fica só relativo.
        data = data_fim = None
    if data is None and dias_antes is None:
        return None
    return PrazoProcesso(
        tipo=tipo,  # type: ignore[arg-type]
        data=data,
        hora=horas[0] if data is not None and data_fim is None and len(horas) == 1 else None,
        data_fim=data_fim,
        dias_antes=dias_antes,
        dias_uteis=dias_antes is not None and re.search(r"\b(util|uteis)\b", plano) is not None,
        trecho=a.trecho,
        pagina=item.pagina,
    )


def _juntar_prazos(prazos: list[PrazoProcesso]) -> list[PrazoProcesso]:
    saida: list[PrazoProcesso] = []
    vistos: set[tuple[object, ...]] = set()
    por_tipo: Counter[str] = Counter()
    for prazo in sorted(prazos, key=lambda p: (TIPOS_PRAZO.index(p.tipo), p.pagina)):
        chave = (prazo.tipo, prazo.data, prazo.hora, prazo.data_fim, prazo.dias_antes)
        if chave in vistos or por_tipo[prazo.tipo] >= MAX_PRAZOS_POR_TIPO:
            continue
        vistos.add(chave)
        por_tipo[prazo.tipo] += 1
        saida.append(prazo)
    return saida


_FIM_DE_FRASE = re.compile(r"[.;!?](\s|$)")
_INICIO_DE_FRASE = re.compile(r"[.;:!?]\s")
_CONSORCIO_PERMITIDO = re.compile(
    r"\b(isoladamente|individualmente) ou (sob o regime de |reunid[ao]s em |na forma de |em )"
    r"consorcio"
    r"|\b(sera|e|fica) (permitida|admitida) a participacao de (empresas |pessoas juridicas "
    r"|licitantes |proponentes )?(reunid[ao]s |organizad[ao]s |constituid[ao]s )?"
    r"(em|sob a forma de|sob o regime de) consorcio"
)
_NEGA_OU_CONDICIONA = re.compile(r"\b(nao|nem|vedad\w*|proibid\w*|quando|caso)\b")
_SOMA = re.compile(r"\bsomatorio\b|\bsoma d|\bsomad[oa]s\b|\bsomar\b")
# Soma no texto padrão condicional ("7.3. Quando permitida a participação de consórcio de
# empresas, ... será observado o somatório dos valores de cada consorciado", pncp 001039, que
# veda consórcio no 2.6.8; "Se for permitida a participação de pessoas jurídicas em consórcio",
# pncp 000224). Só vale quando o edital admite consórcio (`juntar`).
_SOMA_CONDICIONAL = re.compile(
    r"\b(?:quando|caso|se) (?:for |forem |seja |sejam |estiver )?(?:permitid|admitid|aceit)\w*"
    r"[^.;]{0,80}consorci"
)
_MENCAO_DE_INDICES = re.compile(
    r"liquidez|solvencia|endividamento|\bindices?\b|\bi?l[gc]\b|\bi?sg\b"
)
_ABAIXO = re.compile(r"inferior|menor|abaixo|nao (atingir|obtiver|alcanc|atender|apresentar)")
_PL_OU_CAPITAL = re.compile(r"patrimonio liquido|capital (social|minimo)")
_OBRIGA_OU_ADMITE = re.compile(r"dever|poder|comprov|alternativ|admit")
# A alternativa, na ordem em que os editais a escrevem e sem ponto no meio: "LG inferior a 1,00
# deverão comprovar patrimônio líquido" ou "resultado inferior a 1 em qualquer dos índices ...
# deverão comprovar capital mínimo". Índice e patrimônio só citados na mesma frase (a lista de
# exigências de uma resolução) não são alternativa.
_ALTERNATIVA = (
    re.compile(
        rf"({_MENCAO_DE_INDICES.pattern})[^.;]{{0,120}}?({_ABAIXO.pattern})[^.;]{{0,200}}?"
        rf"({_PL_OU_CAPITAL.pattern})"
    ),
    re.compile(
        rf"({_ABAIXO.pattern})[^.;]{{0,160}}?({_MENCAO_DE_INDICES.pattern})[^.;]{{0,240}}?"
        rf"({_PL_OU_CAPITAL.pattern})"
    ),
)


def _frase(dobrado: str, inicio: int, fim: int) -> tuple[int, int]:
    """A frase em volta de [inicio, fim): do último ponto antes ao primeiro depois."""
    antes = dobrado[max(0, inicio - 400) : inicio]
    cortes = list(_INICIO_DE_FRASE.finditer(antes))
    comeco = max(0, inicio - 400) + (cortes[-1].end() if cortes else 0)
    depois = _FIM_DE_FRASE.search(dobrado, fim, min(len(dobrado), fim + 400))
    return comeco, (depois.start() + 1 if depois else min(len(dobrado), fim + 400))


def alternativa_por_patrimonio(trecho: str) -> bool:
    """O trecho diz que quem fica abaixo do índice comprova patrimônio líquido ou capital
    mínimo ("as licitantes com LG inferior a 1,00 deverão comprovar patrimônio líquido...")."""
    plano = sem_acento(_colapsar(trecho))
    return any(padrao.search(plano) for padrao in _ALTERNATIVA) and bool(
        _OBRIGA_OU_ADMITE.search(plano)
    )


def sinais_do_texto(texto_trecho: str, pagina_inicial: int) -> list[Sinal]:
    """O que o código acha no texto sem depender do modelo, uma frase por sinal:

    - consórcio permitido ("a participação se dará isoladamente ou sob o regime de consórcio",
      "será permitida a participação de empresas em consórcio"), sem negação nem condição antes;
    - patrimônio líquido ou capital comprovado pela soma das consorciadas;
    - índice abaixo do limite suprido por patrimônio líquido ou capital mínimo.
    """
    texto = _Texto.de(texto_trecho)
    dobrado = texto.dobrado
    sinais: list[Sinal] = []

    def sinal(tipo: str, valor: str, inicio: int, fim: int) -> None:
        while inicio < fim and dobrado[inicio] == " ":
            inicio += 1
        if fim - inicio < MINIMO_TRECHO:
            return
        pagina = _pagina_em(texto_trecho, texto.indices[inicio], pagina_inicial)
        sinais.append(Sinal(tipo, valor, texto.literal(inicio, fim), pagina))

    for casamento in _CONSORCIO_PERMITIDO.finditer(dobrado):
        inicio, fim = _frase(dobrado, casamento.start(), casamento.end())
        frase = dobrado[inicio:fim]
        if _NEGA_OU_CONDICIONA.search(dobrado[inicio : casamento.start()]):
            continue
        if _REGRA_DE_CONSORCIADA.search(frase):
            continue
        if _CONSORCIO_DO_AUTOR_DO_PROJETO.match(dobrado, casamento.start()):
            continue
        sinal("consorcio", "permitido", inicio, fim)
    vistos: set[tuple[int, int]] = set()
    for casamento in _SOMA.finditer(dobrado):
        inicio, fim = _frase(dobrado, casamento.start(), casamento.end())
        frase = dobrado[inicio:fim]
        if (inicio, fim) in vistos or "consorci" not in frase:
            continue
        vistos.add((inicio, fim))
        geral = re.search(r"economico.?financeira", frase) and "valores" in frase
        if "patrimonio liquido" in frase or geral:
            sinal("soma_em_consorcio", "patrimonio_liquido_minimo", inicio, fim)
        if re.search(r"capital (social|minimo)", frase) or geral:
            sinal("soma_em_consorcio", "capital_social_minimo", inicio, fim)
    vistos.clear()
    for casamento in _PL_OU_CAPITAL.finditer(dobrado):
        inicio, fim = _frase(dobrado, casamento.start(), casamento.end())
        if (inicio, fim) in vistos:
            continue
        vistos.add((inicio, fim))
        if alternativa_por_patrimonio(dobrado[inicio:fim]):
            sinal("alternativa_aos_indices", "patrimonio_ou_capital", inicio, fim)
    return sinais


# Campos com um valor só por edital: o achado de comunicado, errata ou resposta a impugnação
# substitui os do edital. Atestados, documentos e a ficha de risco são listas: somam.
_UM_VALOR_POR_EDITAL = frozenset(
    {
        "capital_social_minimo",
        "patrimonio_liquido_minimo",
        "garantia_proposta",
        "garantia_contratual",
        "prazo_execucao",
        "visita_tecnica",
        "consorcio",
        "me_epp",
        "subcontratacao",
        "criterio_julgamento",
        "modo_disputa",
    }
)


def _chave_unica(item: AchadoAncorado) -> tuple[str, ...] | None:
    a = item.achado
    if a.campo in _UM_VALOR_POR_EDITAL:
        return (a.campo,)
    if a.campo == "indice_contabil":
        return (a.campo, _nome_do_indice(a.valor))
    if a.campo == "prazo_processo":
        return (a.campo, _categoria(a.valor))
    return None


def _valor_curto(item: AchadoAncorado) -> str:
    """O valor do achado em poucas letras, para o motivo: "20%", "1,5", "vedado"."""
    a = item.achado
    if a.numero is None:
        return _categoria(a.valor) or "sem número"
    numero = _texto_numero(_decimal(a.numero) or Decimal(0)).replace(".", ",")
    if "%" in a.unidade or _categoria(a.valor) == "percentual":
        return f"{numero}%"
    if a.campo == "indice_contabil":
        return f"{a.unidade.strip()} {numero}".strip()
    return f"{numero} {a.unidade.strip()}".strip()


def _por_chave(achados: list[AchadoAncorado]) -> dict[tuple[str, ...], list[AchadoAncorado]]:
    por_chave: dict[tuple[str, ...], list[AchadoAncorado]] = {}
    for item in achados:
        chave = _chave_unica(item)
        if chave is not None:
            por_chave.setdefault(chave, []).append(item)
    return por_chave


def _so_de_comunicado(achados: list[AchadoAncorado]) -> set[tuple[str, ...]]:
    """Campos em que tudo o que há veio de comunicado: o edital não trouxe nada. Vale o valor
    do comunicado, mas ele não promove a `atende` (`origem = "comunicado"`)."""
    return {
        chave for chave, itens in _por_chave(achados).items() if all(i.comunicado for i in itens)
    }


def _divergencias(
    achados: list[AchadoAncorado], do_edital_por_codigo: dict[tuple[str, ...], str]
) -> dict[tuple[str, ...], str]:
    """Campos em que o comunicado diz um valor que o edital não diz: o texto "comunicado (p. N)
    diz Y; edital diz Z". O comunicado nunca substitui o edital sozinho: pode ser alteração de
    verdade, pergunta de licitante ou pedido indeferido, e o código não distingue com
    segurança. Quem decide é quem lê. `do_edital_por_codigo`: valores que o código leu direto
    do texto do edital (consórcio permitido)."""
    saida: dict[tuple[str, ...], str] = {}
    for chave, itens in _por_chave(achados).items():
        do_edital = {_valor_curto(i) for i in itens if not i.comunicado}
        if chave in do_edital_por_codigo:
            do_edital.add(do_edital_por_codigo[chave])
        do_comunicado = [i for i in itens if i.comunicado and _valor_curto(i) not in do_edital]
        if not do_edital or not do_comunicado:
            continue
        vistos = dict.fromkeys((_valor_curto(i), i.pagina) for i in do_comunicado)
        diz = " e ".join(f"{valor} (p. {pagina})" for valor, pagina in vistos)
        saida[chave] = f"comunicado diz {diz}; edital diz {' e '.join(sorted(do_edital))}"
    return saida


# Campo do achado → atributo de `Exigencias`, nos campos de um valor só.
_ATRIBUTO_DO_CAMPO = {
    "capital_social_minimo": "capital_social_minimo",
    "patrimonio_liquido_minimo": "patrimonio_liquido_minimo",
    "garantia_proposta": "garantia_proposta_percentual",
    "garantia_contratual": "garantia_contratual_percentual",
    "prazo_execucao": "prazo_execucao_dias",
    "visita_tecnica": "visita_tecnica",
    "consorcio": "consorcio",
    "me_epp": "me_epp",
    "subcontratacao": "subcontratacao",
}


def _marcar(exigencias: Exigencias, valores: dict[tuple[str, ...], dict[str, str]]) -> Exigencias:
    """Põe `origem` ou `divergencia` na evidência de cada campo de um valor só."""
    mudancas: dict[str, object] = {}
    for campo, atributo in _ATRIBUTO_DO_CAMPO.items():
        evidencia = getattr(exigencias, atributo)
        if (campo,) in valores and evidencia is not None:
            mudancas[atributo] = evidencia.model_copy(update=valores[(campo,)])
    indices = [
        i.model_copy(update=valores.get(("indice_contabil", i.indice), {}))
        for i in exigencias.indices_contabeis
    ]
    return exigencias.model_copy(update={**mudancas, "indices_contabeis": indices})


# As garantias só existem em percentual (`garantia_*_percentual`), e a lei as limita a poucos
# por cento do valor (art. 58 e 98 da Lei 14.133). Valor em reais ("garantia da proposta no
# valor de R$ 15.509,20", pncp 001039, devolvido como 15509,2 "reais" pelo Haiku 5.5) ou
# "percentual" acima de 100 fica sem número, a conferir: nunca 15509,2%. Unidade com "%" ou
# "percent" ("% do valor estimado em reais") é percentual, mesmo citando reais.
_UNIDADE_EM_REAIS = re.compile(r"\breais\b|\breal\b|r\$|\bbrl\b")
_UNIDADE_PERCENTUAL = re.compile(r"%|percent")
# Teto legal da garantia em percentual: 30% do valor inicial, no seguro-garantia com cláusula de
# retomada de obra de grande vulto (Lei 14.133, art. 99); fora dele, 5% ou 10% (art. 98; Lei
# 13.303, art. 70) e 1% na proposta (art. 58). Acima de 30% (e até 100) é outro número do
# trecho, nunca a garantia: "proposta inferior a 85% do valor orçado" (garantia adicional da
# proposta inexequível, art. 59, § 5º) saiu como garantia contratual de 85% com o Haiku 5.5
# (pncp 60509015000101-1-000224, FDE) e pôs a de 5% em conflito. O achado é descartado.
TETO_LEGAL_GARANTIA = Decimal(30)


def _garantia_em_percentual(numero: Decimal, unidade: str) -> bool:
    plano = sem_acento(unidade)
    em_reais = bool(_UNIDADE_EM_REAIS.search(plano)) and not _UNIDADE_PERCENTUAL.search(plano)
    return numero <= 100 and not em_reais


def juntar(
    achados: list[AchadoAncorado],
    valor_estimado: Decimal | None,
    sinais: list[Sinal] | None = None,
) -> tuple[Exigencias, int]:
    """Junta os achados ancorados de todos os trechos numa `Exigencias`.

    Achado de comunicado é achado comum: nunca substitui o do edital. Se diz um valor que o
    edital não diz, o campo fica com `divergencia` ("comunicado diz Y; edital diz Z") e a
    comparação dá `verificar`; se o edital não traz o campo, vale o do comunicado com `origem
    = "comunicado"`, que não promove a `atende`. Os `sinais` (`sinais_do_texto`) entram sem
    passar pelo modelo: consórcio permitido concorre com os achados de consórcio (com um
    "vedado", vira conflito e `verificar`); soma em consórcio e alternativa aos índices ficam
    em campos próprios.

    `valor_estimado` é o da fonte (≤ 0 vale como ausente). Sem ele, o percentual de capital ou
    patrimônio incide sobre o valor estimado tirado do edital (`Exigencias.valor_estimado`),
    salvo em conflito; a fonte sempre vence.
    Devolve também quantos foram descartados por valor fora do vocabulário do campo.
    """
    so_de_comunicado = _so_de_comunicado(achados)
    sinais = sinais or []
    dados = _dados_do_edital(achados)
    do_edital = dados.valor_estimado
    if valor_estimado is not None and valor_estimado > 0:
        base = BaseDoPercentual(valor_estimado)
    elif do_edital is not None and do_edital.conflito:
        base = BaseDoPercentual(None, motivo="que o edital traz com valores diferentes")
    elif do_edital is not None:
        base = BaseDoPercentual(do_edital.numero, do_edital=True)
    elif dados.orcamento_sigiloso is not None:
        base = BaseDoPercentual(None, motivo="que o edital diz ser sigiloso")
    else:
        base = BaseDoPercentual(None)
    descartados = dados.descartados
    monetarios: dict[str, list[ValorEvidencia]] = {
        "capital_social_minimo": [],
        "patrimonio_liquido_minimo": [],
        "garantia_proposta": [],
        "garantia_contratual": [],
        "prazo_execucao": [],
    }
    categorias: dict[str, list[CategoriaEvidencia]] = {c: [] for c in _PRECEDENCIA}
    documentos: dict[str, CategoriaEvidencia] = {}
    atestados: dict[tuple[str, Decimal | None, str | None], Atestado] = {}
    subcontratacoes: list[Subcontratacao] = []
    qualificacoes: dict[str, CategoriaEvidencia] = {}
    indices: dict[str, list[IndiceContabil]] = {}
    riscos: list[ItemRisco] = []
    prazos: list[PrazoProcesso] = []

    def descartar(item: AchadoAncorado, motivo: str) -> None:
        nonlocal descartados
        descartados += 1
        logger.info("achado_descartado", extra={"motivo": motivo, "campo": item.achado.campo})

    def com_flag(item: AchadoAncorado, evidencia: ValorEvidencia) -> ValorEvidencia:
        sem_lastro = item.numero_sem_lastro or evidencia.numero_sem_lastro
        return evidencia.model_copy(update={"numero_sem_lastro": sem_lastro})

    def monetario(item: AchadoAncorado) -> None:
        monetarios[item.achado.campo].append(com_flag(item, _evidencia_monetaria(item, base)))

    def percentual(item: AchadoAncorado) -> None:
        a = item.achado
        numero = _decimal(a.numero)
        em_reais = numero is not None and not _garantia_em_percentual(numero, a.unidade)
        if em_reais:
            logger.info("garantia_em_reais", extra={"campo": a.campo})
        elif numero is not None and numero > TETO_LEGAL_GARANTIA:
            descartar(item, "garantia_acima_do_teto_legal")
            return
        monetarios[a.campo].append(
            ValorEvidencia(
                numero=None if em_reais else numero,
                trecho=a.trecho,
                pagina=item.pagina,
                numero_sem_lastro=item.numero_sem_lastro or em_reais,
            )
        )

    def prazo(item: AchadoAncorado) -> None:
        a = item.achado
        numero = _decimal(a.numero)
        dias = None if numero is None else _prazo_em_dias(numero, a.unidade)
        if numero is not None and dias is None:
            descartar(item, "unidade_desconhecida")
            return
        monetarios["prazo_execucao"].append(
            ValorEvidencia(
                numero=dias,
                trecho=a.trecho,
                pagina=item.pagina,
                numero_sem_lastro=item.numero_sem_lastro,
            )
        )

    def categoria(item: AchadoAncorado) -> None:
        a = item.achado
        valor = _categoria(a.valor)
        if valor not in _PRECEDENCIA[a.campo]:
            descartar(item, "fora_do_vocabulario")
            return
        categorias[a.campo].append(
            CategoriaEvidencia(valor=valor, trecho=a.trecho, pagina=item.pagina, duvida=item.duvida)
        )

    def documento(item: AchadoAncorado) -> None:
        a = item.achado
        valor = _categoria(a.valor)
        if valor not in DOCUMENTOS:
            descartar(item, "fora_do_vocabulario")
            return
        chave = valor
        if valor in DOCUMENTOS_POR_TRECHO:
            plano = sem_acento(_colapsar(a.trecho))
            chave = f"{valor}:{plano}"
            # O mesmo trecho, mais curto ou mais longo, vindo de outro pedaço (a página de
            # sobreposição): fica o primeiro, não vira segunda evidência.
            for outra in documentos:
                anterior = outra.partition(":")[2]
                if outra.startswith(f"{valor}:") and (plano in anterior or anterior in plano):
                    return
        documentos.setdefault(
            chave,
            CategoriaEvidencia(
                valor=valor, trecho=a.trecho, pagina=item.pagina, duvida=item.duvida
            ),
        )

    # O mesmo trecho pode estar em dois pedaços (a página de sobreposição): num, com a janela
    # inteira, a guarda o marcou; no outro, no começo do pedaço, não havia o que olhar. Vale a
    # marca.
    fora_da_habilitacao = {
        sem_acento(_colapsar(i.achado.trecho)) for i in achados if i.fora_da_habilitacao
    }

    def atestado(item: AchadoAncorado) -> None:
        a = item.achado
        if sem_acento(_colapsar(a.trecho)) in fora_da_habilitacao and not item.numero_sem_lastro:
            item = replace(item, numero_sem_lastro=True)
            a = a.model_copy(update={"numero": None})
        descricao_sem_lastro = not resumo_sustentado(a.valor, a.trecho)
        if descricao_sem_lastro:
            # Descrição com palavra que o trecho não tem ("atestado_tecnico", "equipamentos"
            # para um trecho de substituição de peças): mostra a primeira oração do edital, e a
            # comparação nunca dá `atende` por ela (o casamento por termo num texto largo casa
            # demais, revisão I4). A quantidade tem lastro próprio.
            logger.info("resumo_sem_lastro", extra={"campo": a.campo})
            a = a.model_copy(update={"valor": descricao_do_trecho(a.trecho)})
        numero = _decimal(a.numero)
        unidade: str | None = None
        if a.unidade.strip():
            unidade, fator = normalizar_unidade(a.unidade)
            if unidade == "km" and fator != 1 and _metro_sem_extensao(numero, a.trecho):
                unidade, fator = "m", Decimal(1)
            numero = None if numero is None else numero * fator
        chave = (sem_acento(a.valor), numero, unidade)
        novo = Atestado(
            descricao=a.valor,
            quantidade=numero,
            unidade=unidade,
            trecho=a.trecho,
            pagina=item.pagina,
            quantidade_sem_lastro=item.numero_sem_lastro,
            descricao_sem_lastro=descricao_sem_lastro,
        )
        anterior = atestados.get(chave)
        # O de quantidade que não conferiu vence o igual sem quantidade: a junção nunca troca
        # um `verificar` por um `atende` (re-revisão 2 do PR #65).
        if anterior is None or (novo.quantidade_sem_lastro and not anterior.quantidade_sem_lastro):
            atestados[chave] = novo

    def subcontratacao(item: AchadoAncorado) -> None:
        a = item.achado
        valor = _categoria(a.valor)
        if valor not in _PRECEDENCIA["subcontratacao"]:
            descartar(item, "fora_do_vocabulario")
            return
        teto = _decimal(a.numero)
        sem_lastro = item.numero_sem_lastro
        if teto is not None and not 0 < teto <= 100:
            teto, sem_lastro = None, True
        if valor == "vedada" and _SO_PARTE_VEDADA.search(sem_acento(_colapsar(a.trecho))):
            # "Vedada a subcontratação total" ou "da parcela de maior relevância": o resto pode
            # ser subcontratado. Parcial sem teto (a comparação dá `verificar`).
            valor, teto, sem_lastro = "parcial", None, False
        elif valor == "vedada":
            teto = None
        elif valor == "permitida" and (sem_lastro or (teto is not None and teto < 100)):
            # "Permitida até 30%" é parcial; com o teto que não conferiu, também (a conferir).
            valor = "parcial"
        subcontratacoes.append(
            Subcontratacao(
                valor=valor,
                trecho=a.trecho,
                pagina=item.pagina,
                percentual_maximo=teto,
                numero_sem_lastro=sem_lastro and valor != "vedada",
            )
        )

    def qualificacao(item: AchadoAncorado) -> None:
        a = item.achado
        valor = _categoria(a.valor)
        if valor not in QUALIFICACOES:
            descartar(item, "fora_do_vocabulario")
            return
        qualificacoes.setdefault(
            valor, CategoriaEvidencia(valor=valor, trecho=a.trecho, pagina=item.pagina)
        )

    def indice(item: AchadoAncorado) -> None:
        a = item.achado
        nome = _nome_do_indice(a.valor)
        if nome not in INDICES:
            descartar(item, "fora_do_vocabulario")
            return
        indices.setdefault(nome, []).append(
            IndiceContabil(
                indice=nome,
                operador=_operador_do_trecho(nome, operador_do_indice(nome, a.unidade), a.trecho),
                numero=_decimal(a.numero),
                trecho=a.trecho,
                pagina=item.pagina,
                numero_sem_lastro=item.numero_sem_lastro,
            )
        )

    def risco(item: AchadoAncorado) -> None:
        novo = _item_de_risco(item)
        if novo is None:
            descartar(item, "fora_do_vocabulario")
        else:
            riscos.append(novo)

    def prazo_processo(item: AchadoAncorado) -> None:
        novo = _prazo_do_processo(item)
        if novo is None:
            descartar(item, "prazo_sem_data")
        else:
            prazos.append(novo)

    tratadores: dict[str, Callable[[AchadoAncorado], None]] = dict(
        capital_social_minimo=monetario,
        patrimonio_liquido_minimo=monetario,
        garantia_proposta=percentual,
        garantia_contratual=percentual,
        prazo_execucao=prazo,
        visita_tecnica=categoria,
        consorcio=categoria,
        me_epp=categoria,
        documento_habilitacao=documento,
        atestado_tecnico=atestado,
        # Já juntados em `_dados_do_edital`.
        valor_estimado=lambda item: None,
        municipio_execucao=lambda item: None,
        subcontratacao=subcontratacao,
        qualificacao_pessoal=qualificacao,
        indice_contabil=indice,
        prazo_processo=prazo_processo,
        **dict.fromkeys(CAMPOS_RISCO, risco),
    )
    for item in achados:
        tratadores[item.achado.campo](item)

    por_codigo: dict[tuple[str, ...], str] = {}
    somas: dict[str, CategoriaEvidencia] = {}
    alternativa: CategoriaEvidencia | None = None
    condicionais: list[Sinal] = []
    for s in sinais:
        evidencia = CategoriaEvidencia(valor=s.valor, trecho=s.trecho, pagina=s.pagina)
        if s.tipo == "consorcio":
            categorias["consorcio"].append(evidencia)
            so_de_comunicado.discard(("consorcio",))  # o texto do edital também diz
            por_codigo[("consorcio",)] = s.valor
        elif s.tipo == "soma_em_consorcio" and _SOMA_CONDICIONAL.search(
            sem_acento(_colapsar(s.trecho))
        ):
            condicionais.append(s)
        elif s.tipo == "soma_em_consorcio":
            somas.setdefault(s.valor, evidencia)
        elif s.tipo == "alternativa_aos_indices" and alternativa is None:
            alternativa = evidencia
    consorcio = _juntar_categorias("consorcio", categorias["consorcio"])
    if consorcio is not None and consorcio.valor == "permitido" and not consorcio.conflito:
        for s in condicionais:
            somas.setdefault(
                s.valor, CategoriaEvidencia(valor=s.valor, trecho=s.trecho, pagina=s.pagina)
            )
    elif condicionais:
        logger.info("soma_condicional_sem_consorcio", extra={"campo": "soma_em_consorcio"})

    exigencias = Exigencias(
        atestados=list(atestados.values()),
        capital_social_minimo=_juntar_valores(monetarios["capital_social_minimo"]),
        patrimonio_liquido_minimo=_juntar_valores(monetarios["patrimonio_liquido_minimo"]),
        garantia_proposta_percentual=_juntar_valores(monetarios["garantia_proposta"]),
        garantia_contratual_percentual=_juntar_valores(monetarios["garantia_contratual"]),
        prazo_execucao_dias=_juntar_valores(monetarios["prazo_execucao"]),
        visita_tecnica=_juntar_categorias("visita_tecnica", categorias["visita_tecnica"]),
        consorcio=consorcio,
        me_epp=_juntar_categorias("me_epp", categorias["me_epp"]),
        documentos=list(documentos.values()),
        valor_estimado=dados.valor_estimado,
        orcamento_sigiloso=dados.orcamento_sigiloso,
        municipio_execucao=dados.municipio,
        subcontratacao=_juntar_subcontratacao(subcontratacoes),
        qualificacao_pessoal=list(qualificacoes.values()),
        indices_contabeis=[_juntar_indice(indices[nome]) for nome in INDICES if nome in indices],
        soma_em_consorcio=list(somas.values()),
        alternativa_aos_indices=alternativa,
        riscos=_juntar_riscos(riscos),
        prazos_processo=_juntar_prazos(prazos),
    )
    marcas: dict[tuple[str, ...], dict[str, str]] = {
        chave: {"origem": "comunicado"} for chave in so_de_comunicado
    }
    for chave, texto in _divergencias(achados, por_codigo).items():
        marcas[chave] = {"divergencia": texto}
    return _marcar(exigencias, marcas), descartados
