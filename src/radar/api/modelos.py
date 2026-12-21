"""Formato de saída da API: datas ISO sem fuso (Brasília) e valores como string decimal."""

import re
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self, cast
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, StringConstraints, model_validator

from radar.analise import (
    ZIP_SEM_DOCUMENTO_UTIL,
    AnaliseLida,
    CampoRisco,
    ItemComparacao,
    SaudeIA,
    SituacaoItem,
    StatusDocumento,
    TipoPrazo,
    Veredito,
    conter,
    data_hora_iso,
    ler_ficha,
    medido,
    pagina_no_documento,
    veredito_dos_itens,
)
from radar.api.identidade import nome_de_exibicao
from radar.api.modelos_propostas import PropostaOut, propostas_out
from radar.coleta import AvisoDiario, FalhaColeta, ListaContratos, SaudeFonte
from radar.editais import (
    AcompanhamentoResumo,
    Aderencia,
    CampoMudanca,
    Concorrencia,
    Contestacao,
    ContratoVencido,
    EditalDetalhe,
    EditalResumo,
    Fonte,
    HistoricoOrgao,
    ListaTalvez,
    Mercado,
    MercadoDoEdital,
    MudancaLida,
    MunicipioMercado,
    OrigemHistorico,
    OrigemMudanca,
    Painel,
    Proposta,
    Situacao,
    TipoDocumento,
    TriagemResumo,
    id_publico,
)
from radar.pca import ItemVaiSair
from radar.precos import Abrangencia, LinhaABC, Origem, Referencia, TabelaCustos

FUSO = ZoneInfo("America/Sao_Paulo")


class EstadoTriagem(StrEnum):
    avaliando = "avaliando"
    participar = "participar"
    nao_vamos = "nao_vamos"


class FiltroTriagem(StrEnum):
    avaliando = "avaliando"
    participar = "participar"
    nao_vamos = "nao_vamos"
    sem = "sem"


class TriagemOut(BaseModel):
    estado: EstadoTriagem
    motivo: str | None
    # Só a parte antes do `@`: a API nunca devolve o e-mail de quem triou.
    alterado_por: str
    alterado_em: str


class TriagemIn(BaseModel):
    estado: EstadoTriagem
    motivo: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=200)] = None

    @model_validator(mode="after")
    def _motivo_so_em_nao_vamos(self) -> Self:
        if not self.motivo:
            self.motivo = None
        elif self.estado != EstadoTriagem.nao_vamos:
            raise ValueError("motivo só vale para nao_vamos")
        return self


class Criterio(StrEnum):
    """Critérios da prioridade (8c), na ordem padrão."""

    prazo = "prazo"
    aderencia = "aderencia"
    valor = "valor"
    local = "local"


class PreferenciasOut(BaseModel):
    prioridade: list[Criterio]
    # Os critérios que valem para o perfil agora (Prazo sempre), na ordem padrão.
    disponiveis: list[Criterio]


class PreferenciasIn(BaseModel):
    prioridade: list[Criterio]

    @model_validator(mode="after")
    def _permutacao_dos_quatro(self) -> Self:
        if len(self.prioridade) != len(Criterio) or set(self.prioridade) != set(Criterio):
            raise ValueError("prioridade deve trazer os quatro critérios, cada um uma vez")
        return self


def triagem_out(triagem: TriagemResumo) -> TriagemOut:
    alterado_em = iso_com_fuso(triagem.alterado_em)
    assert alterado_em is not None
    return TriagemOut(
        estado=EstadoTriagem(triagem.estado),
        motivo=triagem.motivo,
        alterado_por=nome_de_exibicao(triagem.alterado_por),
        alterado_em=alterado_em,
    )


MotivoPerda = Literal[
    "preco", "inabilitacao", "desclassificacao", "prazo_perdido", "cancelada", "outro"
]


class AcompanhamentoOut(BaseModel):
    """A etapa do edital depois de "Vamos participar". Sem ela (nulo), vale a da triagem."""

    etapa: Literal["proposta_enviada", "resultado"]
    # Só na etapa `resultado`.
    resultado: Literal["vencemos", "perdemos"] | None
    # Só em `perdemos`, e opcional.
    motivo: MotivoPerda | None
    observacao: str | None
    # Só a parte antes do `@`, como na triagem.
    alterado_por: str
    alterado_em: str


def acompanhamento_out(acompanhamento: AcompanhamentoResumo) -> AcompanhamentoOut:
    alterado_em = iso_com_fuso(acompanhamento.alterado_em)
    assert alterado_em is not None
    return AcompanhamentoOut(
        etapa=acompanhamento.etapa,  # type: ignore[arg-type]
        resultado=acompanhamento.resultado,  # type: ignore[arg-type]
        motivo=acompanhamento.motivo,  # type: ignore[arg-type]
        observacao=acompanhamento.observacao,
        alterado_por=nome_de_exibicao(acompanhamento.alterado_por),
        alterado_em=alterado_em,
    )


class OrdenarLista(StrEnum):
    """`prioridade`: a ordem dos critérios (`ordem=`). `aderencia`: maior nota primeiro, com a
    prioridade no desempate."""

    prioridade = "prioridade"
    aderencia = "aderencia"


class CriterioAderenciaOut(BaseModel):
    criterio: str
    rotulo: str
    pontos: int
    maximo: int
    motivo: str
    # Sem o dado (sem análise, sem valor, sem histórico...): vale o meio-termo da config.
    estimado: bool


class PortaAderenciaOut(BaseModel):
    """Porta que acendeu: muda o rótulo do edital, nunca o esconde."""

    chave: Literal["me_epp", "consorcio_vedado", "so_consorcio"]
    rotulo: str
    motivo: str
    # true: a empresa não entra (sozinha nem em consórcio) segundo o que foi extraído.
    fora: bool


class AderenciaOut(BaseModel):
    """Encaixe com a empresa, 0 a 100, sem IA, calculado na leitura (aderencia.toml + perfil)."""

    # A soma dos `pontos` dos critérios é esta nota; a dos `maximo`, 100.
    pontos: int
    criterios: list[CriterioAderenciaOut]
    portas: list[PortaAderenciaOut]
    # Quantos critérios foram estimados por falta de dado, e se são muitos.
    estimados: int
    baixa_confianca: bool


def aderencia_out(aderencia: Aderencia | None) -> AderenciaOut | None:
    if aderencia is None:
        return None
    return AderenciaOut(
        pontos=aderencia.pontos,
        criterios=[
            CriterioAderenciaOut(
                criterio=c.criterio,
                rotulo=c.rotulo,
                pontos=c.pontos,
                maximo=c.maximo,
                motivo=c.motivo,
                estimado=c.estimado,
            )
            for c in aderencia.criterios
        ],
        portas=[
            PortaAderenciaOut(chave=p.chave, rotulo=p.rotulo, motivo=p.motivo, fora=p.fora)  # type: ignore[arg-type]
            for p in aderencia.portas
        ],
        estimados=aderencia.estimados,
        baixa_confianca=aderencia.baixa_confianca,
    )


class EditalResumoOut(BaseModel):
    fonte: Fonte
    id_publico: str
    objeto: str
    orgao_nome: str
    uf: str | None
    municipio: str | None
    modalidade_id: int | None
    modalidade_nome: str
    valor_estimado: str | None
    data_encerramento_proposta: str | None
    link_origem: str | None
    linhas: list[str]
    veredito: Veredito | None
    motivo_verificar: str | None
    primeiro_visto_em: str | None
    triagem: TriagemOut | None
    # Prazo nulo de edital aberto cuja data a fonte sabe ter mudado (adiado sem a data nova):
    # o front mostra "data a confirmar".
    prazo_a_confirmar: bool = False
    # A fonte não traz valor estimado (ou município) e o que vem é o que a análise por IA tirou
    # do texto do edital.
    valor_do_edital: bool = False
    municipio_do_edital: bool = False
    # Sem valor estimado e o edital diz que o orçamento é sigiloso.
    orcamento_sigiloso: bool = False
    # Última mudança relevante que o radar percebeu (prazo, valor, objeto, modalidade, documento
    # novo, situação anormal), com fuso; nula se nunca houve. O selo "alterado" vale 7 dias.
    mudou_em: str | None = None
    # "Ver depois" valendo: o dia (AAAA-MM-DD, Brasília) em que o edital volta para a fila de
    # decisão; nulo sem adiamento ou com a data já alcançada. O adiado que encerra em até 7 dias
    # continua na fila (Decidir e `triagem=sem`) mesmo com a data aqui.
    adiado_ate: str | None = None
    # Etapa depois de "Vamos participar"; nula sem etapa gravada. Com ela a triagem não muda
    # (409): a etapa tem de ser desfeita antes. (`| None = None`: opcional no api.d.ts.)
    etapa: Literal["proposta_enviada", "resultado"] | None = None
    # Nulo quando a API está sem config/aderencia.toml (ou no painel, que não calcula).
    aderencia: AderenciaOut | None = None


