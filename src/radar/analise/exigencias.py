"""O que o modelo devolve (achados) e o que o pipeline guarda (exigências)."""

from datetime import date
from decimal import Decimal
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

Campo = Literal[
    "atestado_tecnico",
    "capital_social_minimo",
    "patrimonio_liquido_minimo",
    "garantia_proposta",
    "garantia_contratual",
    "visita_tecnica",
    "consorcio",
    "me_epp",
    "prazo_execucao",
    "documento_habilitacao",
    "valor_estimado",
    "municipio_execucao",
    # Habilitação (entram no veredito).
    "subcontratacao",
    "qualificacao_pessoal",
    "indice_contabil",
    # Ficha de risco e caixa (informativos: nunca mudam o veredito).
    "pagamento",
    "penalidade",
    "mobilizacao",
    "exigencia_operacional",
    "reajuste",
    "criterio_julgamento",
    "modo_disputa",
    "prazo_processo",
    "bdi_referencia",
]
CAMPOS: tuple[str, ...] = get_args(Campo)

# Campos da ficha de risco e caixa: informativos, ficam em `Exigencias.riscos`.
CampoRisco = Literal[
    "pagamento",
    "penalidade",
    "mobilizacao",
    "exigencia_operacional",
    "reajuste",
    "criterio_julgamento",
    "modo_disputa",
    "bdi_referencia",
]
CAMPOS_RISCO: tuple[str, ...] = get_args(CampoRisco)

# Exigências do profissional (`qualificacao_pessoal`); o perfil lista as que a empresa cumpre.
QUALIFICACOES: tuple[str, ...] = (
    "registro_crea",
    "registro_cau",
    "certificacao_abendi",
    "outra_certificacao",
    "responsavel_tecnico",
    "vinculo_profissional",
)
INDICES: tuple[str, ...] = ("lg", "lc", "sg", "eg")
Operador = Literal[">=", ">", "<=", "<"]
TipoPrazo = Literal["impugnacao", "esclarecimento", "sessao", "visita_tecnica"]
TIPOS_PRAZO: tuple[str, ...] = get_args(TipoPrazo)
# Verificação cruzada (`verificacao.py`): um segundo modelo, de outra família, releu às cegas
# as páginas. "confirmada": o trecho dele existe no texto e o valor bate; "divergente": trecho
# válido com outro valor (a comparação dá `verificar`, o número fica); vazio: sem selo.
Verificacao = Literal["", "confirmada", "divergente"]

DOCUMENTOS: tuple[str, ...] = (
    "certidao_federal",
    "certidao_fgts",
    "certidao_trabalhista",
    "certidao_estadual",
    "certidao_municipal",
    "certidao_falencia",
    "balanco_patrimonial",
    "registro_conselho",
    "contrato_social",
    "declaracao_menor",
    # Piso de faturamento ou receita bruta, ou índice de rentabilidade ou lucratividade: não é
    # documento que a empresa tem ou não tem, mas fica aqui para chegar à regra de pontos
    # contestáveis (`faturamento_ou_rentabilidade`) sem depender de `outro`.
    "faturamento_ou_rentabilidade",
    "outro",
)
# Documentos que podem vir mais de uma vez com trechos diferentes (faturamento e
# rentabilidade são exigências distintas): a junção guarda um por trecho, não um por valor.
DOCUMENTOS_POR_TRECHO: frozenset[str] = frozenset({"faturamento_ou_rentabilidade"})


class Achado(BaseModel):
    """Um achado de um trecho, como o modelo devolve. A página não vem do modelo."""

    model_config = ConfigDict(extra="forbid")

    campo: Campo
    valor: str
    # O esquema enviado pede o campo sempre; no modo ferramenta alguns modelos o omitem quando
    # é nulo (sonda de 2026-11-26), e a ausência vale null.
    # NaN/infinito quebram a junção (max, conversão para Decimal): recusados.
    numero: float | None = Field(default=None, allow_inf_nan=False)
    unidade: str
    trecho: str

    @field_validator("numero")
    @classmethod
    def _negativo_vira_nulo(cls, valor: float | None) -> float | None:
        # Negativo não é exigência: perde só o número (dá `verificar`), não o trecho inteiro.
        return None if valor is not None and valor < 0 else valor


class RespostaExtracao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    achados: list[Achado]


_CHAVES_DESCARTADAS = {"title", "default", "description", "minimum", "maximum", "maxLength"}


def _limpar(no: Any, defs: dict[str, Any]) -> Any:
    if isinstance(no, list):
        return [_limpar(item, defs) for item in no]
    if not isinstance(no, dict):
        return no
    if "$ref" in no:
        return _limpar(defs[no["$ref"].rsplit("/", 1)[-1]], defs)
    if "anyOf" in no:
        tipos = [_limpar(opcao, defs) for opcao in no["anyOf"]]
        simples = [t["type"] for t in tipos if set(t) == {"type"}]
        if len(simples) != len(tipos):
            raise ValueError(f"união não suportada no esquema: {no['anyOf']}")
        return {"type": simples}
    limpo = {
        chave: _limpar(valor, defs)
        for chave, valor in no.items()
        if chave not in _CHAVES_DESCARTADAS and chave != "$defs"
    }
    if limpo.get("type") == "object":
        limpo["additionalProperties"] = False
        limpo["required"] = list(limpo["properties"])
    return limpo


