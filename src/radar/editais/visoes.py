"""Visões salvas da lista: um recorte com nome, do usuário (`sub`), como a preferência. Sem commit.

O nome: aparado, com cada sequência de espaços (tab e quebra de linha inclusive) reduzida a um
espaço, em NFC, de 1 a `NOME_VISAO_MAX` caracteres, sem caractere de controle e diferente de
`.` e `..` (o nome vai no caminho da URL, e o navegador resolve esses dois antes de pedir: a
visão não seria mais aberta nem apagada pela tela). Maiúsculas e
minúsculas não distinguem nomes ("Obras SP" e "obras sp" são a mesma visão); acento distingue
("Agua" e "Água" são duas). Quem decide é a `chave` (o nome em `casefold`), calculada aqui e não
no banco, para não depender da collation.

A consulta chega validada e normalizada por quem chama (a API, com as regras de
`GET /api/editais`); aqui só o tamanho é conferido. Consulta vazia vale: é a lista sem filtro.

O teto de `VISOES_MAX` é conferido antes de gravar, sem trava: duas gravações simultâneas do
mesmo usuário com nomes novos podem passar dele por uma. Não vale a trava: o teto existe para a
barra de abas não crescer sem fim, não como regra de negócio.
"""

import unicodedata
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from radar.editais.modelos import CONSULTA_VISAO_MAX, NOME_VISAO_MAX, VisaoSalva

VISOES_MAX = 10


class VisoesCheias(Exception):
    """O usuário já tem `VISOES_MAX` visões e a que chegou tem nome novo."""


@dataclass(frozen=True)
class Visao:
    nome: str
    consulta: str


def _aparar(nome: str) -> str:
    return unicodedata.normalize("NFC", " ".join(nome.split()))


def _chave(nome_aparado: str) -> str:
    return nome_aparado.casefold()


def normalizar_nome_visao(nome: str) -> str:
    """O nome como é gravado (regras no cabeçalho do módulo). ValueError, com mensagem para a
    tela, se ficar vazio, passar de `NOME_VISAO_MAX`, tiver caractere de controle ou for `.`
    ou `..`."""
    aparado = _aparar(nome)
    if not 1 <= len(aparado) <= NOME_VISAO_MAX:
        raise ValueError(f"o nome da visão tem de ter de 1 a {NOME_VISAO_MAX} caracteres")
    # Cc: controle (NUL, ESC...); Cs e Co: substituto solto e uso privado, que não são texto.
    if any(unicodedata.category(c) in ("Cc", "Cs", "Co") for c in aparado):
        raise ValueError("o nome da visão tem caractere inválido")
    if aparado in (".", ".."):
        raise ValueError("o nome da visão não pode ser só ponto (“.” ou “..”)")
    return aparado


def listar_visoes(sessao: Session, sub: str) -> list[Visao]:
    """As visões do usuário, da mais antiga para a mais nova (a ordem das abas)."""
    consulta = (
        select(VisaoSalva.nome, VisaoSalva.consulta)
        .where(VisaoSalva.sub == sub)
        .order_by(VisaoSalva.criada_em, VisaoSalva.chave)
    )
    return [Visao(nome, guardada) for nome, guardada in sessao.execute(consulta)]


def salvar_visao(sessao: Session, sub: str, nome: str, consulta: str, agora: datetime) -> Visao:
    """Grava a visão do usuário; com um nome que ele já tem, troca a consulta (e a grafia do
    nome) e mantém o lugar na ordem. O último a gravar vence. Sem commit.

    ValueError para nome fora das regras ou consulta acima de `CONSULTA_VISAO_MAX`.
    `VisoesCheias` se o nome é novo e o usuário já está no teto.
    """
    limpo = normalizar_nome_visao(nome)
    if len(consulta) > CONSULTA_VISAO_MAX:
        raise ValueError(f"a consulta da visão passa de {CONSULTA_VISAO_MAX} caracteres")
    chave = _chave(limpo)
    do_usuario = VisaoSalva.sub == sub
    existe = sessao.scalar(select(VisaoSalva.chave).where(do_usuario, VisaoSalva.chave == chave))
    if existe is None:
        total = sessao.scalar(select(func.count()).select_from(VisaoSalva).where(do_usuario))
        if (total or 0) >= VISOES_MAX:
            raise VisoesCheias
    # Upsert também quando `existe`: outra gravação pode ter apagado ou criado a linha no meio.
    sessao.execute(
        insert(VisaoSalva)
        .values(sub=sub, chave=chave, nome=limpo, consulta=consulta, criada_em=agora)
        .on_conflict_do_update(
            index_elements=["sub", "chave"], set_={"nome": limpo, "consulta": consulta}
        )
    )
    return Visao(limpo, consulta)


def apagar_visao(sessao: Session, sub: str, nome: str) -> None:
    """Apaga a visão do usuário com esse nome; a que não existe não é erro. Sem commit."""
    sessao.execute(
        delete(VisaoSalva).where(VisaoSalva.sub == sub, VisaoSalva.chave == _chave(_aparar(nome)))
    )