class MudancaOut(BaseModel):
    """Uma mudança do edital. Datas sem fuso (Brasília, como as do edital); valor decimal em
    texto; em `documento_novo`, `valor_novo` é o nome do anexo e `tipo_documento` a classe tirada
    dele ou nula. `relevante` falso: ciclo normal (abertura → julgamento) ou fechamento pela
    reconciliação, que ficam no histórico sem acender o selo "alterado"."""

    momento: str
    campo: CampoMudanca
    valor_anterior: str | None
    valor_novo: str | None
    tipo_documento: TipoDocumento | None
    origem: OrigemMudanca
    relevante: bool


class EditalDetalheOut(EditalResumoOut):
    orgao_cnpj: str | None
    situacao_nome: str
    situacao_normalizada: Situacao
    data_publicacao: str | None
    data_abertura_proposta: str | None
    # Da mais nova para a mais velha.
    mudancas: list[MudancaOut] = []
    # Propostas de todas as proponentes (Sanepar, depois do resultado); vazio sem dados.
    proponentes: list[PropostaOut] = []
    # Etapa depois de "Vamos participar" (proposta enviada, resultado); nula sem etapa gravada.
    acompanhamento: AcompanhamentoOut | None = None


class ListaOut(BaseModel):
    atualizado_em: str | None
    perfil_exemplo: bool
    editais: list[EditalResumoOut]


class FiltroVeredito(StrEnum):
    apto = "apto"
    verificar = "verificar"
    inapto = "inapto"
    sem_analise = "sem_analise"


# Filtro "encerra em até N dias" da lista: o mesmo tipo na rota e na consulta das visões salvas.
EncerraEmDias = Annotated[int, Field(ge=0, le=365)]


class StatusOut(BaseModel):
    atualizado_em: str | None


def _iso(valor: datetime | None) -> str | None:
    return valor.isoformat() if valor else None


def iso_com_fuso(valor: datetime | None) -> str | None:
    """ISO 8601 com o deslocamento de Brasília (para `atualizado_em`)."""
    return valor.astimezone(FUSO).isoformat() if valor else None


def link_http(link: str | None) -> str | None:
    """Só um endereço http(s) vira link; vazio ou outro esquema sai nulo."""
    aparado = (link or "").strip()
    return aparado if aparado.lower().startswith(("https://", "http://")) else None


_PNCP = re.compile(r"^(\d{14})-\d+-(\d+)/(\d{4})$")
_SANEPAR = re.compile(r"^OE-(\d+)/(\d{2})$")
_COMPESA = "https://servicos.compesa.com.br/licitacoes-e-contratos/"
_DAE_JUNDIAI = "https://compraabertadae.jundiai.sp.gov.br/licitacoes/"
# A URL do detalhe depende do slug do órgão e do processo (só a lista o traz): sem ele, a página
# da Caesb que aponta para o Portal de Compras Públicas.
_CAESB = "https://www.caesb.df.gov.br/novo-portal-de-licitacoes/"


def link_reserva(fonte: str, id_na_fonte: str) -> str | None:
    """Link para quando a fonte não traz um `link_origem` http(s) válido.

    - PNCP: a página do edital, montada do número de controle (`cnpj-1-seq/ano`);
    - Sanepar: a página do detalhe (`OE-345/26` -> `/licitacao/detalhe/345/26`);
    - Compesa: a página de licitações (o link direto do processo ainda não é conhecido);
    - DAE Jundiaí: o Compra Aberta (a coleta sempre traz o link do detalhe; isto é só reserva);
    - Caesb: a página dela sobre o Portal de Compras Públicas (idem: a coleta traz o detalhe).
    """
    if fonte == Fonte.pncp:
        if m := _PNCP.match(id_na_fonte):
            return f"https://pncp.gov.br/app/editais/{m[1]}/{m[3]}/{int(m[2])}"
        return None
    if fonte == Fonte.sanepar:
        if m := _SANEPAR.match(id_na_fonte):
            return f"https://www.sanepar.com.br/licitacao/detalhe/{m[1]}/{m[2]}"
        return None
    if fonte == Fonte.compesa:
        return _COMPESA
    if fonte == Fonte.dae_jundiai:
        return _DAE_JUNDIAI
    if fonte == Fonte.caesb:
        return _CAESB
    return None


def resumo_out(edital: EditalResumo, aderencia: Aderencia | None = None) -> EditalResumoOut:
    return EditalResumoOut(
        fonte=Fonte(edital.fonte),
        id_publico=edital.id_publico,
        objeto=edital.objeto,
        orgao_nome=edital.orgao_nome,
        uf=edital.uf,
        municipio=edital.municipio,
        modalidade_id=edital.modalidade_id,
        modalidade_nome=edital.modalidade_nome,
        valor_estimado=None if edital.valor_estimado is None else str(edital.valor_estimado),
        data_encerramento_proposta=_iso(edital.data_encerramento_proposta),
        link_origem=link_http(edital.link_origem) or link_reserva(edital.fonte, edital.id_na_fonte),
        linhas=edital.linhas,
        veredito=edital.veredito,  # type: ignore[arg-type]
        motivo_verificar=edital.motivo_verificar,
        primeiro_visto_em=iso_com_fuso(edital.primeiro_visto_em),
        triagem=None if edital.triagem is None else triagem_out(edital.triagem),
        prazo_a_confirmar=edital.prazo_a_confirmar,
        valor_do_edital=edital.valor_do_edital,
        municipio_do_edital=edital.municipio_do_edital,
        orcamento_sigiloso=edital.orcamento_sigiloso,
        mudou_em=iso_com_fuso(edital.mudou_em),
        adiado_ate=None if edital.adiado_ate is None else edital.adiado_ate.isoformat(),
        etapa=edital.etapa,  # type: ignore[arg-type]
        aderencia=aderencia_out(aderencia),
    )


def mudanca_out(mudanca: MudancaLida) -> MudancaOut:
    momento = iso_com_fuso(mudanca.momento)
    assert momento is not None
    return MudancaOut(
        momento=momento,
        campo=mudanca.campo,
        valor_anterior=mudanca.valor_anterior,
        valor_novo=mudanca.valor_novo,
        tipo_documento=mudanca.tipo_documento,
        origem=mudanca.origem,
        relevante=mudanca.relevante,
    )


def detalhe_out(
    edital: EditalDetalhe,
    mudancas: list[MudancaLida] | None = None,
    proponentes: Sequence[Proposta] = (),
    aderencia: Aderencia | None = None,
    acompanhamento: AcompanhamentoResumo | None = None,
) -> EditalDetalheOut:
    return EditalDetalheOut(
        **resumo_out(edital, aderencia).model_dump(),
        orgao_cnpj=edital.orgao_cnpj,
        situacao_nome=edital.situacao_nome,
        situacao_normalizada=edital.situacao_normalizada,
        data_publicacao=_iso(edital.data_publicacao),
        data_abertura_proposta=_iso(edital.data_abertura_proposta),
        mudancas=[mudanca_out(m) for m in mudancas or []],
        proponentes=propostas_out(proponentes),
        acompanhamento=None if acompanhamento is None else acompanhamento_out(acompanhamento),
    )


AVISO_ANALISE = (
    "Exigências extraídas do edital por IA. Se a IA deixou passar alguma, ela não aparece aqui."
    " Confira cada item no trecho e na página indicados."
)