def esquema_resposta() -> dict[str, Any]:
    """JSON Schema de `RespostaExtracao` nas regras do Bedrock.

    Sem `$ref`/`$defs`/`title`, todo objeto fechado e com todos os campos obrigatórios, um só
    nullable (`numero`).
    """
    bruto = RespostaExtracao.model_json_schema()
    esquema: dict[str, Any] = _limpar(bruto, bruto.get("$defs", {}))
    return esquema


class ValorEvidencia(BaseModel):
    numero: Decimal | None
    trecho: str
    pagina: int
    conflito: bool = False
    observacao: str = ""
    # O número citado não confere com o edital e foi zerado (`ancorar`): na junção com outro
    # trecho que tem número, vira conflito em vez de sumir.
    numero_sem_lastro: bool = False
    # Capital ou patrimônio exigido como % do valor estimado: o percentual do edital, ao lado
    # do `numero` já convertido em reais (nulo quando não há valor estimado).
    percentual: Decimal | None = None
    # "proposta": o percentual incide sobre o valor da proposta do licitante, que ainda não
    # existe. O `numero` é então o teto (proposta igual ao valor estimado), não o exigido, e a
    # comparação nunca dá `nao_atende` por ele. Vazio: sobre o valor estimado, ou valor em reais.
    base_percentual: str = ""
    # O teto do percentual sobre a proposta ou o lote foi calculado com o valor estimado tirado
    # do texto do edital (a fonte não publica o valor): pode ser o de um lote, não serve de teto.
    teto_do_edital: bool = False
    # "comunicado": o edital não traz o campo, o valor só consta de comunicado ou errata. A
    # comparação nunca dá `atende` por ele. Vazio: do edital.
    origem: str = ""
    # O comunicado diz uma coisa e o edital, outra ("comunicado (p. 3) diz 1; edital diz 1,5"):
    # o comunicado nunca substitui o edital sozinho, a comparação dá `verificar` com este texto.
    divergencia: str = ""
    # Verificação cruzada por um segundo modelo (`Verificacao`). Vazio: não verificado.
    verificacao: Verificacao = ""
    # Os valores diferentes que a junção achou (um por valor, com trecho e página), só com
    # `conflito`. A arbitragem (`arbitragem.py`) escolhe entre eles e nunca inventa outro.
    candidatos: list["ValorEvidencia"] = []
    # Conflito resolvido pela arbitragem: o motivo do 2º modelo (a comparação o mostra). Vazio:
    # não arbitrado.
    arbitragem: str = ""


class CategoriaEvidencia(BaseModel):
    valor: str
    trecho: str
    pagina: int
    conflito: bool = False
    # O trecho fala do assunto, mas não sustenta o valor com clareza (consórcio "vedado" sem
    # frase de vedação do consórcio em si): a comparação dá `verificar`, nunca `nao_atende`.
    duvida: bool = False
    # "comunicado": o edital não traz o campo, o valor só consta de comunicado ou errata. A
    # comparação nunca dá `atende` por ele. Vazio: do edital.
    origem: str = ""
    # O comunicado diz uma coisa e o edital, outra ("comunicado (p. 3) diz 1; edital diz 1,5"):
    # o comunicado nunca substitui o edital sozinho, a comparação dá `verificar` com este texto.
    divergencia: str = ""
    # Verificação cruzada por um segundo modelo (`Verificacao`). Vazio: não verificado.
    verificacao: Verificacao = ""
    # Os valores diferentes em conflito e o motivo da arbitragem (ver `ValorEvidencia`).
    candidatos: list["CategoriaEvidencia"] = []
    arbitragem: str = ""


class Atestado(BaseModel):
    descricao: str
    quantidade: Decimal | None
    unidade: str | None
    trecho: str
    pagina: int
    # A quantidade citada não confere com o edital e foi zerada: conferir, não "sem quantidade".
    quantidade_sem_lastro: bool = False
    # A descrição do modelo tinha palavra que o trecho não tem e foi trocada pela primeira
    # oração do trecho: o casamento por termo não dá `atende` por ela.
    descricao_sem_lastro: bool = False
    # Verificação cruzada por um segundo modelo (`Verificacao`). Vazio: não verificado.
    verificacao: Verificacao = ""


class Subcontratacao(CategoriaEvidencia):
    """`valor`: permitida, parcial ou vedada. `percentual_maximo`: o teto, quando o edital dá."""

    percentual_maximo: Decimal | None = None
    # O percentual citado não confere com o trecho e foi zerado: conferir.
    numero_sem_lastro: bool = False
    # Os candidatos de subcontratação guardam o teto de cada um.
    candidatos: list["Subcontratacao"] = []  # type: ignore[assignment]


