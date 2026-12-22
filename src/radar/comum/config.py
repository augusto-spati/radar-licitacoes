import os
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# src/radar/comum/config.py -> raiz do repositório: o padrão não depende do cwd.
RAIZ_REPOSITORIO = Path(__file__).resolve().parents[3]


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RADAR_")

    database_url: str = "postgresql+psycopg://radar:radar@localhost:5432/radar"
    log_sql: bool = False
    # Na Lambda: escrita sem claims do JWT é 401 e a identidade fixa local é ignorada.
    exigir_identidade: bool = False
    # Critérios do filtro (linhas, UFs, modalidades). Na Lambda, aponte para o arquivo do pacote.
    config_filtro: Path = RAIZ_REPOSITORIO / "config" / "filtro.toml"
    # Pesos e regras da pontuação de aderência; sem valor, o `aderencia.toml` ao lado do
    # `config_filtro` (na Lambda, o do pacote).
    config_aderencia: Path | None = None
    # Serverless + Neon: sem pool no processo (o pooler do Neon cuida das conexões).
    db_nullpool: bool = False
    # Fila das mensagens da outbox: local (consome no processo) ou SQS.
    fila: Literal["local", "sqs"] = "local"
    fila_url: str | None = None
    fila_falhas_url: str | None = None
    # Análise dos editais com IA (etapa 6).
    config_ia: Path = RAIZ_REPOSITORIO / "config" / "ia.toml"
    # Serviços-padrão do preço unitário (etapa 7b). Nas imagens, `RADAR_CONFIG_SERVICOS` aponta
    # para o config copiado (o pacote instalado não fica ao lado de config/).
    config_servicos: Path = RAIZ_REPOSITORIO / "config" / "servicos.toml"
    # O perfil do repositório só tem valores de exemplo; o real fica fora dele (arquivo local
    # ou s3://<bucket privado>/perfil/perfil.toml). O perfil gravado no banco tem precedência
    # sobre esta origem (`radar.analise.perfil_banco`).
    config_perfil: str = str(RAIZ_REPOSITORIO / "config" / "perfil.toml")
    # Catálogo fechado dos pontos contestáveis. Sem valor, o arquivo ao lado de `config_filtro`
    # (nas imagens o config/ inteiro é copiado para o mesmo lugar).
    config_contestaveis: Path | None = None
    ia_provedor: Literal["desligado", "bedrock"] = "desligado"
    # Pasta local ou s3://<bucket>/<prefixo>: PDFs e textos extraídos (fora do banco).
    documentos: str = str(Path.home() / ".radar" / "documentos")
    # Extração de PDF na análise: teto do prazo de um documento (o prazo é proporcional às
    # páginas) e o tempo dos documentos de um edital (downloads e extrações).
    prazo_extracao_max_s: float = Field(default=600.0, gt=0)
    orcamento_documentos_edital_s: float = Field(default=1200.0, gt=0)
    # Fila das janelas do PNCP (coletar_janela) e a DLQ dela.
    fila_janelas_url: str | None = None
    fila_janelas_falhas_url: str | None = None
    # Observabilidade: traces (X-Ray por OTLP) e métricas (EMF na Lambda, PutMetricData no
    # Fargate). Desligadas por padrão: notebook, CI e testes não falam com a AWS.
    telemetria: Literal["desligada", "xray"] = "desligada"
    metricas: Literal["desligada", "emf", "cloudwatch"] = "desligada"
    traces_fracao: float = Field(default=1.0, ge=0.0, le=1.0)
    # Resumo diário por e-mail. Os e-mails nunca ficam no repositório (ele é público): chegam
    # por variável de ambiente, que a agenda do Terraform preenche a partir do terraform.tfvars
    # (não versionado), como o remetente do login. Destinatários separados por vírgula.
    resumo_destinatarios: str = ""
    resumo_remetente: str | None = None
    # Endereço do painel (o site do CloudFront), para os links do e-mail e da agenda.
    url_painel: str | None = None
    # Quem grava o perfil da empresa pela tela: e-mails separados por vírgula. Vazio: qualquer
    # usuário logado. Como os outros e-mails, vem do terraform.tfvars, nunca do repositório.
    editores_perfil: str = ""

    def destinatarios_do_resumo(self) -> list[str]:
        """Os destinatários em minúsculas, sem repetição e na ordem dada."""
        vistos: list[str] = []
        for parte in self.resumo_destinatarios.split(","):
            email = parte.strip().lower()
            if email and email not in vistos:
                vistos.append(email)
        return vistos

    def editores_do_perfil(self) -> frozenset[str]:
        """Os e-mails que gravam o perfil, em minúsculas e aparados; vazio = todos os logados."""
        return frozenset(
            email for parte in self.editores_perfil.split(",") if (email := parte.strip().lower())
        )

    def pode_editar_perfil(self, email: str) -> bool:
        """Sem lista de editores, todo logado edita; com ela, só quem está nela (sem
        diferenciar maiúsculas nem espaços em volta)."""
        editores = self.editores_do_perfil()
        return not editores or email.strip().lower() in editores


def obter_config() -> Config:
    return Config()


def regiao_aws() -> str:
    """Região do processo (Lambda e ECS definem `AWS_REGION`); padrão, a do projeto."""
    return os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-2"