class ItemAnaliseOut(BaseModel):
    campo: str
    situacao: SituacaoItem
    exigido: str
    perfil: str
    motivo: str
    trecho: str | None
    # Título do documento (PDF) onde está o trecho e a página dentro dele.
    documento: str | None
    pagina: int | None
    # Verificação cruzada: "confirmada" (um 2º modelo releu às cegas e achou o mesmo valor),
    # "divergente" (o segundo modelo não confirma: o item já vem `verificar`) ou vazio.
    verificacao: Literal["", "confirmada", "divergente"] = ""
    # O campo tem acerto medido e aprovado (`[campos_medidos]` de config/ia.toml). `false`:
    # lido pela IA, ainda não conferido (pode ter erros); nunca vem `nao_atende`.
    medido: bool = True


class DocumentoAnaliseOut(BaseModel):
    titulo: str
    url: str
    # As páginas lidas. Na leitura parcial (`parcial`), `paginas_total` é quantas o PDF tem.
    paginas: int | None
    paginas_total: int | None
    status: StatusDocumento
    # O download funcionou (há o arquivo): `falha` com `baixado` é texto não extraído.
    baixado: bool
    # `nao_pdf` de um ZIP sem edital, termo de referência ou habilitação dentro.
    zip_sem_edital: bool


class RiscoOut(BaseModel):
    """Item da ficha "Riscos e pagamento": informativo, não entra no veredito."""

    campo: CampoRisco
    # Categoria do item quando o campo tem (multa, rescisao, prazo, equipe, gps...).
    tipo: str
    # Linha pronta em pt-BR ("medição mensal; prazo de 30 dias").
    texto: str
    numero: str | None
    unidade: str
    # O edital traz mais de um valor (critério de julgamento, modo de disputa).
    conflito: bool
    # O número que a IA citou não está no trecho: confira no trecho.
    numero_a_conferir: bool
    trecho: str
    documento: str | None
    pagina: int | None
    # Campo com acerto medido e aprovado; `false`: lido pela IA, ainda não conferido.
    medido: bool = True


class PrazoProcessoOut(BaseModel):
    """Prazo do processo, com datas ISO (base de um futuro .ics). `data` e `hora` saem do
    trecho do edital; `data_hora` junta as duas no horário de Brasília."""

    tipo: TipoPrazo
    # AAAA-MM-DD.
    data: str | None
    # HH:MM, horário de Brasília.
    hora: str | None
    # ISO 8601 com fuso (2026-12-10T09:30:00-03:00); só quando há data e hora.
    data_hora: str | None
    # Fim do período (visita técnica), AAAA-MM-DD.
    data_fim: str | None
    # Prazo relativo: dias antes da abertura ("até 3 dias úteis antes").
    dias_antes: int | None
    dias_uteis: bool
    trecho: str
    documento: str | None
    pagina: int | None
    # Campo com acerto medido e aprovado; `false`: lido pela IA, ainda não conferido.
    medido: bool = True


class ContestacaoOut(BaseModel):
    """ "A análise está errada": o que alguém da empresa apontou num ponto da análise. Ancorada
    no `campo` e no `trecho` (não na análise): continua aparecendo quando a análise é refeita.
    Não muda o veredito."""

    # O campo do item, do risco ou do prazo contestado (`capital_social_minimo`, `atestados`...).
    campo: str
    # O trecho do edital do ponto contestado (até 500 caracteres; vazio se o ponto não tem).
    trecho: str
    # `errado`: o que a análise leu não confere; `faltou`: o edital exige e ela não trouxe.
    tipo: Literal["errado", "faltou"]
    texto: str | None
    # Só a parte antes do `@`, como na triagem.
    por: str
    em: str


def contestacao_out(contestacao: Contestacao) -> ContestacaoOut:
    em = iso_com_fuso(contestacao.em)
    assert em is not None
    return ContestacaoOut(
        campo=contestacao.campo,
        trecho=contestacao.trecho,
        tipo=contestacao.tipo,  # type: ignore[arg-type]
        texto=contestacao.texto,
        por=nome_de_exibicao(contestacao.por),
        em=em,
    )


class AnaliseOut(BaseModel):
    id_publico: str
    modelo: str
    versao_prompt: str
    criada_em: str | None
    veredito: Veredito
    incompleta: bool
    aviso: str
    # Cobertura da leitura gravada na hora da análise: documentos com texto lido (`extraido`) de
    # quantos havia para ler (ZIP só com anexos que a análise não lê não conta). Nulos nas
    # análises anteriores à 0022. Lidos < disponíveis = leitura parcial.
    documentos_lidos: int | None
    documentos_disponiveis: int | None
    itens: list[ItemAnaliseOut]
    # Ficha de risco e caixa e prazos do processo: informativos, fora do veredito.
    riscos: list[RiscoOut]
    prazos_processo: list[PrazoProcessoOut]
    documentos: list[DocumentoAnaliseOut]
    # O que a empresa apontou como errado ou faltando nesta análise (da mais antiga para a mais
    # nova); vale para o edital, qualquer que seja a rodada da análise. `default_factory` (e não
    # `= []`): sem `default` no OpenAPI o campo sai opcional no api.d.ts, e o front que ainda
    # não o conhece continua compilando.
    contestacoes: list[ContestacaoOut] = Field(default_factory=list)


def _local(lida: AnaliseLida, pagina: object) -> tuple[str | None, int | None]:
    """A página gravada é a do texto juntado dos documentos; a API devolve a do PDF."""
    numero = pagina if isinstance(pagina, int) else None
    local = pagina_no_documento(lida.documentos, numero)
    return (None, numero) if local is None else (local[0].titulo, local[1])


def _item_out(item: ItemComparacao, lida: AnaliseLida) -> ItemAnaliseOut:
    documento, no_pdf = _local(lida, item.pagina)
    return ItemAnaliseOut.model_validate(
        {**item.model_dump(), "documento": documento, "pagina": no_pdf}
    )


def _itens_contidos(lida: AnaliseLida, medidos: frozenset[str]) -> list[ItemComparacao]:
    """Os itens gravados com o registro de campos medidos de agora: vale também para a
    análise gravada antes dele, sem esperar o `radar recomparar`."""
    gravados = [ItemComparacao.model_validate(i) for i in lida.analise.comparacao.get("itens", [])]
    return conter(gravados, medidos, lida.analise.exigencias)


def _ficha_out(
    lida: AnaliseLida, medidos: frozenset[str]
) -> tuple[list[RiscoOut], list[PrazoProcessoOut]]:
    riscos, prazos = ler_ficha(lida.analise.exigencias)
    riscos_out: list[RiscoOut] = []
    for lido in riscos:
        item = lido.item
        documento, pagina = _local(lida, item.pagina)
        riscos_out.append(
            RiscoOut(
                campo=item.campo,
                tipo=item.tipo,
                texto=lido.texto,
                numero=_decimal(item.numero),
                unidade=item.unidade,
                conflito=item.conflito,
                numero_a_conferir=item.numero_sem_lastro,
                trecho=item.trecho,
                documento=documento,
                pagina=pagina,
                medido=medido(item.campo, medidos),
            )
        )
    prazos_out: list[PrazoProcessoOut] = []
    for prazo in prazos:
        documento, pagina = _local(lida, prazo.pagina)
        prazos_out.append(
            PrazoProcessoOut(
                tipo=prazo.tipo,
                data=None if prazo.data is None else prazo.data.isoformat(),
                hora=prazo.hora,
                data_hora=data_hora_iso(prazo.data, prazo.hora),
                data_fim=None if prazo.data_fim is None else prazo.data_fim.isoformat(),
                dias_antes=prazo.dias_antes,
                dias_uteis=prazo.dias_uteis,
                trecho=prazo.trecho,
                documento=documento,
                pagina=pagina,
                medido=medido("prazo_processo", medidos),
            )
        )
    return riscos_out, prazos_out


