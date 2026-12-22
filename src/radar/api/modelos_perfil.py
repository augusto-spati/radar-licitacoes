"""Entrada e saída da API para o perfil da empresa.

`dados` é o `DadosPerfil` de `radar.analise` (o mesmo esquema que valida o TOML e o JSON do
banco), para o OpenAPI sair tipado campo a campo: não há segundo esquema aqui. `exemplo` não
existe nele; o que vier a mais no corpo é ignorado.

O 422 do `PUT /api/perfil` é uma frase em português no formato `"<campo>: <motivo>"`, com o
caminho do campo separado por pontos (`atestados.0.descricao`), e não a lista em inglês do
pydantic: `frase_de_validacao` traduz o primeiro erro.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import AwareDatetime, BaseModel

from radar.analise import AlteracaoPerfil, DadosPerfil, Pendencia, PerfilGravado
from radar.api.identidade import nome_de_exibicao
from radar.api.modelos import iso_com_fuso

DETALHE_SEM_PERMISSAO = "você não tem permissão para editar o perfil da empresa"
DETALHE_JSON_INVALIDO = "o corpo não é um JSON válido"
DETALHE_ALTERADO_POR_OUTRO = (
    "o perfil foi alterado por outra pessoa; recarregue a página antes de salvar"
)


class RecusaPerfilOut(BaseModel):
    # Uma frase em português; no 422, `"<campo>: <motivo>"`.
    detail: str


# O 403 e o 422 desta rota trazem `detail` em texto (o 422 padrão do FastAPI é uma lista).
RESPOSTAS_PUT_PERFIL: dict[int | str, dict[str, Any]] = {
    403: {"model": RecusaPerfilOut, "description": "Quem pede não é editor do perfil"},
    409: {"model": RecusaPerfilOut, "description": "O perfil mudou desde `alterado_em`"},
    422: {"model": RecusaPerfilOut, "description": "Campo inválido: `<campo>: <motivo>`"},
}


class PerfilIn(BaseModel):
    dados: DadosPerfil
    # Opcional: o `alterado_em` do perfil que a tela carregou. Se vier e o perfil gravado já for
    # outro, a resposta é 409 em vez de passar por cima da alteração de outra pessoa.
    alterado_em: AwareDatetime | None = None


class PerfilOut(BaseModel):
    # Nulo enquanto ninguém gravou (e a carga inicial do arquivo ainda não rodou).
    dados: DadosPerfil | None
    # Quem gravou por último (só a parte antes do `@`, ou "importado do arquivo") e quando.
    alterado_por: str | None
    alterado_em: str | None
    # Os vereditos dos editais ainda são do perfil anterior: a próxima análise recalcula.
    recalculo_pendente: bool
    # Quem está pedindo pode gravar (`RADAR_EDITORES_PERFIL`).
    pode_editar: bool


def perfil_out(gravado: PerfilGravado | None, pode_editar: bool) -> PerfilOut:
    if gravado is None:
        return PerfilOut(
            dados=None,
            alterado_por=None,
            alterado_em=None,
            recalculo_pendente=False,
            pode_editar=pode_editar,
        )
    return PerfilOut(
        dados=gravado.dados,
        alterado_por=nome_de_exibicao(gravado.alterado_por),
        alterado_em=iso_com_fuso(gravado.alterado_em),
        recalculo_pendente=gravado.recalculo_pendente,
        pode_editar=pode_editar,
    )


class AlteracaoPerfilOut(BaseModel):
    # Só quem (a parte antes do `@`) e quando: o histórico não devolve os dados.
    por: str
    em: str


def alteracao_perfil_out(alteracao: AlteracaoPerfil) -> AlteracaoPerfilOut:
    em = iso_com_fuso(alteracao.em)
    assert em is not None
    return AlteracaoPerfilOut(por=nome_de_exibicao(alteracao.por), em=em)


class PendenciaPerfilOut(BaseModel):
    # O campo da comparação da análise (`capital_social_minimo`, `atestados`, `indice_lg`...).
    campo: str
    rotulo: str
    # Quantos editais abertos têm o campo em "verificar" por algo que falta no perfil.
    editais: int


def pendencia_out(pendencia: Pendencia) -> PendenciaPerfilOut:
    return PendenciaPerfilOut(
        campo=pendencia.campo, rotulo=pendencia.rotulo, editais=pendencia.editais
    )


_LIMITES = {
    "greater_than_equal": ("ge", "tem de ser maior ou igual a {}"),
    "greater_than": ("gt", "tem de ser maior que {}"),
    "less_than_equal": ("le", "tem de ser menor ou igual a {}"),
    "less_than": ("lt", "tem de ser menor que {}"),
}
_NUMERO = "número inválido"
_DATA_HORA = "data e hora inválidas"
_FRASES = {
    "missing": "campo obrigatório",
    "decimal_parsing": _NUMERO,
    "decimal_type": _NUMERO,
    "decimal_max_digits": _NUMERO,
    "finite_number": _NUMERO,
    "float_parsing": _NUMERO,
    "float_type": _NUMERO,
    "int_parsing": _NUMERO,
    "int_type": _NUMERO,
    "int_from_float": _NUMERO,
    "bool_parsing": "use verdadeiro ou falso",
    "bool_type": "use verdadeiro ou falso",
    "string_type": "texto inválido",
    "string_pattern_mismatch": "formato inválido",
    "list_type": "lista inválida",
    "dict_type": "formato inválido",
    "model_type": "formato inválido",
    "model_attributes_type": "formato inválido",
    "datetime_type": _DATA_HORA,
    "datetime_parsing": _DATA_HORA,
    "datetime_from_date_parsing": _DATA_HORA,
    "datetime_object_invalid": _DATA_HORA,
    "timezone_aware": _DATA_HORA,
}


def _motivo(erro: Mapping[str, Any]) -> str:
    tipo = str(erro.get("type", ""))
    contexto = erro.get("ctx")
    contexto = contexto if isinstance(contexto, Mapping) else {}
    if tipo in _LIMITES:
        chave, frase = _LIMITES[tipo]
        return frase.format(contexto.get(chave))
    if tipo == "string_too_long":
        return f"no máximo {contexto.get('max_length')} caracteres"
    if tipo == "too_long":
        return f"no máximo {contexto.get('max_length')} itens"
    if tipo == "literal_error":
        # "'me', 'epp' or 'demais'" vira "me, epp, demais".
        esperado = str(contexto.get("expected", "")).replace("'", "").replace(" or ", ", ")
        return f"valor fora da lista ({esperado})"
    if tipo == "value_error":
        # Os validadores do perfil já falam português: a mensagem é a da exceção.
        causa = contexto.get("error")
        return str(causa) if causa is not None else "valor inválido"
    return _FRASES.get(tipo, "valor inválido")


def frase_de_validacao(erros: Sequence[Mapping[str, Any]]) -> str:
    """O primeiro erro de validação do corpo do `PUT /api/perfil` como `"<campo>: <motivo>"`.

    O caminho é o do campo dentro de `dados` (`atestados.0.descricao`); erro no próprio `dados`
    ou no corpo sai como `dados: ...`, salvo o do validador que já traz o caminho na mensagem
    (caractere inválido). Nunca repete o valor enviado.
    """
    if not erros:
        return "valor inválido"
    erro = erros[0]
    if erro.get("type") == "json_invalid":
        return DETALHE_JSON_INVALIDO
    local = [str(parte) for parte in erro.get("loc", ())]
    if local[:1] == ["body"]:
        local = local[1:]
    motivo = _motivo(erro)
    if local[:1] == ["dados"]:
        local = local[1:]
        if not local:
            return motivo if erro.get("type") == "value_error" else f"dados: {motivo}"
    return f"{'.'.join(local)}: {motivo}" if local else f"dados: {motivo}"