class IndiceContabil(BaseModel):
    """Índice contábil exigido (LG, LC, SG ou EG): `operador` e `numero` do edital."""

    indice: str
    # Nulo: o operador devolvido contraria o sentido usual do índice (a comparação dá
    # `verificar`).
    operador: Operador | None
    numero: Decimal | None
    trecho: str
    pagina: int
    conflito: bool = False
    numero_sem_lastro: bool = False
    # "comunicado": o edital não traz o campo, o valor só consta de comunicado ou errata. A
    # comparação nunca dá `atende` por ele. Vazio: do edital.
    origem: str = ""
    # O comunicado diz uma coisa e o edital, outra ("comunicado (p. 3) diz 1; edital diz 1,5"):
    # o comunicado nunca substitui o edital sozinho, a comparação dá `verificar` com este texto.
    divergencia: str = ""
    # Verificação cruzada por um segundo modelo (`Verificacao`). Vazio: não verificado.
    verificacao: Verificacao = ""
    # Os valores diferentes em conflito e o motivo da arbitragem (ver `ValorEvidencia`).
    candidatos: list["IndiceContabil"] = []
    arbitragem: str = ""


class ItemRisco(BaseModel):
    """Um item da ficha de risco e caixa (pagamento, penalidade, mobilização...). Informativo."""

    campo: CampoRisco
    # Categoria fechada do campo, quando ele tem (mobilização: prazo, equipe...; reajuste: a
    # data-base; penalidade: multa ou rescisão). Vazio quando não se aplica.
    tipo: str = ""
    # Resumo curto do modelo (forma de pagamento, a penalidade, o índice de reajuste). O
    # lastro é o `trecho`; resumo com número que não está no trecho fica vazio.
    descricao: str = ""
    numero: Decimal | None = None
    unidade: str = ""
    trecho: str
    pagina: int
    conflito: bool = False
    numero_sem_lastro: bool = False


class PrazoProcesso(BaseModel):
    """Prazo do processo (impugnação, esclarecimento, sessão, visita). A data e a hora saem do
    trecho por código, nunca do modelo; `dias_antes` é o prazo relativo ("até 3 dias úteis
    antes da abertura")."""

    tipo: TipoPrazo
    data: date | None = None
    # "HH:MM", horário de Brasília (convenção dos editais).
    hora: str | None = None
    # Fim do período, só na visita técnica ("de 01/12 a 05/12").
    data_fim: date | None = None
    dias_antes: int | None = None
    dias_uteis: bool = False
    trecho: str
    pagina: int


class Exigencias(BaseModel):
    """Exigências de habilitação de um edital. `None` = o edital não trata disso (ou a extração
    não achou; o eval mede a diferença)."""

    atestados: list[Atestado] = []
    capital_social_minimo: ValorEvidencia | None = None
    patrimonio_liquido_minimo: ValorEvidencia | None = None
    garantia_proposta_percentual: ValorEvidencia | None = None
    garantia_contratual_percentual: ValorEvidencia | None = None
    prazo_execucao_dias: ValorEvidencia | None = None
    visita_tecnica: CategoriaEvidencia | None = None
    consorcio: CategoriaEvidencia | None = None
    me_epp: CategoriaEvidencia | None = None
    # O `valor` de cada um é um item de DOCUMENTOS.
    documentos: list[CategoriaEvidencia] = []
    # Dados do edital, não exigências: valem só quando a fonte não os publica (a Sanepar não
    # mostra valor nem município no site). `numero` em reais.
    valor_estimado: ValorEvidencia | None = None
    # Orçamento sigiloso (Lei 13.303, art. 34; Lei 14.133, art. 24) sem valor no texto.
    orcamento_sigiloso: CategoriaEvidencia | None = None
    # Município onde o objeto é executado, como o edital escreve (em `valor`).
    municipio_execucao: CategoriaEvidencia | None = None
    # Habilitação (entram no veredito).
    subcontratacao: Subcontratacao | None = None
    # O `valor` de cada um é um item de QUALIFICACOES.
    qualificacao_pessoal: list[CategoriaEvidencia] = []
    indices_contabeis: list[IndiceContabil] = []
    # O edital diz que, em consórcio, o patrimônio líquido (ou o capital) se comprova pela soma
    # das consorciadas. O `valor` é o campo somável (`patrimonio_liquido_minimo` ou
    # `capital_social_minimo`). Sai do texto por código (`sinais_do_texto`), não do modelo.
    soma_em_consorcio: list[CategoriaEvidencia] = []
    # O edital diz que quem fica abaixo do índice comprova patrimônio líquido ou capital mínimo
    # (art. 69 da Lei 14.133): índice fora do limite não elimina sozinho. Também sai do texto.
    alternativa_aos_indices: CategoriaEvidencia | None = None
    # Ficha de risco e caixa: informativa, nunca entra no veredito.
    riscos: list[ItemRisco] = []
    prazos_processo: list[PrazoProcesso] = []