def analise_out(
    lida: AnaliseLida, medidos: frozenset[str], contestacoes: Sequence[Contestacao] = ()
) -> AnaliseOut:
    """O veredito gravado, salvo `inapto` ou `apto` que um campo sem acerto medido decidia:
    esse vira `verificar` já na leitura (o `radar recomparar` regrava)."""
    analise = lida.analise
    riscos, prazos = _ficha_out(lida, medidos)
    itens = _itens_contidos(lida, medidos)
    veredito = analise.veredito
    if veredito in ("apto", "inapto") and veredito_dos_itens(itens, analise.incompleta) != veredito:
        veredito = "verificar"
    return AnaliseOut(
        documentos_lidos=analise.documentos_lidos,
        documentos_disponiveis=analise.documentos_disponiveis,
        id_publico=id_publico(analise.fonte, analise.id_na_fonte),
        modelo=analise.modelo,
        versao_prompt=analise.versao_prompt,
        criada_em=iso_com_fuso(analise.criada_em),
        veredito=veredito,  # type: ignore[arg-type]
        incompleta=analise.incompleta,
        aviso=AVISO_ANALISE,
        itens=[_item_out(i, lida) for i in itens],
        riscos=riscos,
        prazos_processo=prazos,
        documentos=[
            DocumentoAnaliseOut(
                titulo=d.titulo,
                url=d.url,
                paginas=d.paginas,
                paginas_total=d.paginas_total,
                status=d.status,  # type: ignore[arg-type]
                baixado=d.sha256 is not None,
                zip_sem_edital=d.status == "nao_pdf" and d.erro == ZIP_SEM_DOCUMENTO_UTIL,
            )
            for d in lida.documentos
        ],
        contestacoes=[contestacao_out(c) for c in contestacoes],
    )


def _decimal(valor: Decimal | None) -> str | None:
    return None if valor is None else str(valor)


class ContratacaoPassadaOut(BaseModel):
    id_publico: str
    objeto: str
    data: str | None
    situacao: str
    valor_estimado: str | None
    valor_homologado: str | None
    desconto: str | None
    parcial: bool
    vencedor_nome: str | None
    vencedor_porte: str | None
    # De onde veio o resultado: PNCP ou, para a Compesa (fora do PNCP), os dados abertos do
    # TCE-PE. Nesse caso `data` é a sessão de abertura e `id_publico` não é edital do radar.
    origem: OrigemHistorico


class VencedorOut(BaseModel):
    nome: str
    porte: str | None
    vitorias: int
    # Nula com menos de 3 descontos; `descontos` é quantos entram nela.
    desconto_mediano: str | None
    descontos: int


class ReguaOut(BaseModel):
    linha: str | None
    uf: str | None
    faixa: str | None
    casos: int
    p25: str | None
    mediana: str | None
    p75: str | None
    poucos_casos: bool


class ContratoVencidoOut(BaseModel):
    id_publico: str
    orgao_nome: str
    data: str | None
    valor_homologado: str | None
    desconto: str | None
    origem: OrigemHistorico


class ConcorrenteOut(BaseModel):
    nome: str
    porte: str | None
    vitorias: int
    desconto_mediano: str | None  # nula com menos de 3 descontos
    descontos: int
    ultimo: ContratoVencidoOut


class IncumbenteOut(BaseModel):
    """Último vencedor do órgão numa linha do edital, de qualquer valor."""

    nome: str
    porte: str | None
    contrato: ContratoVencidoOut
    na_faixa: bool | None  # o estimado daquela contratação cabe nos ±50%? nulo sem faixa


class ConcentracaoOut(BaseModel):
    """Vitórias de empresa no órgão; participação e HHI só com 5 ou mais."""

    amostras: int
    pessoas_fisicas: int
    maiores: list[str]  # mais de um no empate
    maior_participacao: str | None
    hhi: str | None
    poucas_amostras: bool


class ConcorrenciaOut(BaseModel):
    """Quem costuma ganhar serviço parecido (linhas do edital, mesma UF, estimado ±50%)."""

    linhas: list[str]
    uf: str | None
    valor_minimo: str | None
    valor_maximo: str | None
    amostras: int
    pessoas_fisicas: int  # das amostras; não aparecem na lista
    poucas_amostras: bool  # menos de 3 contratações de empresa
    concorrentes: list[ConcorrenteOut]
    incumbente: IncumbenteOut | None
    concentracao: ConcentracaoOut


def _data_brasilia(data: datetime | None) -> str | None:
    # Data do resultado (com fuso) ou, sem ela, o encerramento (hora de Brasília sem fuso).
    if data is None:
        return None
    return (data.astimezone(FUSO) if data.tzinfo else data.replace(tzinfo=FUSO)).isoformat()


def _contrato_vencido_out(c: ContratoVencido) -> ContratoVencidoOut:
    return ContratoVencidoOut(
        id_publico=c.id_publico,
        orgao_nome=c.orgao_nome,
        data=_data_brasilia(c.data),
        valor_homologado=_decimal(c.valor_homologado),
        desconto=_decimal(c.desconto),
        origem=c.origem,
    )


def concorrencia_out(c: Concorrencia) -> ConcorrenciaOut:
    k = c.concentracao
    return ConcorrenciaOut(
        linhas=c.linhas,
        uf=c.uf,
        valor_minimo=_decimal(c.valor_minimo),
        valor_maximo=_decimal(c.valor_maximo),
        amostras=c.amostras,
        pessoas_fisicas=c.pessoas_fisicas,
        poucas_amostras=c.poucas_amostras,
        concorrentes=[
            ConcorrenteOut(
                nome=v.nome,
                porte=v.porte,
                vitorias=v.vitorias,
                desconto_mediano=_decimal(v.desconto_mediano),
                descontos=v.descontos,
                ultimo=_contrato_vencido_out(v.ultimo),
            )
            for v in c.concorrentes
        ],
        incumbente=(
            None
            if c.incumbente is None
            else IncumbenteOut(
                nome=c.incumbente.nome,
                porte=c.incumbente.porte,
                contrato=_contrato_vencido_out(c.incumbente.contrato),
                na_faixa=c.incumbente.na_faixa,
            )
        ),
        concentracao=ConcentracaoOut(
            amostras=k.amostras,
            pessoas_fisicas=k.pessoas_fisicas,
            maiores=k.maiores,
            maior_participacao=_decimal(k.maior_participacao),
            hhi=_decimal(k.hhi),
            poucas_amostras=k.poucas_amostras,
        ),
    )


class HistoricoOut(BaseModel):
    orgao_cnpj: str | None
    orgao_nome: str
    contagens: dict[str, int]
    total: int
    ultimas: list[ContratacaoPassadaOut]
    vencedores: list[VencedorOut]
    reguas: list[ReguaOut]
    # `lei_13303` (estatal), `lei_14133` (administração direta, autarquia) ou `nao_identificado`.
    regime: Literal["lei_13303", "lei_14133", "nao_identificado"]
    limite_inexequivel: str
    # Dossiê de concorrência (sem IA); nulo só em resposta montada sem ele.
    concorrencia: ConcorrenciaOut | None


def historico_out(historico: HistoricoOrgao) -> HistoricoOut:
    return HistoricoOut(
        orgao_cnpj=historico.orgao_cnpj,
        orgao_nome=historico.orgao_nome,
        contagens=historico.contagens,
        total=historico.total,
        ultimas=[
            ContratacaoPassadaOut(
                id_publico=c.id_publico,
                objeto=c.objeto,
                # A data é o encerramento da proposta, hora de Brasília sem fuso no banco.
                data=None if c.data is None else c.data.replace(tzinfo=FUSO).isoformat(),
                situacao=c.situacao,
                valor_estimado=_decimal(c.valor_estimado),
                valor_homologado=_decimal(c.valor_homologado),
                desconto=_decimal(c.desconto),
                parcial=c.parcial,
                vencedor_nome=c.vencedor_nome,
                vencedor_porte=c.vencedor_porte,
                origem=c.origem,
            )
            for c in historico.ultimas
        ],
        vencedores=[
            VencedorOut(
                nome=v.nome,
                porte=v.porte,
                vitorias=v.vitorias,
                desconto_mediano=_decimal(v.desconto_mediano),
                descontos=v.descontos,
            )
            for v in historico.vencedores
        ],
        reguas=[
            ReguaOut(
                linha=r.linha,
                uf=r.uf,
                faixa=r.faixa,
                casos=r.casos,
                p25=_decimal(r.p25),
                mediana=_decimal(r.mediana),
                p75=_decimal(r.p75),
                poucos_casos=r.poucos_casos,
            )
            for r in historico.reguas
        ],
        regime=historico.regime,
        limite_inexequivel=str(historico.limite_inexequivel),
        concorrencia=(
            None if historico.concorrencia is None else concorrencia_out(historico.concorrencia)
        ),
    )


