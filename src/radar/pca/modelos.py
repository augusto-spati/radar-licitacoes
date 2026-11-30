"""Tabelas do "Vai sair": itens do Plano de Contratações Anual (PCA) publicados no PNCP."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, Index, Integer, Numeric, Text, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from radar.comum import Base

# Por que o item entrou: termo de uma linha de serviço no texto, classificação de saneamento
# do catálogo, ou item de engenharia/obra de um órgão de água e esgoto (o PCA muitas vezes vem
# sem descrição, só com a classificação).
MOTIVOS: tuple[str, ...] = ("termo", "classificacao", "orgao_agua")


class PcaItem(Base):
    """Um item relevante do PCA de um órgão. Chave natural do PNCP: CNPJ, ano, sequencial, item.

    O PCA não traz UF nem município: vêm do edital mais recente do mesmo órgão no radar (é de
    lá que sai a lista de órgãos consultados). `publicado_*` é o edital do mesmo órgão, com
    objeto parecido, que o casamento achou depois.
    """

    __tablename__ = "pca_item"
    __table_args__ = (
        CheckConstraint(
            "motivo IN (" + ", ".join(f"'{m}'" for m in MOTIVOS) + ")",
            name="ck_pca_item_motivo",
        ),
        Index("ix_pca_item_data_desejada", "data_desejada"),
    )

    orgao_cnpj: Mapped[str] = mapped_column(Text, primary_key=True)
    ano: Mapped[int] = mapped_column(Integer, primary_key=True)
    sequencial: Mapped[int] = mapped_column(Integer, primary_key=True)
    numero_item: Mapped[int] = mapped_column(Integer, primary_key=True)
    orgao_nome: Mapped[str] = mapped_column(Text)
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
    publicado_fonte: Mapped[str | None] = mapped_column(Text)
    publicado_id_na_fonte: Mapped[str | None] = mapped_column(Text)
    publicado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    visto_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    primeiro_visto_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PcaBusca(Base):
    """Quando o PCA de um órgão num ano foi lido: a rodada lê primeiro os nunca lidos."""

    __tablename__ = "pca_busca"

    orgao_cnpj: Mapped[str] = mapped_column(Text, primary_key=True)
    ano: Mapped[int] = mapped_column(Integer, primary_key=True)
    buscado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sequenciais: Mapped[int] = mapped_column(Integer)
    itens_lidos: Mapped[int] = mapped_column(Integer)
    itens_relevantes: Mapped[int] = mapped_column(Integer)
