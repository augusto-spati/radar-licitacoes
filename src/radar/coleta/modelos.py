import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from radar.comum import Base


class ColetaJanela(Base):
    __tablename__ = "coleta_janela"
    __table_args__ = (
        UniqueConstraint(
            "endpoint", "data_ini", "data_fim", "modalidade", name="uq_coleta_janela_chave"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint: Mapped[str] = mapped_column(Text)  # publicacao | atualizacao
    data_ini: Mapped[date] = mapped_column(Date)
    data_fim: Mapped[date] = mapped_column(Date)
    modalidade: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text)  # pendente | em_andamento | concluida | falha
    tentativas: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    erro: Mapped[str | None] = mapped_column(Text)
    paginas: Mapped[int] = mapped_column(Integer)
    registros: Mapped[int] = mapped_column(Integer)
    iniciada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    concluida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Checkpoint: a próxima página a pedir, avançada no mesmo commit de cada página.
    proxima_pagina: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # totalPaginas e totalRegistros da página 1, para a completude valer entre fatias.
    total_paginas: Mapped[int | None] = mapped_column(Integer)
    esperados: Mapped[int | None] = mapped_column(Integer)
    # Número da fatia: o fencing token da mensagem coletar_janela.
    lote: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Lease de quem coleta agora (o status em_andamento só diz "começada e não terminada").
    travada_por: Mapped[str | None] = mapped_column(Text)
    travada_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Fatias que terminaram em falha desde a última conclusão (o planejador desiste em 5).
    # `tentativas` conta reivindicações, inclusive continuações: fica como diagnóstico.
    falhas: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class ColetaRetrato(Base):
    """Uma leitura completa da lista de uma fonte de retrato (Sanepar, Compesa)."""

    __tablename__ = "coleta_retrato"
    __table_args__ = (
        CheckConstraint(
            "status IN ('em_andamento', 'concluido', 'falha')", name="ck_coleta_retrato_status"
        ),
        Index("ix_coleta_retrato_fonte_iniciado", "fonte", "iniciado_em"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    fonte: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)  # em_andamento | concluido | falha
    iniciado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    concluido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paginas: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    registros: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    erro: Mapped[str | None] = mapped_column(Text)
    processado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PaginaBruta(Base):
    """Página bruta de uma janela do PNCP (JSON) ou de um retrato (HTML, JS ou JSON)."""

    __tablename__ = "pagina_bruta"
    __table_args__ = (
        UniqueConstraint("janela_id", "numero_pagina", name="uq_pagina_bruta_janela_numero"),
        UniqueConstraint("retrato_id", "numero_pagina", name="uq_pagina_bruta_retrato_numero"),
        CheckConstraint(
            "(janela_id IS NULL) <> (retrato_id IS NULL)", name="ck_pagina_bruta_origem"
        ),
        CheckConstraint("formato IN ('json', 'html', 'js')", name="ck_pagina_bruta_formato"),
        CheckConstraint(
            "janela_id IS NULL OR formato = 'json'", name="ck_pagina_bruta_janela_json"
        ),
        CheckConstraint(
            "(formato = 'json' AND conteudo IS NOT NULL)"
            " OR (formato IN ('html', 'js') AND conteudo_texto IS NOT NULL)",
            name="ck_pagina_bruta_conteudo",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    janela_id: Mapped[int | None] = mapped_column(ForeignKey("coleta_janela.id"))
    retrato_id: Mapped[int | None] = mapped_column(ForeignKey("coleta_retrato.id"))
    numero_pagina: Mapped[int] = mapped_column(Integer)
    formato: Mapped[str] = mapped_column(Text, default="json", server_default="json")
    conteudo: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    conteudo_texto: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    coletada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    processada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TravaFonte(Base):
    """Lease que garante um único trabalho por fonte de cada vez (veja `coleta.trava`)."""

    __tablename__ = "trava_fonte"

    fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    dono: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    obtida_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class HistoricoCarga(Base):
    """Checkpoint da carga histórica: uma linha por UF, modalidade e mês (1º dia)."""

    __tablename__ = "historico_carga"
    __table_args__ = (
        UniqueConstraint("uf", "modalidade", "mes", name="uq_historico_carga_chave"),
        CheckConstraint(
            "status IN ('pendente', 'em_andamento', 'concluida', 'falha')",
            name="ck_historico_carga_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    uf: Mapped[str] = mapped_column(Text)
    modalidade: Mapped[int] = mapped_column(Integer)
    mes: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text)  # pendente | em_andamento | concluida | falha
    proxima_pagina: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    total_paginas: Mapped[int | None] = mapped_column(Integer)
    registros_lidos: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    registros_gravados: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    erro: Mapped[str | None] = mapped_column(Text)
    atualizada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AvisoDiario(Base):
    """Um aviso de contratação achado num diário oficial municipal (Querido Diário, CC-BY 4.0).

    Não é edital: é o sinal de que o município publicou algo (aviso, extrato, homologação,
    dispensa, ratificação) com um termo das linhas de serviço. `chave` deduplica o mesmo ato
    visto por linhas e rodadas diferentes; `edital_*` é o casamento com um edital já no banco
    (mesmo município e número, ou objeto parecido), refeito a cada rodada enquanto faltar.
    """

    __tablename__ = "aviso_diario"
    __table_args__ = (
        UniqueConstraint("chave", name="uq_aviso_diario_chave"),
        Index("ix_aviso_diario_data", "data_diario"),
        Index("ix_aviso_diario_uf", "uf"),
        Index("ix_aviso_diario_visto", "primeiro_visto_em"),
        CheckConstraint(
            "tipo IN ('aviso_licitacao', 'extrato_contrato', 'homologacao', 'dispensa', "
            "'ratificacao')",
            name="ck_aviso_diario_tipo",
        ),
        CheckConstraint(
            "casamento IS NULL OR casamento IN ('processo', 'modalidade', 'objeto')",
            name="ck_aviso_diario_casamento",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    chave: Mapped[str] = mapped_column(Text)
    territorio_ibge: Mapped[str] = mapped_column(Text)
    municipio: Mapped[str] = mapped_column(Text)
    uf: Mapped[str] = mapped_column(Text)
    data_diario: Mapped[date] = mapped_column(Date)
    linha: Mapped[str] = mapped_column(Text)
    termo: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text)
    excerto: Mapped[str] = mapped_column(Text)
    url_diario: Mapped[str] = mapped_column(Text)
    txt_url: Mapped[str | None] = mapped_column(Text)
    processo: Mapped[str | None] = mapped_column(Text)
    modalidade: Mapped[str | None] = mapped_column(Text)
    numero_modalidade: Mapped[str | None] = mapped_column(Text)
    # Número do contrato ou da ata (extrato sem processo).
    numero_contrato: Mapped[str | None] = mapped_column(Text)
    data_sessao: Mapped[date | None] = mapped_column(Date)
    objeto: Mapped[str | None] = mapped_column(Text)
    # Órgão de saneamento citado no ato ("saae", "daev"...) e CNPJs do ato: o casamento só
    # aceita edital do mesmo órgão.
    orgao: Mapped[str | None] = mapped_column(Text)
    cnpjs: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    edital_fonte: Mapped[str | None] = mapped_column(Text)
    edital_id_na_fonte: Mapped[str | None] = mapped_column(Text)
    casamento: Mapped[str | None] = mapped_column(Text)
    raspado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    primeiro_visto_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    visto_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
