"""Perfil da empresa (o do repositório só tem valores de exemplo).

O perfil real é dado privado da empresa e não vai para o repositório (público) nem para a
imagem: na nuvem ele fica no bucket privado de documentos (`s3://<bucket>/perfil/perfil.toml`)
e `RADAR_CONFIG_PERFIL` aponta para lá. Desde a migração 0035 o perfil também mora no banco
(`radar.analise.perfil_banco`, que diz qual dos dois vale): gravado pela tela, tem precedência
sobre essa origem. Trocou o perfil do arquivo, rode `radar recomparar`: os vereditos gravados
foram calculados com o perfil antigo (o do banco é recomparado pelo `radar analisar`).

`DadosPerfil` é o esquema único: valida o TOML, o JSON gravado no banco e o corpo da API (que o
expõe tipado no OpenAPI). `Perfil` só acrescenta `exemplo`, que nunca vem de fora do arquivo.
"""

import logging
import math
import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from radar.analise.exigencias import DOCUMENTOS, INDICES, QUALIFICACOES
from radar.comum.texto_livre import FRASE_CARACTERE_INVALIDO, tem_caractere_invalido

logger = logging.getLogger(__name__)

# Os critérios da pontuação de aderência (radar.editais.aderencia.CRITERIOS_ADERENCIA; a análise
# não importa `editais`: um teste confere que as duas listas são iguais).
CRITERIOS_ADERENCIA = (
    "linha_servico",
    "habilitacao",
    "valor",
    "cliente",
    "geografia",
    "duracao",
    "concorrencia",
)
# As seções de config/aderencia.toml que o perfil pode ajustar.
SECOES_ADERENCIA = (
    "linha_servico", "habilitacao", "valor", "cliente", "geografia", "duracao", "concorrencia",
    "portas", "confianca",
)  # fmt: skip


# Limites do perfil. Existem para a entrada absurda dar 422 na tela (e erro limpo na tarefa) em
# vez de estourar depois, na recomparação ou no banco; são folgados de propósito, para nenhum
# perfil plausível bater neles.
REAIS_MAX = 10**13  # dez trilhões de reais
INDICE_MAX = 10**6
QUANTIDADE_MAX = 10**12
RAIO_KM_MAX = 20000  # meia volta na Terra
PESO_MAX = 10**6
TEXTO_CURTO_MAX = 200  # nome, unidade, município, termo, chave
DESCRICAO_MAX = 2000
ATESTADOS_MAX = 500
TERMOS_MAX = 50
BASES_MAX = 100
LISTA_MAX = 50  # as demais listas e os dicionários de linhas
# Decimal: algarismos e expoente aceitos. "1e999999999" e "1e-999999999" são Decimal válidos, e
# formatar ou somar um deles consome memória sem fim.
DIGITOS_MAX = 30
EXPOENTE_MAX = 20
# `ajustes` é livre por dentro (sobrescreve config/aderencia.toml): chaves por seção, total de
# valores por seção e profundidade têm teto.
AJUSTE_CHAVES_MAX = 50
AJUSTE_VALORES_MAX = 500
# Profundidade máxima de qualquer ponto do perfil (o mais fundo legítimo é
# aderencia.ajustes.<seção>.<chave>.<subchave>, com folga).
PROFUNDIDADE_MAX = 8


def _decimal_sensato(valor: Decimal) -> Decimal:
    """Recusa o Decimal com algarismos ou expoente fora do razoável, antes de qualquer conta."""
    _, digitos, expoente = valor.as_tuple()
    if not isinstance(expoente, int) or len(digitos) > DIGITOS_MAX or abs(expoente) > EXPOENTE_MAX:
        raise ValueError("número inválido")
    return valor


_Sensato = AfterValidator(_decimal_sensato)
# Valor em reais que não pode ser negativo.
Reais = Annotated[Decimal, Field(ge=0, le=REAIS_MAX), _Sensato]
# Patrimônio líquido negativo existe (passivo a descoberto).
ReaisComSinal = Annotated[Decimal, Field(ge=-REAIS_MAX, le=REAIS_MAX), _Sensato]
Percentual = Annotated[Decimal, Field(ge=0, le=100), _Sensato]
Indice = Annotated[Decimal, Field(ge=-INDICE_MAX, le=INDICE_MAX), _Sensato]
TextoCurto = Annotated[str, Field(max_length=TEXTO_CURTO_MAX)]
RaioKm = Annotated[float, Field(gt=0, le=RAIO_KM_MAX)]