class ReferenciaOut(BaseModel):
    servico: str
    rotulo: str
    linha: str
    material: str | None
    dn: int | None
    escopo: str | None
    faixa: str | None
    unidade: str
    # `uf`: todos os números da UF do edital; `outras_ufs`: não. Os de onde, em `ufs`.
    abrangencia: Abrangencia
    ufs: list[str]
    # De onde vem o estimado: TCE-PE (`tce_pe`) e/ou planilhas dos editais do PNCP
    # (`pncp_planilha`). O contratado é sempre do TCE-PE.
    origens: list[Origem]
    # Casos contam processos (mediana das medianas por processo); itens, só informação.
    processos_estimado: int
    itens_estimado: int
    mediana_estimado: str | None
    # Dispersão das medianas por processo do estimado: mínimo, P25, P75 e máximo.
    minimo_estimado: str | None
    p25_estimado: str | None
    p75_estimado: str | None
    maximo_estimado: str | None
    processos_contratado: int
    itens_contratado: int
    mediana_contratado: str | None
    # Estimado dos mesmos itens que têm contratado.
    mediana_estimado_contratados: str | None
    # 1 − contratado ÷ estimado (TCE-PE), mediana por processo; fração ("0.1800" = 18%).
    desconto_mediano: str | None
    # Menos de 3 processos do estimado.
    poucos_casos: bool
    data_base_inicio: str | None
    data_base_fim: str | None


class PrecosOut(BaseModel):
    uf: str | None
    referencias: list[ReferenciaOut]


def precos_out(uf: str | None, referencias: list[Referencia]) -> PrecosOut:
    return PrecosOut(
        uf=uf,
        referencias=[
            ReferenciaOut(
                servico=r.servico,
                rotulo=r.rotulo,
                linha=r.linha,
                material=r.material,
                dn=r.dn,
                escopo=r.escopo,
                faixa=r.faixa,
                unidade=r.unidade,
                abrangencia=r.abrangencia,
                ufs=list(r.ufs),
                origens=list(r.origens),
                processos_estimado=r.processos_estimado,
                itens_estimado=r.itens_estimado,
                mediana_estimado=_decimal(r.mediana_estimado),
                minimo_estimado=_decimal(r.minimo_estimado),
                p25_estimado=_decimal(r.p25_estimado),
                p75_estimado=_decimal(r.p75_estimado),
                maximo_estimado=_decimal(r.maximo_estimado),
                processos_contratado=r.processos_contratado,
                itens_contratado=r.itens_contratado,
                mediana_contratado=_decimal(r.mediana_contratado),
                mediana_estimado_contratados=_decimal(r.mediana_estimado_contratados),
                desconto_mediano=_decimal(r.desconto_mediano),
                poucos_casos=r.poucos_casos,
                data_base_inicio=None
                if r.data_base_inicio is None
                else r.data_base_inicio.isoformat(),
                data_base_fim=None if r.data_base_fim is None else r.data_base_fim.isoformat(),
            )
            for r in referencias
        ],
    )


class LinhaPlanilhaOut(BaseModel):
    # Posição na planilha (a partir de 1). A lista vem com os itens na ordem da curva ABC e
    # depois as linhas fora das somas.
    ordem: int
    item: str | None
    # Código e fonte de referência como a planilha traz (SINAPI, SICRO, SABESP, próprio).
    codigo_referencia: str | None
    fonte_referencia: str | None
    data_base: str | None
    secao: str | None
    descricao: str
    unidade: str
    # Números em notação decimal fixa ("1234.5"), nunca científica.
    quantidade: str
    preco_sem_bdi: str | None
    # Preço unitário da linha (com BDI só se `bdi_nos_precos` da planilha for `sim`) e total.
    preco_unitario: str
    preco_total: str
    bdi: str | None
    # A conta fecha ao centavo: round(quantidade × unitário, 2) = total.
    conferida: bool
    # `item` entra nas somas; `agrupadora` (etapa com filhos ou sem conta), `bdi` e `total`
    # ficam fora (`e_agrupadora`), sem percentual nem classe.
    tipo: Literal["item", "agrupadora", "bdi", "total"]
    e_agrupadora: bool
    # Serviço-padrão (os oito das referências), nulo fora deles.
    servico: str | None
    pagina_documento: int | None
    # Frações da soma dos itens (0.2481): da linha e acumulado na curva até ela.
    percentual: str | None
    percentual_acumulado: str | None
    classe: Literal["A", "B", "C"] | None


class ClasseAbcOut(BaseModel):
    classe: Literal["A", "B", "C"]
    linhas: int
    valor: str
    percentual: str


class BdiDeclaradoOut(BaseModel):
    # Fração (0.2484) e quantas linhas declaram esse BDI.
    bdi: str
    linhas: int


class PlanilhaOut(BaseModel):
    """Tabela de custos do edital: a planilha orçamentária inteira, com curva ABC e totais.

    Sem planilha lida, `linhas` vem vazia e `total_linhas` é 0 (`status` diz o estado da
    leitura, nulo se o edital nunca foi processado). ABC, totais e BDI são da planilha
    inteira e só dos itens; só `linhas` é paginado (`por_pagina` por página).
    """

    status: str | None
    documento: str | None
    metodo: str | None
    total_linhas: int
    linhas_fora_das_somas: int
    linhas_conta_exata: int
    linhas_com_servico: int
    # Soma dos itens.
    total_planilha: str
    # Total que o documento declara ("TOTAL GERAL"); `soma_confere` a ±1% (com o BDI de fora
    # das linhas, se houver). Nulos sem total declarado.
    total_declarado: str | None
    soma_confere: bool | None
    # `sim`: as linhas declaram BDI; `nao`: fora das linhas, conferido pelo total declarado
    # (soma × (1 + BDI) bate a ±1%; `bdi_fora_das_linhas`);
    # `desconhecido`: nada diz.
    bdi_nos_precos: Literal["sim", "nao", "desconhecido"]
    bdi_fora_das_linhas: str | None
    # BDI que o documento cita (cabeçalho, rodapé, cláusula), conferido ou não: só dica.
    bdi_citado: str | None
    # Soma × (1 + BDI de fora das linhas); a soma quando não há.
    total_com_bdi: str
    valor_estimado: str | None
    # total com BDI ÷ estimado; `confere_estimado` a ±2%. Nulos sem estimado ou sem itens.
    razao_estimado: str | None
    confere_estimado: bool | None
    abc: list[ClasseAbcOut]
    bdis: list[BdiDeclaradoOut]
    pagina: int
    paginas: int
    por_pagina: int
    linhas: list[LinhaPlanilhaOut]


def _fixo(valor: Decimal | None) -> str | None:
    """Decimal em notação fixa ("1000", nunca "1E+3"), para o front e o CSV."""
    return None if valor is None else format(valor, "f")


def _linha_planilha_out(c: LinhaABC) -> LinhaPlanilhaOut:
    li = c.linha
    return LinhaPlanilhaOut(
        ordem=li.ordem,
        item=li.item,
        codigo_referencia=li.codigo_referencia,
        fonte_referencia=li.fonte_referencia,
        data_base=None if li.data_base is None else li.data_base.isoformat(),
        secao=li.secao,
        descricao=li.descricao,
        unidade=li.unidade,
        quantidade=format(li.quantidade, "f"),
        preco_sem_bdi=_fixo(li.preco_sem_bdi),
        preco_unitario=format(li.preco_unitario, "f"),
        preco_total=format(li.preco_total, "f"),
        bdi=_fixo(li.bdi),
        conferida=li.conferida,
        tipo=cast(Literal["item", "agrupadora", "bdi", "total"], li.tipo),
        e_agrupadora=li.e_agrupadora,
        servico=li.servico,
        pagina_documento=li.pagina,
        percentual=_fixo(c.percentual),
        percentual_acumulado=_fixo(c.acumulado),
        classe=c.classe,
    )


