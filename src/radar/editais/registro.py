"""Gravação idempotente dos editais: registros brutos do PNCP e dicionários normalizados."""

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from sqlalchemy import (
    Boolean,
    ColumnElement,
    Table,
    bindparam,
    literal_column,
    select,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from sqlalchemy.sql.expression import ColumnClause

from radar.editais.modelos import (
    MODALIDADE_DISPENSA,
    MODO_DISPENSA_COM_DISPUTA,
    Edital,
    Fonte,
    Situacao,
)
from radar.editais.mudancas import (
    Diferenca,
    anexos_mudaram,
    diferencas,
    documentos_novos,
    gravar_mudancas,
    ler_anteriores,
)

logger = logging.getLogger(__name__)

FUSO = ZoneInfo("America/Sao_Paulo")
# Linhas por comando: ~22 colunas x 1000 fica bem abaixo do limite de 65535 parâmetros.
_LOTE = 1000
# Colunas que o ON CONFLICT não sobrescreve: `primeiro_visto_em` só na inserção; `mudou_em`
# só por `editais.mudancas`.
_SO_NA_INSERCAO = frozenset({"primeiro_visto_em", "mudou_em"})

# PNCP: 1 Divulgada, 2 Revogada, 3 Anulada, 4 Suspensa. Código desconhecido vira "outra".
_SITUACAO_PNCP: dict[int, Situacao] = {1: "aberta", 2: "encerrada", 3: "encerrada", 4: "outra"}


@dataclass
class ResultadoRegistro:
    inseridos: int = 0
    atualizados: int = 0
    ignorados: int = 0
    invalidos: int = 0


class Anexo(BaseModel):
    nome: str
    id: str


def _brasilia_sem_fuso(valor: datetime | None) -> datetime | None:
    """As datas dos editais ficam como horário de Brasília sem fuso (o formato do PNCP)."""
    if valor is None or valor.tzinfo is None:
        return valor
    return valor.astimezone(FUSO).replace(tzinfo=None)


class EditalNormalizado(BaseModel):
    """O edital no formato comum a todas as fontes. É o que entra no hash."""

    fonte: Fonte
    id_na_fonte: str = Field(min_length=1)
    objeto: str
    orgao_nome: str
    orgao_cnpj: str | None = None
    uf: str = Field(min_length=2, max_length=2)
    municipio: str | None = None
    modalidade_nome: str
    situacao_original: str
    situacao_normalizada: Situacao
    valor_estimado: Decimal | None = None
    data_publicacao: datetime | None = None
    data_abertura_proposta: datetime | None = None
    data_encerramento_proposta: datetime | None = None
    link_origem: str | None = None
    anexos: list[Anexo] = Field(default_factory=list)
    bruto: dict[str, Any]
    # Falso quando o coletor caiu para os dados da lista porque o detalhe falhou (Sanepar,
    # Caesb): prazo, modalidade, valor e anexos não são os do edital. Não entra no hash.
    detalhe_ok: bool = True

    @field_validator("data_publicacao", "data_abertura_proposta", "data_encerramento_proposta")
    @classmethod
    def _sem_fuso(cls, valor: datetime | None) -> datetime | None:
        return _brasilia_sem_fuso(valor)

    def para_linha(self) -> dict[str, Any]:
        """Linha da tabela `edital`, sem os campos só do PNCP (que ficam nulos)."""
        return {
            "fonte": self.fonte.value,
            "id_na_fonte": self.id_na_fonte,
            "objeto": self.objeto,
            "orgao_cnpj": self.orgao_cnpj,
            "orgao_nome": self.orgao_nome,
            "uf": self.uf,
            "municipio": self.municipio,
            "modalidade_id": None,
            "modalidade_nome": self.modalidade_nome,
            "situacao_id": None,
            "situacao_original": self.situacao_original,
            "situacao_normalizada": self.situacao_normalizada,
            "valor_estimado": self.valor_estimado,
            "data_publicacao": self.data_publicacao,
            "data_abertura_proposta": self.data_abertura_proposta,
            "data_encerramento_proposta": self.data_encerramento_proposta,
            "link_origem": self.link_origem,
            # Sem o detalhe a lista de anexos é desconhecida (nula), não vazia.
            "anexos": [a.model_dump() for a in self.anexos] if self.detalhe_ok else None,
            "detalhe_ausente": not self.detalhe_ok,
            "hash_conteudo": _hash(self.model_dump(exclude={"bruto", "detalhe_ok"})),
            "bruto": self.bruto,
        }


class _Orgao(BaseModel):
    cnpj: str
    razao_social: str = Field(alias="razaoSocial")

    @field_validator("razao_social")
    @classmethod
    def _sem_espacos(cls, valor: str) -> str:
        return valor.strip()


class _Unidade(BaseModel):
    uf_sigla: str | None = Field(default=None, alias="ufSigla")
    municipio_nome: str | None = Field(default=None, alias="municipioNome")


class RegistroPNCP(BaseModel):
    """Um registro da consulta de contratações do PNCP, já validado."""

    model_config = ConfigDict(populate_by_name=True)

    numero_controle_pncp: str = Field(alias="numeroControlePNCP", min_length=1)
    objeto: str = Field(alias="objetoCompra")
    orgao: _Orgao = Field(alias="orgaoEntidade")
    unidade: _Unidade | None = Field(default=None, alias="unidadeOrgao")
    modalidade_id: int = Field(alias="modalidadeId")
    modalidade_nome: str = Field(alias="modalidadeNome")
    situacao_id: int = Field(alias="situacaoCompraId")
    situacao_nome: str = Field(alias="situacaoCompraNome")
    valor_estimado: Decimal | None = Field(default=None, alias="valorTotalEstimado")
    data_publicacao: datetime = Field(alias="dataPublicacaoPncp")
    data_abertura_proposta: datetime | None = Field(default=None, alias="dataAberturaProposta")
    data_encerramento_proposta: datetime | None = Field(
        default=None, alias="dataEncerramentoProposta"
    )
    data_atualizacao: datetime = Field(alias="dataAtualizacaoGlobal")
    link_origem: str | None = Field(default=None, alias="linkSistemaOrigem")

    @model_validator(mode="before")
    @classmethod
    def _data_atualizacao_com_queda(cls, dados: Any) -> Any:
        if isinstance(dados, dict) and dados.get("dataAtualizacaoGlobal") is None:
            dados = {**dados, "dataAtualizacaoGlobal": dados.get("dataAtualizacao")}
        return dados

    def para_linha(self, bruto: dict[str, Any]) -> dict[str, Any]:
        # Linha montada à mão (e não via EditalNormalizado) porque a UF do PNCP pode faltar.
        linha = {
            "fonte": Fonte.pncp.value,
            "id_na_fonte": self.numero_controle_pncp,
            "objeto": self.objeto,
            "orgao_cnpj": self.orgao.cnpj,
            "orgao_nome": self.orgao.razao_social,
            "uf": self.unidade.uf_sigla if self.unidade else None,
            "municipio": self.unidade.municipio_nome if self.unidade else None,
            "modalidade_id": self.modalidade_id,
            "modalidade_nome": self.modalidade_nome,
            "situacao_id": self.situacao_id,
            "situacao_original": self.situacao_nome,
            "situacao_normalizada": _SITUACAO_PNCP.get(self.situacao_id, "outra"),
            "valor_estimado": self.valor_estimado,
            "data_publicacao": self.data_publicacao,
            "data_abertura_proposta": self.data_abertura_proposta,
            "data_encerramento_proposta": self.data_encerramento_proposta,
            "data_atualizacao": self.data_atualizacao,
            "link_origem": self.link_origem,
            "bruto": bruto,
        }
        # Mesmos campos do normalizado; a consulta do PNCP não lista anexos.
        campos = set(EditalNormalizado.model_fields) - {"bruto", "anexos", "detalhe_ok"}
        linha["hash_conteudo"] = _hash({c: linha[c] for c in campos} | {"anexos": []})
        return linha


def _valor_json(valor: object) -> str:
    if isinstance(valor, datetime):
        return valor.isoformat()
    if isinstance(valor, Decimal):
        return str(valor)
    raise TypeError(f"sem forma canônica para {type(valor).__name__}")


def _hash(conteudo: dict[str, Any]) -> str:
    """sha256 do JSON canônico (chaves ordenadas) dos campos normalizados e dos anexos.

    Não entra nada volátil (bruto, visto_em, data_atualizacao).
    """
    canonico = json.dumps(
        conteudo, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=_valor_json
    )
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


def _avisar_invalido(chave: object, erro: ValidationError) -> None:
    logger.warning(
        "registro_invalido",
        extra={
            "chave": str(chave),
            "motivo": "; ".join(
                f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in erro.errors()
            ),
        },
    )


def _dispensa_sem_disputa(bruto: dict[str, Any]) -> bool:
    """Dispensa do PNCP sem disputa: contratação direta já decidida, nunca oportunidade.

    Não é gravada: a dispensa é metade do volume do PNCP e só ~10% dela tem disputa (amostra
    de 26/11/2026). A com disputa (dispensa eletrônica) entra como qualquer edital.
    """
    return (
        bruto.get("modalidadeId") == MODALIDADE_DISPENSA
        and bruto.get("modoDisputaId") != MODO_DISPENSA_COM_DISPUTA
    )


def _validar_pncp(
    registros: list[dict[str, Any]], resultado: ResultadoRegistro
) -> dict[str, tuple[RegistroPNCP, dict[str, Any]]]:
    """Valida e deduplica o lote, mantendo o de data_atualizacao mais nova por chave."""
    vencedores: dict[str, tuple[RegistroPNCP, dict[str, Any]]] = {}
    for bruto in registros:
        if _dispensa_sem_disputa(bruto):
            resultado.ignorados += 1
            continue
        try:
            parsed = RegistroPNCP.model_validate(bruto)
        except ValidationError as erro:
            resultado.invalidos += 1
            _avisar_invalido(bruto.get("numeroControlePNCP"), erro)
            continue
        atual = vencedores.get(parsed.numero_controle_pncp)
        if atual is None:
            vencedores[parsed.numero_controle_pncp] = (parsed, bruto)
            continue
        resultado.ignorados += 1
        if parsed.data_atualizacao > atual[0].data_atualizacao:
            vencedores[parsed.numero_controle_pncp] = (parsed, bruto)
    return vencedores


type _CondicaoUpsert = Callable[[Any], ColumnElement[bool]]


type _Chave = tuple[str, str]


def _upsert(
    sessao: Session, linhas: list[dict[str, Any]], atualizar_se: _CondicaoUpsert
) -> tuple[set[_Chave], set[_Chave]]:
    """Upsert por (fonte, id_na_fonte), em lotes. Devolve as chaves inseridas e as atualizadas.

    `atualizar_se(excluded)` é o WHERE do ON CONFLICT: a linha existente só é sobrescrita
    quando ele é verdadeiro. A diferença entre o total e os gravados são os ignorados.
    """
    inseridas: set[_Chave] = set()
    atualizadas: set[_Chave] = set()
    for inicio in range(0, len(linhas), _LOTE):
        insercao = insert(Edital).values(linhas[inicio : inicio + _LOTE])
        colunas_novas: dict[str, ColumnClause[Any]] = {
            c.name: insercao.excluded[c.name]
            for c in Edital.__table__.columns
            if not c.primary_key and c.computed is None and c.name not in _SO_NA_INSERCAO
        }
        comando = insercao.on_conflict_do_update(
            index_elements=["fonte", "id_na_fonte"],
            set_=colunas_novas,
            where=atualizar_se(insercao.excluded),
        ).returning(
            Edital.fonte,
            Edital.id_na_fonte,
            literal_column("(xmax = 0)", Boolean).label("inserido"),
        )
        for fonte, id_na_fonte, inserido in sessao.execute(comando):
            (inseridas if inserido else atualizadas).add((fonte, id_na_fonte))
    return inseridas, atualizadas


def _contar(
    resultado: ResultadoRegistro, total: int, inseridas: set[_Chave], atualizadas: set[_Chave]
) -> None:
    resultado.inseridos = len(inseridas)
    resultado.atualizados = len(atualizadas)
    resultado.ignorados += total - len(inseridas) - len(atualizadas)


def _chave(linha: dict[str, Any]) -> _Chave:
    return (linha["fonte"], linha["id_na_fonte"])


def registrar(
    sessao: Session, registros: list[dict[str, Any]], agora: datetime | None = None
) -> ResultadoRegistro:
    """Grava registros brutos do PNCP. Vence o de dataAtualizacaoGlobal mais nova. Sem commit.

    Cada edital atualizado é comparado com o gravado (`editais.mudancas`). A consulta do PNCP
    não lista os arquivos: a diferença nos campos (prazo, situação, valor...) é o sinal de que
    pode haver retificação, e só ela marca a análise como desatualizada; a rodada de análise só
    chama a IA de novo se o hash dos documentos mudou.
    """
    resultado = ResultadoRegistro()
    validos = _validar_pncp(registros, resultado)
    if not validos:
        return resultado
    linhas = sorted((parsed.para_linha(bruto) for parsed, bruto in validos.values()), key=_chave)
    anteriores = ler_anteriores(sessao, (_chave(linha) for linha in linhas))
    inseridas, atualizadas = _upsert(
        sessao, linhas, lambda novo: Edital.data_atualizacao < novo.data_atualizacao
    )
    _contar(resultado, len(linhas), inseridas, atualizadas)
    mudancas = {
        _chave(linha): diferencas(anteriores[_chave(linha)], linha)
        for linha in linhas
        if _chave(linha) in atualizadas and _chave(linha) in anteriores
    }
    com_diferenca = {chave: lista for chave, lista in mudancas.items() if lista}
    gravar_mudancas(sessao, com_diferenca, agora or datetime.now(UTC), desatualizar=com_diferenca)
    return resultado


def registrar_normalizados(
    sessao: Session, registros: list[dict[str, Any]], agora: datetime | None = None
) -> ResultadoRegistro:
    """Grava editais já normalizados (fontes de retrato). Sem commit.

    Atualiza só quando o hash do conteúdo muda, com um log `edital_alterado` por edital
    (inserido ou igual não loga); `visto_em` é renovado em todos os válidos. No mesmo lote, a
    última ocorrência de uma chave vence (as anteriores contam como ignoradas).

    O atualizado é comparado com o gravado (`editais.mudancas`): campos e anexos novos. Anexo
    que entra ou sai marca a análise como desatualizada.

    Detalhe falho (`detalhe_ok` falso): o edital novo entra com `anexos` nulo e
    `detalhe_ausente`; o que já existe não é comparado nem sobrescrito (só `visto_em`, e a
    reabertura se a reconciliação o tinha fechado). Assim a volta do detalhe compara com o
    último estado completo, e o primeiro detalhe bom de um edital visto só pela lista vira a
    referência, sem gerar mudança.
    """
    resultado = ResultadoRegistro()
    vencedores: dict[tuple[str, str], EditalNormalizado] = {}
    for dados in registros:
        try:
            edital = EditalNormalizado.model_validate(dados)
        except ValidationError as erro:
            resultado.invalidos += 1
            _avisar_invalido(f"{dados.get('fonte')}~{dados.get('id_na_fonte')}", erro)
            continue
        chave = (edital.fonte.value, edital.id_na_fonte)
        if chave in vencedores:
            resultado.ignorados += 1
        vencedores[chave] = edital
    if not vencedores:
        return resultado

    visto_em = agora or datetime.now(UTC)
    mudou_em = _brasilia_sem_fuso(visto_em)
    anteriores = ler_anteriores(sessao, vencedores)
    degradados = {c for c, e in vencedores.items() if not e.detalhe_ok and c in anteriores}
    linhas = [
        e.para_linha() | {"visto_em": visto_em, "data_atualizacao": mudou_em}
        for c, e in sorted(vencedores.items())
        if c not in degradados
    ]
    inseridas, atualizadas = _upsert(
        sessao, linhas, lambda novo: Edital.hash_conteudo.is_distinct_from(novo.hash_conteudo)
    )
    _contar(resultado, len(vencedores), inseridas, atualizadas)
    for fonte, id_na_fonte in sorted(atualizadas):
        logger.info("edital_alterado", extra={"fonte": fonte, "id_na_fonte": id_na_fonte})
    _mudancas_normalizados(sessao, linhas, anteriores, atualizadas, visto_em)

    sem_mudanca = set(vencedores) - inseridas - atualizadas - degradados
    if sem_mudanca | degradados:
        sessao.execute(
            update(Edital)
            .where(tuple_(Edital.fonte, Edital.id_na_fonte).in_(sem_mudanca | degradados))
            .values(visto_em=visto_em)
        )
    if sem_mudanca:
        _guardar_anexos_ausentes(sessao, linhas, anteriores, sem_mudanca)
    if degradados:
        _reabrir_degradados(sessao, vencedores, anteriores, degradados, visto_em)
    return resultado


def _reabrir_degradados(
    sessao: Session,
    vencedores: dict[_Chave, EditalNormalizado],
    anteriores: dict[_Chave, dict[str, Any]],
    degradados: set[_Chave],
    agora: datetime,
) -> None:
    """Detalhe falho de edital que já existe: a linha gravada fica. Exceção: o que a
    reconciliação fechou (hash nulo) e voltou à lista é reaberto com a situação da lista; o hash
    continua nulo, e o próximo detalhe bom regrava e compara com o último estado completo."""
    mudancas: dict[_Chave, list[Diferenca]] = {}
    for chave in sorted(degradados):
        antes, novo = anteriores[chave], vencedores[chave]
        logger.info(
            "edital_detalhe_ausente_mantido", extra={"fonte": chave[0], "id_na_fonte": chave[1]}
        )
        fechado = antes["hash_conteudo"] is None and antes["situacao_normalizada"] == "encerrada"
        if not fechado or novo.situacao_normalizada == "encerrada":
            continue
        depois = {
            "situacao_original": novo.situacao_original,
            "situacao_normalizada": novo.situacao_normalizada,
        }
        sessao.execute(
            update(Edital)
            .where(Edital.fonte == chave[0], Edital.id_na_fonte == chave[1])
            .values(**depois, data_atualizacao=_brasilia_sem_fuso(agora))
        )
        mudancas[chave] = [d for d in diferencas(antes, antes | depois) if d.campo == "situacao"]
    gravar_mudancas(sessao, mudancas, agora)


def _mudancas_normalizados(
    sessao: Session,
    linhas: list[dict[str, Any]],
    anteriores: dict[_Chave, dict[str, Any]],
    atualizadas: set[_Chave],
    agora: datetime,
) -> None:
    mudancas: dict[_Chave, list[Diferenca]] = {}
    desatualizar: set[_Chave] = set()
    for linha in linhas:
        chave = _chave(linha)
        antes = anteriores.get(chave)
        # Gravado só com a lista (detalhe falho): o detalhe de agora é a referência.
        if chave not in atualizadas or antes is None or antes["detalhe_ausente"]:
            continue
        lista = diferencas(antes, linha) + documentos_novos(antes["anexos"], linha["anexos"])
        if lista:
            mudancas[chave] = lista
        if anexos_mudaram(antes["anexos"], linha["anexos"]):
            desatualizar.add(chave)
    gravar_mudancas(sessao, mudancas, agora, desatualizar=desatualizar)


def _guardar_anexos_ausentes(
    sessao: Session,
    linhas: list[dict[str, Any]],
    anteriores: dict[_Chave, dict[str, Any]],
    sem_mudanca: set[_Chave],
) -> None:
    """Edital igual, mas sem a lista de anexos guardada (gravado antes da 0020): guarda agora,
    para o próximo documento novo ser percebido. Uma vez por edital."""
    faltando = [
        {"b_fonte": linha["fonte"], "b_id": linha["id_na_fonte"], "b_anexos": linha["anexos"]}
        for linha in linhas
        if _chave(linha) in sem_mudanca
        and linha["anexos"] is not None
        and anteriores[_chave(linha)].get("anexos") is None
    ]
    if faltando:
        tabela = cast(Table, Edital.__table__)
        sessao.execute(
            update(tabela)
            .where(
                tabela.c.fonte == bindparam("b_fonte"), tabela.c.id_na_fonte == bindparam("b_id")
            )
            .values(anexos=bindparam("b_anexos", type_=tabela.c.anexos.type)),
            faltando,
        )


def reconciliar_retrato(
    sessao: Session,
    fonte: str,
    vistos: set[str],
    quando: datetime,
    rotulo: str = "saiu da lista",
) -> int:
    """Encerra os editais abertos ou em julgamento da fonte que saíram de um retrato completo.

    Só deve ser chamada depois de um retrato bem-sucedido. `rotulo` vira a situação original
    (a Compesa usa "fora da janela"). Loga `edital_saiu_da_lista` por edital. O hash é zerado
    para que o edital, se voltar à lista igual ao que era, seja regravado e reaberto. Sem commit.
    """
    if fonte == Fonte.pncp:
        raise ValueError("o pncp é coletado por janelas, não por retrato")
    condicoes = (
        Edital.fonte == fonte,
        Edital.situacao_normalizada.in_(["aberta", "em_julgamento"]),
        Edital.id_na_fonte.not_in(vistos),
    )
    situacao_antes = dict(
        sessao.execute(
            select(Edital.id_na_fonte, Edital.situacao_original)
            .where(*condicoes)
            .order_by(Edital.id_na_fonte)
            .with_for_update()
        ).all()
    )
    comando = (
        update(Edital)
        .where(*condicoes)
        .values(
            situacao_normalizada="encerrada",
            situacao_original=rotulo,
            hash_conteudo=None,
            data_atualizacao=_brasilia_sem_fuso(quando),
        )
        .returning(Edital.id_na_fonte)
    )
    encerrados = sorted(sessao.scalars(comando))
    gravar_mudancas(
        sessao,
        {
            (fonte, i): [Diferenca("situacao", situacao_antes.get(i), rotulo)]
            for i in encerrados
            if situacao_antes.get(i) != rotulo
        },
        quando,
        origem="reconciliacao",
    )
    for id_na_fonte in encerrados:
        logger.info(
            "edital_saiu_da_lista",
            extra={"fonte": fonte, "id_na_fonte": id_na_fonte, "rotulo": rotulo},
        )
    return len(encerrados)