class AtestadoPerfil(BaseModel):
    # O serviço atestado, como a tela mostra.
    descricao: str = Field(max_length=DESCRICAO_MAX)
    # Palavras (sem acento, minúsculas) que casam com a descrição exigida no edital.
    termos: list[TextoCurto] = Field(max_length=TERMOS_MAX)
    # Zero vale (atestado sem quantidade a declarar); negativo, não.
    quantidade: Annotated[Decimal, Field(ge=0, le=QUANTIDADE_MAX), _Sensato]
    unidade: TextoCurto

    @field_validator("descricao")
    @classmethod
    def _descricao(cls, descricao: str) -> str:
        if not descricao.strip():
            raise ValueError("diga qual é o serviço do atestado")
        return descricao


class BasePerfil(BaseModel):
    """Base de operação: município e UF (coordenadas da tabela do IBGE) ou lat/lon."""

    nome: TextoCurto
    municipio: TextoCurto | None = None
    uf: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    raio_km: RaioKm | None = None

    @model_validator(mode="after")
    def _onde(self) -> "BasePerfil":
        tem_ponto = self.lat is not None and self.lon is not None
        if not tem_ponto and not (self.municipio and self.uf):
            raise ValueError(f"base {self.nome}: informe municipio e uf, ou lat e lon")
        return self