def planilha_out(tabela: TabelaCustos) -> PlanilhaOut:
    return PlanilhaOut(
        status=tabela.status,
        documento=tabela.documento,
        metodo=tabela.metodo,
        total_linhas=tabela.total_linhas,
        linhas_fora_das_somas=tabela.linhas_fora_das_somas,
        linhas_conta_exata=tabela.linhas_conta_exata,
        linhas_com_servico=tabela.linhas_com_servico,
        total_planilha=format(tabela.total_planilha, "f"),
        total_declarado=_fixo(tabela.total_declarado),
        soma_confere=tabela.soma_confere,
        bdi_nos_precos=tabela.bdi_nos_precos,
        bdi_fora_das_linhas=_fixo(tabela.bdi_fora_das_linhas),
        bdi_citado=_fixo(tabela.bdi_citado),
        total_com_bdi=format(tabela.total_com_bdi, "f"),
        valor_estimado=_fixo(tabela.valor_estimado),
        razao_estimado=_fixo(tabela.razao_estimado),
        confere_estimado=tabela.confere_estimado,
        abc=[
            ClasseAbcOut(
                classe=c.classe,
                linhas=c.linhas,
                valor=format(c.valor, "f"),
                percentual=format(c.percentual, "f"),
            )
            for c in tabela.abc
        ],
        bdis=[BdiDeclaradoOut(bdi=format(b, "f"), linhas=n) for b, n in tabela.bdis],
        pagina=tabela.pagina,
        paginas=tabela.paginas,
        por_pagina=tabela.por_pagina,
        linhas=[_linha_planilha_out(c) for c in tabela.linhas],
    )


class SecaoPainelOut(BaseModel):
    chave: Literal["reta_final", "decidir", "acompanhando", "mais_adiante", "nao_vamos"]
    total: int
    editais: list[EditalResumoOut]


class ContadoresOut(BaseModel):
    reta_final: int
    decidir: int
    novos: int
    abertos: int


class FalhaColetaOut(BaseModel):
    fonte: Fonte
    motivo: Literal["atrasado", "falha"]
    dados_de: str | None


class PainelOut(BaseModel):
    atualizado_em: str | None
    perfil_exemplo: bool
    contadores: ContadoresOut
    secoes: list[SecaoPainelOut]
    coleta: list[FalhaColetaOut]


def painel_out(
    painel: Painel,
    atualizado_em: datetime | None,
    perfil_exemplo: bool,
    falhas: list[FalhaColeta],
) -> PainelOut:
    return PainelOut(
        atualizado_em=iso_com_fuso(atualizado_em),
        perfil_exemplo=perfil_exemplo,
        contadores=ContadoresOut(
            reta_final=painel.reta_final,
            decidir=painel.decidir,
            novos=painel.novos,
            abertos=painel.abertos,
        ),
        secoes=[
            SecaoPainelOut(chave=s.chave, total=s.total, editais=[resumo_out(e) for e in s.editais])
            for s in painel.secoes
        ],
        coleta=[
            FalhaColetaOut(fonte=Fonte(f.fonte), motivo=f.motivo, dados_de=iso_com_fuso(f.dados_de))
            for f in falhas
        ],
    )


class SaudeFonteOut(BaseModel):
    """A coleta de uma fonte. `problema` é a categoria da falha, nunca o texto do erro.

    `situacao` e `problema` falam da última leitura terminada; `ultima_execucao` e
    `ultimo_status`, da rodada mais recente (que pode estar em andamento). `registros` só vem
    quando ela concluiu. `pendentes`: páginas ou retratos coletados que ainda não viraram edital.
    """

    fonte: Fonte
    situacao: Literal["em_dia", "atrasada", "falhou", "sem_leitura"]
    dados_de: str | None
    ultima_execucao: str | None
    ultimo_status: Literal["concluida", "falha", "em_andamento"] | None
    problema: Literal["conexao", "resposta_invalida", "tempo_esgotado", "outro"] | None
    registros: int | None
    pendentes: int


class SaudeColetasOut(BaseModel):
    """Saúde das coletas: uma linha por fonte, na ordem do enum `Fonte`."""

    fontes: list[SaudeFonteOut]


def saude_coletas_out(fontes: list[SaudeFonte]) -> SaudeColetasOut:
    return SaudeColetasOut(
        fontes=[
            SaudeFonteOut(
                fonte=Fonte(f.fonte),
                situacao=f.situacao,
                dados_de=iso_com_fuso(f.dados_de),
                ultima_execucao=iso_com_fuso(f.ultima_execucao),
                ultimo_status=f.ultimo_status,
                problema=f.problema,
                registros=f.registros,
                pendentes=f.pendentes,
            )
            for f in fontes
        ]
    )


class CampoVerificarOut(BaseModel):
    campo: str
    itens: int
    verificar: int


class CampoVerificacaoOut(BaseModel):
    """Verificação cruzada (2º modelo) de um campo: itens com selo e quantos divergiram."""

    campo: str
    verificados: int
    divergentes: int


class MetricasIAOut(BaseModel):
    """Uma janela × uma fonte (`todas` = soma). Taxas de 0 a 1; nulas sem denominador.

    `custo_registrado_usd` é a soma do custo gravado na análise atual de cada edital, não o
    gasto (a reanálise sobrescreve o custo e a análise do cache custa ~0): gasto em `gasto`.
    """

    fonte: str
    editais: int
    custo_registrado_usd: str
    custo_registrado_por_edital_usd: str | None
    vereditos: dict[str, int]
    incompletas: int
    truncadas: int
    trechos: int
    trechos_invalidos: int
    achados_descartados: int
    evidencias_numericas: int
    sem_lastro: int
    taxa_sem_lastro: float | None
    verificar_por_campo: list[CampoVerificarOut]
    # Vazio com a verificação cruzada desligada ([verificacao] do config/ia.toml).
    verificacao_por_campo: list[CampoVerificacaoOut] = []
    documentos_disponiveis: int
    documentos_lidos: int
    cobertura_leitura: float | None
    editais_leitura_parcial: int
    editais_sem_registro_leitura: int
    reanalises_versao_nova: int
    reexecucoes_mesma_versao: int
    versao_antiga: int


class GastoIAOut(BaseModel):
    """Todas as chamadas pagas ao provedor na janela, da view `gasto_llm`."""

    custo_usd: str
    chamadas: int
    invalidas: int


class JanelaIAOut(BaseModel):
    dias: int
    gasto: GastoIAOut | None
    fontes: list[MetricasIAOut]


class VersaoPromptOut(BaseModel):
    versao: str
    editais: int
    atual: bool


class SaudeIAOut(BaseModel):
    """Saúde da IA tirada das análises gravadas (só a mais nova de cada edital)."""

    modelo: str
    gerado_em: str | None
    janelas: list[JanelaIAOut]
    versao_atual: str
    versoes: list[VersaoPromptOut]
    editais_versao_antiga: int
    editais_versao_antiga_por_fonte: dict[str, int]


def saude_ia_out(saude: SaudeIA) -> SaudeIAOut:
    janelas = []
    for dias, por_fonte in saude.janelas.items():
        fontes = []
        for fonte in sorted(por_fonte, key=lambda f: (f != "todas", f)):
            m = por_fonte[fonte]
            fontes.append(
                MetricasIAOut(
                    fonte=fonte,
                    editais=m.editais,
                    custo_registrado_usd=str(m.custo_registrado_usd),
                    custo_registrado_por_edital_usd=_decimal(m.custo_registrado_por_edital_usd),
                    vereditos=m.vereditos,
                    incompletas=m.incompletas,
                    truncadas=m.truncadas,
                    trechos=m.trechos,
                    trechos_invalidos=m.trechos_invalidos,
                    achados_descartados=m.achados_descartados,
                    evidencias_numericas=m.evidencias_numericas,
                    sem_lastro=m.sem_lastro,
                    taxa_sem_lastro=m.taxa_sem_lastro,
                    verificar_por_campo=[
                        CampoVerificarOut(campo=c, itens=v.itens, verificar=v.verificar)
                        for c, v in sorted(m.por_campo.items())
                    ],
                    verificacao_por_campo=[
                        CampoVerificacaoOut(
                            campo=c, verificados=v.verificados, divergentes=v.divergentes
                        )
                        for c, v in sorted(m.verificacao_por_campo.items())
                    ],
                    documentos_disponiveis=m.documentos_disponiveis,
                    documentos_lidos=m.documentos_lidos,
                    cobertura_leitura=m.cobertura_leitura,
                    editais_leitura_parcial=m.editais_leitura_parcial,
                    editais_sem_registro_leitura=m.editais_sem_registro_leitura,
                    reanalises_versao_nova=m.reanalises_versao_nova,
                    reexecucoes_mesma_versao=m.reexecucoes_mesma_versao,
                    versao_antiga=m.versao_antiga,
                )
            )
        g = saude.gasto_llm.get(dias)
        gasto = (
            None
            if g is None
            else GastoIAOut(custo_usd=str(g.custo_usd), chamadas=g.chamadas, invalidas=g.invalidas)
        )
        janelas.append(JanelaIAOut(dias=dias, gasto=gasto, fontes=fontes))
    v = saude.versoes
    return SaudeIAOut(
        modelo=saude.modelo,
        gerado_em=iso_com_fuso(saude.gerado_em),
        janelas=janelas,
        versao_atual=v.atual,
        versoes=[
            VersaoPromptOut(versao=versao, editais=n, atual=versao == v.atual)
            for versao, n in sorted(v.por_versao.items(), key=lambda par: (-par[1], par[0]))
        ],
        editais_versao_antiga=v.antigos,
        editais_versao_antiga_por_fonte=v.antigos_por_fonte,
    )


