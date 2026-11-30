"""Tabelas do "Vai sair": itens do Plano de Contratações Anual (PCA) publicados no PNCP."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, Index, Integer, Numeric, Text, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from radar.comum import Base

# Por que o item entrou: termo de uma linha de serviço no texto, classificação de esgoto do
# catálogo (lista fechada de códigos), ou item de engenharia/obra de um órgão de água e esgoto
# (o PCA muitas vezes vem sem descrição, só com a classificação).
MOTIVOS: tuple[str, ...] = ("termo", "classificacao", "orgao_agua")
# Casamento com edital, refeito a cada rodada: `publicado` (objeto parecido de verdade) ou
# `possivel` (na dúvida: mostrado com link, nunca escondido).
CASAMENTOS: tuple[str, ...] = ("publicado", "possivel")


class PcaItem(Base):
    """Um item relevante do PCA de um órgão. Chave natural do PNCP: CNPJ, ano, sequencial, item.

    O PCA não traz UF nem município: vêm da unidade do item nos editais do órgão no radar ou,
    sem ela, do órgão quando todos os editais dele são de uma UF (e município) só; senão nulos
    ("UF desconhecida"). `publicado_*` é o edital do mesmo órgão que o casamento achou.
    """

    __tablename__ = "pca_item"
    __table_args__ = (
        CheckConstraint(
            "motivo IN (" + ", ".join(f"'{m}'" for m in MOTIVOS) + ")",
            name="ck_pca_item_motivo",
        ),
        CheckConstraint(
            "casamento IS NULL OR casamento IN (" + ", ".join(f"'{c}'" for c in CASAMENTOS) + ")",
            name="ck_pca_item_casamento",
        ),
        Index("ix_pca_item_data_desejada", "data_desejada"),
    )

    orgao_cnpj: Mapped[str] = mapped_column(Text, primary_key=True)
    ano: Mapped[int] = mapped_column(Integer, primary_key=True)
    sequencial: Mapped[int] = mapped_column(Integer, primary_key=True)
    numero_item: Mapped[int] = mapped_column(Integer, primary_key=True)
    orgao_nome: Mapped[str] = mapped_column(Text)
    codigo_unidade: Mapped[str | None] = mapped_column(Text)
    unidade_nome: Mapped[str | None] = mapped_column(Text)
    uf: Mapped[str | None] = mapped_column(Text)
    municipio: Mapped[str | None] = mapped_column(Text)
    descricao: Mapped[str | None] = mapped_column(Text)
    categoria: Mapped[str | None] = mapped_column(Text)
    classificacao: Mapped[str | None] = mapped_column(Text)
    valor_estimado: Mapped[Decimal | None] = mapped_column(Numeric)
    data_desejada: Mapped[date | None] = mapped_column(Date)
    data_inclusao: Mapped[datetime | None] = mapped_column(DateTime())
    data_atualizacao: Mapped[datetime | None] = mapped_column(DateTime())
    linhas: Mapped[list[str]] = mapped_column(ARRAY(Text))
    motivo: Mapped[str] = mapped_column(Text)
    casamento: Mapped[str | None] = mapped_column(Text)
    publicado_fonte: Mapped[str | None] = mapped_column(Text)
    publicado_id_na_fonte: Mapped[str | None] = mapped_column(Text)
    publicado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    visto_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    primeiro_visto_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PcaBusca(Base):
    """Quando o PCA de um órgão num ano foi lido: a rodada lê primeiro os nunca lidos.

    `vazias_seguidas`: leituras seguidas sem plano nenhum (204). Os itens só são apagados na
    segunda, para um 204 passageiro não sumir com o órgão.
    """

    __tablename__ = "pca_busca"

    orgao_cnpj: Mapped[str] = mapped_column(Text, primary_key=True)
    ano: Mapped[int] = mapped_column(Integer, primary_key=True)
    buscado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sequenciais: Mapped[int] = mapped_column(Integer)
    itens_lidos: Mapped[int] = mapped_column(Integer)
    itens_relevantes: Mapped[int] = mapped_column(Integer)
    vazias_seguidas: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
