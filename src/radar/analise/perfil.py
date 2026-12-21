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

from pydantic import BaseModel, Field, field_validator, model_validator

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


class AtestadoPerfil(BaseModel):
    # O serviço atestado, como a tela mostra.
    descricao: str
    # Palavras (sem acento, minúsculas) que casam com a descrição exigida no edital.
    termos: list[str]
    quantidade: Decimal
    unidade: str

    @field_validator("descricao")
    @classmethod
    def _descricao(cls, descricao: str) -> str:
        if not descricao.strip():
            raise ValueError("diga qual é o serviço do atestado")
        return descricao


class BasePerfil(BaseModel):
    """Base de operação: município e UF (coordenadas da tabela do IBGE) ou lat/lon."""

    nome: str
    municipio: str | None = None
    uf: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    raio_km: float | None = Field(default=None, gt=0)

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
    linhas: dict[str, Annotated[float, Field(ge=0, le=1)]] = {}
    # Sobrescreve seções de config/aderencia.toml (frações finas, limites, exceções), por
    # exemplo `[aderencia.ajustes.habilitacao] apto_em_consorcio = 0.8`.
    ajustes: dict[str, dict[str, Any]] = {}
    bases: list[BasePerfil] = []
    raio_km: float | None = Field(default=None, gt=0)
    # Faixa preferida para ir sozinha e teto em consórcio, em reais.
    valor_min: Decimal | None = None
    valor_max: Decimal | None = None
    valor_consorcio_max: Decimal | None = None
    tipos_cliente: list[
        Literal[
            "estatal_saneamento", "autarquia_saneamento", "consorcio_publico", "prefeitura", "outro"
        ]
    ] = []

    @field_validator("ajustes")
    @classmethod
    def _ajustes(cls, ajustes: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        desconhecidas = sorted(set(ajustes) - set(SECOES_ADERENCIA))
        if desconhecidas:
            raise ValueError(f"seção de ajuste desconhecida: {', '.join(desconhecidas)}")
        return ajustes

    @field_validator("pesos")
    @classmethod
    def _pesos(cls, pesos: dict[str, float]) -> dict[str, float]:
        desconhecidos = sorted(set(pesos) - set(CRITERIOS_ADERENCIA))
        if desconhecidos:
            raise ValueError(f"peso de critério desconhecido: {', '.join(desconhecidos)}")
        if any(p < 0 for p in pesos.values()):
            raise ValueError("peso negativo")
        return pesos


class IndicesPerfil(BaseModel):
    """Índices contábeis do último balanço (`[empresa.indices_contabeis]`); todos opcionais."""

    lg: Decimal | None = None  # liquidez geral
    lc: Decimal | None = None  # liquidez corrente
    sg: Decimal | None = None  # solvência geral
    eg: Decimal | None = None  # endividamento geral


def _ponto_invalido(valor: Any, caminho: str) -> str | None:
    """ "<caminho>: <frase>" do primeiro texto (valor ou chave) com caractere que o banco não
    guarda (`radar.comum.texto_livre`) ou do primeiro número não finito; None se não há. O JSONB
    recusa os dois, e a recusa do banco seria um erro 500."""
    if isinstance(valor, str):
        return f"{caminho}: {FRASE_CARACTERE_INVALIDO}" if tem_caractere_invalido(valor) else None
    if isinstance(valor, float):
        return None if math.isfinite(valor) else f"{caminho}: número inválido"
    if isinstance(valor, dict):
        for chave, item in valor.items():
            # Chave ruim: o caminho para no dicionário (a chave não é mostrável).
            if isinstance(chave, str) and tem_caractere_invalido(chave):
                return f"{caminho}: {FRASE_CARACTERE_INVALIDO}"
            achado = _ponto_invalido(item, f"{caminho}.{chave}" if caminho else str(chave))
            if achado:
                return achado
    elif isinstance(valor, list | tuple):
        for indice, item in enumerate(valor):
            achado = _ponto_invalido(item, f"{caminho}.{indice}" if caminho else str(indice))
            if achado:
                return achado
    return None


class DadosPerfil(BaseModel):
    """O perfil sem `exemplo`: o que a tela edita, a API devolve e o banco guarda."""

    porte: Literal["me", "epp", "demais"]
    capital_social: Decimal | None = Field(default=None, ge=0)
    # Sem mínimo: patrimônio líquido negativo existe (passivo a descoberto).
    patrimonio_liquido: Decimal | None = None
    garantia_maxima_percentual: Decimal
    faz_visita_tecnica: bool
    depende_de_consorcio: bool
    documentos: list[str]
    atestados: list[AtestadoPerfil] = []
    uf_sede: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    valor_maximo_obra: Decimal | None = None
    aderencia: AderenciaPerfil | None = None
    # Opcionais (frente ia-campos). Sem o dado, a exigência correspondente dá `verificar`.
    indices_contabeis: IndicesPerfil = IndicesPerfil()
    # Quanto do contrato a empresa precisa subcontratar, em % (0 = executa tudo sozinha).
    subcontratacao_percentual: Decimal | None = Field(default=None, ge=0, le=100)
    # Itens de QUALIFICACOES que a empresa cumpre (CREA, ABENDI, responsável técnico...).
    qualificacoes: list[str] | None = None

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
    return Perfil.model_validate(empresa)