class MotivoPca(StrEnum):
    """Por que o item do PCA entrou: termo da linha, classificação ou órgão de água."""

    termo = "termo"
    classificacao = "classificacao"
    orgao_agua = "orgao_agua"


class CasamentoPca(StrEnum):
    """O item virou edital? `publicado`: objeto parecido de verdade; `possivel`: na dúvida."""

    publicado = "publicado"
    possivel = "possivel"


class ItemVaiSairOut(BaseModel):
    id: str
    orgao_cnpj: str
    orgao_nome: str
    unidade_nome: str | None
    # Nula: UF desconhecida (órgão federal ou com editais em mais de uma UF).
    uf: str | None
    municipio: str | None
    ano: int
    descricao: str | None
    categoria: str | None
    classificacao: str | None
    valor_estimado: str | None
    # AAAA-MM-DD: o PCA diz o mês em que o órgão quer contratar (o dia costuma ser 01).
    data_desejada: str
    atualizado_em: str | None
    linhas: list[str]
    motivo: MotivoPca
    # Só o `publicado` conta como "virou edital"; o `possivel` vem com link e não some.
    publicado: bool
    casamento: CasamentoPca | None
    # Id público do edital que casou com o item (mesmo órgão, objeto parecido), se houver.
    edital_id: str | None


class VaiSairOut(BaseModel):
    # Última leitura do PCA (ISO com fuso), nula se nunca rodou.
    lido_em: str | None
    meses: int
    # Quantos casam os filtros; `itens` para no limite da API (`truncado` avisa o corte).
    total: int
    truncado: bool
    itens: list[ItemVaiSairOut]


def item_vai_sair_out(item: ItemVaiSair) -> ItemVaiSairOut:
    edital = (
        id_publico(item.publicado_fonte, item.publicado_id_na_fonte)
        if item.publicado_fonte and item.publicado_id_na_fonte
        else None
    )
    return ItemVaiSairOut(
        id=f"{item.orgao_cnpj}-{item.ano}-{item.sequencial}-{item.numero_item}",
        orgao_cnpj=item.orgao_cnpj,
        orgao_nome=item.orgao_nome,
        unidade_nome=item.unidade_nome,
        uf=item.uf,
        municipio=item.municipio,
        ano=item.ano,
        descricao=item.descricao,
        categoria=item.categoria,
        classificacao=item.classificacao,
        valor_estimado=_decimal(item.valor_estimado),
        data_desejada=item.data_desejada.isoformat(),
        atualizado_em=None if item.data_atualizacao is None else item.data_atualizacao.isoformat(),
        linhas=item.linhas,
        motivo=MotivoPca(item.motivo),
        publicado=edital is not None and item.casamento == "publicado",
        casamento=None
        if edital is None or item.casamento is None
        else CasamentoPca(item.casamento),
        edital_id=edital,
    )


class MetodoTalvez(StrEnum):
    """Como o score foi calculado: vizinho mais parecido, sementes do filtro ou centroides."""

    vizinho = "vizinho"
    sementes = "sementes"
    centroides = "centroides"


class NivelSemelhanca(StrEnum):
    """Faixa do cosseno com o "parecido com" (sem calibração): alta, média ou baixa."""

    alta = "alta"
    media = "media"
    baixa = "baixa"


class ParecidoOut(BaseModel):
    id_publico: str
    objeto: str | None
    # Triagem do edital parecido; nula quando ele é semente do filtro de palavras.
    triagem: EstadoTriagem | None


class ItemTalvezOut(BaseModel):
    edital: EditalResumoOut
    # Ordena a lista (maior primeiro); não é probabilidade.
    score: float
    # Cosseno com o edital parecido, de -1 a 1; a tela mostra o `nivel` com ele ao lado.
    similaridade: float
    nivel: NivelSemelhanca
    parecido: ParecidoOut


class TalvezOut(BaseModel):
    # Janela usada (dias de publicação); o front a mostra no texto da seção.
    dias: int
    calculado_em: str | None
    metodo: MetodoTalvez | None
    rotulos: int
    itens: list[ItemTalvezOut]


def talvez_out(lista: ListaTalvez) -> TalvezOut:
    return TalvezOut(
        dias=lista.dias,
        calculado_em=iso_com_fuso(lista.calculado_em),
        metodo=None if lista.metodo is None else MetodoTalvez(lista.metodo),
        rotulos=lista.rotulos,
        itens=[
            ItemTalvezOut(
                edital=resumo_out(item.edital),
                score=round(item.score, 4),
                similaridade=round(item.similaridade, 4),
                nivel=NivelSemelhanca(item.nivel),
                parecido=ParecidoOut(
                    id_publico=item.parecido.id_publico,
                    objeto=item.parecido.objeto,
                    triagem=None
                    if item.parecido.triagem is None
                    else EstadoTriagem(item.parecido.triagem),
                ),
            )
            for item in lista.itens
        ],
    )


class ContratoAVencerOut(BaseModel):
    """Contrato do PNCP que vence na janela (ou foi rescindido há pouco).

    `vigencia_fim_efetiva` já conta os termos lidos; com `termos_consultados` falso ela é a do
    contrato e está a confirmar (o PNCP não atualiza a vigência quando sai um aditivo).
    """

    id_pncp: str
    orgao_cnpj: str
    orgao_nome: str
    unidade_nome: str | None
    uf: str | None
    municipio: str | None
    fornecedor_cnpj: str | None
    fornecedor_nome: str | None
    objeto: str
    # Valor global original e, quando os aditivos o mudaram, o valor atual.
    valor_original: str | None
    valor_atual: str | None
    vigencia_inicio: str | None
    vigencia_fim: str | None
    vigencia_fim_efetiva: str
    # Rescindido: o contrato acabou nesta data e o órgão precisa contratar de novo.
    rescindido_em: str | None
    aditivos: int
    termos_consultados: bool
    linhas: list[str]
    # PNCP: página do contrato no PNCP; TCE-PE: consulta nos dados abertos do tribunal.
    link_pncp: str
    # De onde veio: "PNCP" ou "TCE-PE" (Compesa, que não publica contratos no PNCP).
    fonte: Literal["PNCP", "TCE-PE"]
    # TCE-PE: "Em execução" com a vigência informada já vencida (provável prorrogação: confirmar).
    vencido_na_fonte: bool
    suspenso: bool


class ContratosAVencerOut(BaseModel):
    hoje: str
    meses: int
    # Quantos casam antes do `limite`: maior que `len(contratos)` quer dizer lista cortada.
    total: int
    limite: int
    contratos: list[ContratoAVencerOut]


def _dia(valor: date | None) -> str | None:
    return None if valor is None else valor.isoformat()