class AderenciaPerfil(BaseModel):
    """Bloco opcional `[aderencia]`: o que a pontuação 0-100 usa do perfil (tudo opcional)."""

    pesos: dict[str, float] = {}
    # Fração (0 a 1) de cada linha do filtro no critério linha de serviço.
    linhas: dict[TextoCurto, Annotated[float, Field(ge=0, le=1)]] = Field(
        default={}, max_length=LISTA_MAX
    )
    # Sobrescreve seções de config/aderencia.toml (frações finas, limites, exceções), por
    # exemplo `[aderencia.ajustes.habilitacao] apto_em_consorcio = 0.8`.
    ajustes: dict[str, dict[str, Any]] = {}
    bases: list[BasePerfil] = Field(default=[], max_length=BASES_MAX)
    raio_km: RaioKm | None = None
    # Faixa preferida para ir sozinha e teto em consórcio, em reais.
    valor_min: Reais | None = None
    valor_max: Reais | None = None
    valor_consorcio_max: Reais | None = None
    tipos_cliente: list[
        Literal[
            "estatal_saneamento", "autarquia_saneamento", "consorcio_publico", "prefeitura", "outro"
        ]
    ] = Field(default=[], max_length=LISTA_MAX)

    @field_validator("ajustes")
    @classmethod
    def _ajustes(cls, ajustes: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        desconhecidas = sorted(set(ajustes) - set(SECOES_ADERENCIA))
        if desconhecidas:
            raise ValueError(f"seção de ajuste desconhecida: {', '.join(desconhecidas)}")
        for secao, valores in ajustes.items():
            if len(valores) > AJUSTE_CHAVES_MAX or _valores(valores) > AJUSTE_VALORES_MAX:
                raise ValueError(f"ajuste grande demais em {secao}")
        return ajustes

    @field_validator("pesos")
    @classmethod
    def _pesos(cls, pesos: dict[str, float]) -> dict[str, float]:
        desconhecidos = sorted(set(pesos) - set(CRITERIOS_ADERENCIA))
        if desconhecidos:
            raise ValueError(f"peso de critério desconhecido: {', '.join(desconhecidos)}")
        if any(p < 0 for p in pesos.values()):
            raise ValueError("peso negativo")
        if any(p > PESO_MAX for p in pesos.values()):
            raise ValueError(f"peso acima de {PESO_MAX}")
        return pesos


class IndicesPerfil(BaseModel):
    """Índices contábeis do último balanço (`[empresa.indices_contabeis]`); todos opcionais."""

    lg: Indice | None = None  # liquidez geral
    lc: Indice | None = None  # liquidez corrente
    sg: Indice | None = None  # solvência geral
    eg: Indice | None = None  # endividamento geral


def _valores(valor: Any) -> int:
    """Quantos valores há dentro de `valor` (dicionários e listas contam os de dentro). Sem
    recursão: a profundidade já foi limitada por `_ponto_invalido`, mas a pilha não depende
    disso."""
    total = 0
    pilha = [valor]
    while pilha:
        atual = pilha.pop()
        total += 1
        if isinstance(atual, dict):
            pilha.extend(atual.values())
        elif isinstance(atual, list | tuple):
            pilha.extend(atual)
    return total


def _ponto_invalido(valor: Any, caminho: str, nivel: int = 0) -> str | None:
    """ "<caminho>: <frase>" do primeiro texto (valor ou chave) com caractere que o banco não
    guarda (`radar.comum.texto_livre`), do primeiro número não finito ou do primeiro ponto
    aninhado além de `PROFUNDIDADE_MAX`; None se não há. O JSONB recusa os dois primeiros (a
    recusa do banco seria um erro 500), e o terceiro para a descida antes de a pilha acabar."""
    if nivel > PROFUNDIDADE_MAX:
        return f"{caminho}: estrutura aninhada demais"
    if isinstance(valor, str):
        return f"{caminho}: {FRASE_CARACTERE_INVALIDO}" if tem_caractere_invalido(valor) else None
    if isinstance(valor, float):
        return None if math.isfinite(valor) else f"{caminho}: número inválido"
    if isinstance(valor, dict):
        for chave, item in valor.items():
            # Chave ruim: o caminho para no dicionário (a chave não é mostrável).
            if isinstance(chave, str) and tem_caractere_invalido(chave):
                return f"{caminho}: {FRASE_CARACTERE_INVALIDO}"
            achado = _ponto_invalido(
                item, f"{caminho}.{chave}" if caminho else str(chave), nivel + 1
            )
            if achado:
                return achado
    elif isinstance(valor, list | tuple):
        for indice, item in enumerate(valor):
            achado = _ponto_invalido(
                item, f"{caminho}.{indice}" if caminho else str(indice), nivel + 1
            )
            if achado:
                return achado
    return None


class DadosPerfil(BaseModel):
    """O perfil sem `exemplo`: o que a tela edita, a API devolve e o banco guarda."""

    porte: Literal["me", "epp", "demais"]
    capital_social: Reais | None = None
    patrimonio_liquido: ReaisComSinal | None = None
    garantia_maxima_percentual: Percentual
    faz_visita_tecnica: bool
    depende_de_consorcio: bool
    documentos: list[TextoCurto] = Field(max_length=LISTA_MAX)
    atestados: list[AtestadoPerfil] = Field(default=[], max_length=ATESTADOS_MAX)
    uf_sede: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    valor_maximo_obra: Reais | None = None
    aderencia: AderenciaPerfil | None = None
    # Opcionais (frente ia-campos). Sem o dado, a exigência correspondente dá `verificar`.
    indices_contabeis: IndicesPerfil = IndicesPerfil()
    # Quanto do contrato a empresa precisa subcontratar, em % (0 = executa tudo sozinha).
    subcontratacao_percentual: Percentual | None = None
    # Itens de QUALIFICACOES que a empresa cumpre (CREA, ABENDI, responsável técnico...).
    qualificacoes: list[TextoCurto] | None = Field(default=None, max_length=LISTA_MAX)

    @model_validator(mode="before")
    @classmethod
    def _sem_o_que_o_banco_nao_guarda(cls, bruto: Any) -> Any:
        achado = _ponto_invalido(bruto, "")
        if achado:
            raise ValueError(achado)
        return bruto

    @field_validator("documentos")
    @classmethod
    def _documentos(cls, documentos: list[str]) -> list[str]:
        invalidos = sorted(set(documentos) - set(DOCUMENTOS))
        if invalidos:
            raise ValueError(f"documentos desconhecidos no perfil: {', '.join(invalidos)}")
        return documentos

    @field_validator("qualificacoes")
    @classmethod
    def _qualificacoes(cls, qualificacoes: list[str] | None) -> list[str] | None:
        fora = sorted(set(qualificacoes or []) - set(QUALIFICACOES))
        if fora:
            raise ValueError(f"qualificações desconhecidas no perfil: {', '.join(fora)}")
        return qualificacoes


class Perfil(DadosPerfil):
    # Só o perfil de exemplo do repositório põe true; o painel avisa que o veredito é de exemplo.
    # Nunca vem da tela nem do banco: gravar pela API é sempre `exemplo = false`.
    exemplo: bool = False

    @classmethod
    def real(cls, dados: DadosPerfil) -> Self:
        """O perfil de trabalho a partir dos dados da tela ou do banco (nunca de exemplo)."""
        return cls.model_validate({**dados.model_dump(), "exemplo": False})


class PerfilInvalido(ValueError):
    """O perfil lido (arquivo, S3 ou banco) não passa na validação.

    A mensagem e `problemas` trazem só onde e de que tipo é cada problema (`loc` e `type` do
    pydantic), nunca o valor: o perfil é dado privado e esta exceção vai para o log da tarefa.
    Quem a levanta usa `from None`, porque o traceback do `ValidationError` leva `input_value`.
    """

    def __init__(self, origem: str, erro: ValidationError) -> None:
        self.problemas: list[tuple[str, str]] = [
            (".".join(str(parte) for parte in e["loc"]) or "(perfil)", e["type"])
            for e in erro.errors(include_input=False, include_context=False, include_url=False)
        ]
        lista = "; ".join(f"{onde} ({tipo})" for onde, tipo in self.problemas)
        super().__init__(f"perfil inválido ({origem}): {lista}")


def validar_perfil_lido[M: DadosPerfil](modelo: type[M], bruto: Any, origem: str) -> M:
    """`modelo.model_validate(bruto)` para perfil que não veio da tela: `PerfilInvalido`, sem o
    valor recusado, no lugar do `ValidationError`."""
    try:
        return modelo.model_validate(bruto)
    except ValidationError as erro:
        raise PerfilInvalido(origem, erro) from None


def dados_do_perfil(perfil: Perfil) -> DadosPerfil:
    """O perfil sem `exemplo`, para a tela e o banco."""
    return DadosPerfil.model_validate(perfil.model_dump(exclude={"exemplo"}))


def perfil_dos_dados(dados: DadosPerfil) -> Perfil:
    """O caminho de volta de `dados_do_perfil`; o resultado nunca é de exemplo."""
    return Perfil.real(dados)


def carregar_perfil(caminho: Path) -> Perfil:
    """Lê `[empresa]` e `[[atestados]]`; documento fora de DOCUMENTOS é erro (do `Perfil`)."""
    return ler_perfil(caminho.read_bytes())


def carregar_perfil_de(origem: str) -> Perfil:
    """`s3://<bucket>/<chave>` (bucket privado) ou um caminho de arquivo."""
    if not origem.startswith("s3://"):
        return carregar_perfil(Path(origem))
    from radar.analise.armazem import ArmazemS3

    bucket, _, chave = origem.removeprefix("s3://").partition("/")
    dados = ArmazemS3(bucket).ler(chave)
    if dados is None:
        raise FileNotFoundError(f"perfil ausente: {origem}")
    return ler_perfil(dados)


def ler_perfil(conteudo: bytes) -> Perfil:
    """O perfil a partir do texto TOML."""
    dados = tomllib.loads(conteudo.decode("utf-8"))
    empresa = dict(dados.get("empresa", {}))
    # Sem extra="forbid": o perfil privado não pode quebrar por campo a mais. Só os nomes no log.
    desconhecidos = sorted(set(empresa) - set(Perfil.model_fields))
    if desconhecidos:
        logger.warning("perfil_campo_desconhecido", extra={"campos": desconhecidos})
    empresa["atestados"] = dados.get("atestados", [])
    if "aderencia" in dados:
        empresa["aderencia"] = dados["aderencia"]
    # TOML lê 1000000 como int e 5.5 como float; Decimal(str()) evita lixo binário.
    for campo in (
        "capital_social",
        "patrimonio_liquido",
        "garantia_maxima_percentual",
        "valor_maximo_obra",
        "subcontratacao_percentual",
    ):
        if isinstance(empresa.get(campo), float):
            empresa[campo] = Decimal(str(empresa[campo]))
    indices = empresa.get("indices_contabeis")
    if isinstance(indices, dict):
        empresa["indices_contabeis"] = {
            nome: Decimal(str(valor)) if isinstance(valor, float) else valor
            for nome, valor in indices.items()
            if nome in INDICES
        }
    return validar_perfil_lido(Perfil, empresa, "arquivo")