def contratos_a_vencer_out(
    lista: ListaContratos, hoje: date, meses: int, limite: int
) -> ContratosAVencerOut:
    return ContratosAVencerOut(
        hoje=hoje.isoformat(),
        meses=meses,
        total=lista.total,
        limite=limite,
        contratos=[
            ContratoAVencerOut(
                id_pncp=c.id_pncp,
                orgao_cnpj=c.orgao_cnpj,
                orgao_nome=c.orgao_nome,
                unidade_nome=c.unidade_nome,
                uf=c.uf,
                municipio=c.municipio,
                fornecedor_cnpj=c.fornecedor_cnpj,
                fornecedor_nome=c.fornecedor_nome,
                objeto=c.objeto,
                valor_original=_decimal(c.valor_original),
                valor_atual=_decimal(c.valor_atual),
                vigencia_inicio=_dia(c.vigencia_inicio),
                vigencia_fim=_dia(c.vigencia_fim),
                vigencia_fim_efetiva=c.vigencia_fim_efetiva.isoformat(),
                rescindido_em=_dia(c.rescindido_em),
                aditivos=c.aditivos,
                termos_consultados=c.termos_consultados,
                linhas=c.linhas,
                link_pncp=c.link_pncp,
                fonte="TCE-PE" if c.fonte == "tcepe" else "PNCP",
                vencido_na_fonte=c.vencido_na_fonte,
                suspenso=c.suspenso,
            )
            for c in lista.contratos
        ],
    )


class OrdenacaoMercado(StrEnum):
    """Ordem da página Mercado: potencial, perdas e população do maior para o menor;
    hidrometração e vencimento da delegação do menor para o maior."""

    potencial = "potencial"
    perdas = "perdas"
    perdas_ligacao = "perdas_ligacao"
    hidrometracao = "hidrometracao"
    populacao = "populacao"
    vencimento = "vencimento"


class MunicipioMercadoOut(BaseModel):
    codigo_ibge: int
    ano: int
    uf: str
    municipio: str
    # Rótulo da origem do dado ("SINISA 2023").
    fonte: str
    prestador: str | None
    sigla_prestador: str | None
    natureza_juridica: str | None
    populacao_total: int | None
    populacao_atendida: int | None
    # Percentuais de 0 a 100 (string decimal); perdas por ligação em l/ligação/dia.
    perdas_distribuicao: str | None
    perdas_por_ligacao: str | None
    hidrometracao: str | None
    perdas_faturamento: str | None
    instrumento_delegacao: str | None
    termino_delegacao: str | None
    # A mesma data em bloco no prestador (Sanepar, Compesa...): data do contrato do prestador,
    # não do município; fica fora do filtro de vencimento e sem `anos_ate_termino`.
    termino_generico: bool
    # Fim próprio do município antes de hoje: pode ter sido renovado depois do ano-base.
    delegacao_vencida: bool
    # Anos até o fim da delegação (uma casa); negativo se já venceu; nulo se genérica.
    anos_ate_termino: str | None
    # Potencial de perdas, 0 a 100, calculado pelo Radar (radar.editais.mercado.potencial_perdas);
    # nulo com dados insuficientes (faltam perdas, hidrometração ou população).
    potencial: int | None
    # Hidrometração abaixo de 10%: as perdas são estimadas e pesam a metade na nota.
    perdas_estimadas: bool
    # Editais que o radar viu no município (situação aberta e total).
    editais_abertos: int
    editais_total: int


class MercadoOut(BaseModel):
    # Municípios que passaram no filtro, antes do `limite`.
    total: int
    municipios: list[MunicipioMercadoOut]


class OrigemMunicipio(StrEnum):
    """`edital`: município de execução tirado do edital pela análise; `orgao`: o da unidade
    compradora (pode ser só a sede de uma companhia estadual)."""

    edital = "edital"
    orgao = "orgao"


class MercadoEditalOut(BaseModel):
    # Nulo quando não há indicador para o município do edital.
    municipio: MunicipioMercadoOut | None
    origem: OrigemMunicipio | None


def municipio_mercado_out(m: MunicipioMercado) -> MunicipioMercadoOut:
    return MunicipioMercadoOut(
        codigo_ibge=m.codigo_ibge,
        ano=m.ano,
        uf=m.uf,
        municipio=m.municipio,
        fonte=m.fonte,
        prestador=m.prestador,
        sigla_prestador=m.sigla_prestador,
        natureza_juridica=m.natureza_juridica,
        populacao_total=m.populacao_total,
        populacao_atendida=m.populacao_atendida,
        perdas_distribuicao=_decimal(m.perdas_distribuicao),
        perdas_por_ligacao=_decimal(m.perdas_por_ligacao),
        hidrometracao=_decimal(m.hidrometracao),
        perdas_faturamento=_decimal(m.perdas_faturamento),
        instrumento_delegacao=m.instrumento_delegacao,
        termino_delegacao=None if m.termino_delegacao is None else m.termino_delegacao.isoformat(),
        termino_generico=m.termino_generico,
        delegacao_vencida=m.delegacao_vencida,
        anos_ate_termino=_decimal(m.anos_ate_termino),
        potencial=m.potencial,
        perdas_estimadas=m.perdas_estimadas,
        editais_abertos=m.editais_abertos,
        editais_total=m.editais_total,
    )


def mercado_edital_out(achado: MercadoDoEdital) -> MercadoEditalOut:
    return MercadoEditalOut(
        municipio=None if achado.municipio is None else municipio_mercado_out(achado.municipio),
        origem=None if achado.origem is None else OrigemMunicipio(achado.origem),
    )


def mercado_out(mercado: Mercado) -> MercadoOut:
    return MercadoOut(
        total=mercado.total, municipios=[municipio_mercado_out(m) for m in mercado.municipios]
    )


class TipoAvisoDiario(StrEnum):
    aviso_licitacao = "aviso_licitacao"
    extrato_contrato = "extrato_contrato"
    homologacao = "homologacao"
    dispensa = "dispensa"
    ratificacao = "ratificacao"


class AvisoDiarioOut(BaseModel):
    """Aviso de um diário oficial (Querido Diário). Não é edital: aponta para o diário."""

    id: int
    municipio: str
    territorio_ibge: str
    uf: str
    data_diario: str
    linha: str
    termo: str
    tipo: TipoAvisoDiario
    url_diario: str | None
    processo: str | None
    modalidade: str | None
    numero_modalidade: str | None
    numero_contrato: str | None
    data_sessao: str | None
    # Órgão do cabeçalho por lista de permissão ("órgão não identificado" fora dela) e CNPJ.
    orgao: str
    orgao_cnpj: str | None
    # Edital já no banco que é o mesmo ato (id público `<fonte>~<id>`), como casou e o objeto
    # dele (do PNCP ou do portal da fonte). Do diário não sai texto nenhum, nem o objeto.
    edital_id_publico: str | None
    edital_objeto: str | None
    casamento: Literal["processo", "modalidade", "objeto"] | None
    primeiro_visto_em: str


class AvisosDiarioOut(BaseModel):
    # CC-BY 4.0: fonte, link da licença e o aviso de modificação (só campos extraídos).
    atribuicao: str
    licenca_url: str
    nota: str
    dias: int
    # A lista para em 500 avisos: `cortada` diz que havia mais.
    cortada: bool
    avisos: list[AvisoDiarioOut]


def aviso_diario_out(aviso: AvisoDiario, edital_objeto: str | None = None) -> AvisoDiarioOut:
    edital = (
        id_publico(aviso.edital_fonte, aviso.edital_id_na_fonte)
        if aviso.edital_fonte and aviso.edital_id_na_fonte
        else None
    )
    casamento = aviso.casamento if aviso.casamento in ("processo", "modalidade", "objeto") else None
    return AvisoDiarioOut(
        id=aviso.id,
        municipio=aviso.municipio,
        territorio_ibge=aviso.territorio_ibge,
        uf=aviso.uf,
        data_diario=aviso.data_diario.isoformat(),
        linha=aviso.linha,
        termo=aviso.termo,
        tipo=TipoAvisoDiario(aviso.tipo),
        url_diario=link_http(aviso.url_diario),
        processo=aviso.processo,
        modalidade=aviso.modalidade,
        numero_modalidade=aviso.numero_modalidade,
        numero_contrato=aviso.numero_contrato,
        data_sessao=aviso.data_sessao.isoformat() if aviso.data_sessao else None,
        orgao=aviso.orgao,
        orgao_cnpj=aviso.orgao_cnpj,
        edital_id_publico=edital,
        edital_objeto=edital_objeto if edital else None,
        casamento=casamento,  # type: ignore[arg-type]
        primeiro_visto_em=iso_com_fuso(aviso.primeiro_visto_em) or "",
    )
