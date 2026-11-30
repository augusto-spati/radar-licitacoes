"""Formato de saída da API: datas ISO sem fuso (Brasília) e valores como string decimal."""

import re
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, StringConstraints, model_validator

from radar.analise import (
    AnaliseLida,
    SituacaoItem,
    StatusDocumento,
    Veredito,
    pagina_no_documento,
)
from radar.api.identidade import nome_de_exibicao
from radar.coleta import FalhaColeta
from radar.editais import (
    EditalDetalhe,
    EditalResumo,
    Fonte,
    HistoricoOrgao,
    OrigemHistorico,
    Painel,
    Situacao,
    TriagemResumo,
    id_publico,
)
from radar.precos import Abrangencia, Origem, Referencia, TabelaCustos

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


class EditalDetalheOut(EditalResumoOut):
    orgao_cnpj: str | None
    situacao_nome: str
    situacao_normalizada: Situacao
    data_publicacao: str | None
    data_abertura_proposta: str | None


class ListaOut(BaseModel):
    atualizado_em: str | None
    perfil_exemplo: bool
    editais: list[EditalResumoOut]


class FiltroVeredito(StrEnum):
    apto = "apto"
    verificar = "verificar"
    inapto = "inapto"
    sem_analise = "sem_analise"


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


def resumo_out(edital: EditalResumo) -> EditalResumoOut:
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
    )


def detalhe_out(edital: EditalDetalhe) -> EditalDetalheOut:
    return EditalDetalheOut(
        **resumo_out(edital).model_dump(),
        orgao_cnpj=edital.orgao_cnpj,
        situacao_nome=edital.situacao_nome,
        situacao_normalizada=edital.situacao_normalizada,
        data_publicacao=_iso(edital.data_publicacao),
        data_abertura_proposta=_iso(edital.data_abertura_proposta),
    )


AVISO_ANALISE = (
    "Segundo o que foi extraído do edital por IA: exigência que a extração perdeu não aparece."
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


class DocumentoAnaliseOut(BaseModel):
    titulo: str
    url: str
    paginas: int | None
    status: StatusDocumento


class AnaliseOut(BaseModel):
    id_publico: str
    modelo: str
    versao_prompt: str
    criada_em: str | None
    veredito: Veredito
    incompleta: bool
    aviso: str
    itens: list[ItemAnaliseOut]
    documentos: list[DocumentoAnaliseOut]


def _item_out(item: dict[str, object], lida: AnaliseLida) -> ItemAnaliseOut:
    """A página gravada é a do texto juntado dos documentos; a API devolve a do PDF."""
    pagina = item.get("pagina")
    local = pagina_no_documento(lida.documentos, pagina if isinstance(pagina, int) else None)
    documento, no_pdf = (None, pagina) if local is None else (local[0].titulo, local[1])
    return ItemAnaliseOut.model_validate({**item, "documento": documento, "pagina": no_pdf})


def analise_out(lida: AnaliseLida) -> AnaliseOut:
    analise = lida.analise
    return AnaliseOut(
        id_publico=id_publico(analise.fonte, analise.id_na_fonte),
        modelo=analise.modelo,
        versao_prompt=analise.versao_prompt,
        criada_em=iso_com_fuso(analise.criada_em),
        veredito=analise.veredito,  # type: ignore[arg-type]
        incompleta=analise.incompleta,
        aviso=AVISO_ANALISE,
        itens=[_item_out(i, lida) for i in analise.comparacao.get("itens", [])],
        documentos=[
            DocumentoAnaliseOut(
                titulo=d.titulo,
                url=d.url,
                paginas=d.paginas,
                status=d.status,  # type: ignore[arg-type]
            )
            for d in lida.documentos
        ],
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
    desconto_mediano: str | None


class ReguaOut(BaseModel):
    linha: str | None
    uf: str | None
    faixa: str | None
    casos: int
    p25: str | None
    mediana: str | None
    p75: str | None
    poucos_casos: bool


class HistoricoOut(BaseModel):
    orgao_cnpj: str | None
    orgao_nome: str
    contagens: dict[str, int]
    total: int
    ultimas: list[ContratacaoPassadaOut]
    vencedores: list[VencedorOut]
    reguas: list[ReguaOut]
    limite_inexequivel: str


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
        limite_inexequivel=str(historico.limite_inexequivel),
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
    processos_contratado: int
    itens_contratado: int
    mediana_contratado: str | None
    # Estimado dos mesmos itens que têm contratado.
    mediana_estimado_contratados: str | None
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
                processos_contratado=r.processos_contratado,
                itens_contratado=r.itens_contratado,
                mediana_contratado=_decimal(r.mediana_contratado),
                mediana_estimado_contratados=_decimal(r.mediana_estimado_contratados),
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
    # Posição na planilha (a partir de 1); a lista vem na ordem da curva ABC.
    ordem: int
    item: str | None
    # Código e fonte de referência como a planilha traz (SINAPI, SICRO, SABESP, próprio).
    codigo_referencia: str | None
    fonte_referencia: str | None
    data_base: str | None
    secao: str | None
    descricao: str
    unidade: str
    quantidade: str
    preco_sem_bdi: str | None
    # Preço unitário com BDI e total da linha.
    preco_unitario: str
    preco_total: str
    bdi: str | None
    # quantidade × preço unitário ≈ total (0,3%).
    conferida: bool
    # Serviço-padrão (os oito das referências), nulo fora deles.
    servico: str | None
    pagina_documento: int | None
    # Frações do total da planilha (0.2481): da linha e acumulado na curva até ela.
    percentual: str
    percentual_acumulado: str
    classe: Literal["A", "B", "C"]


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
    inteira; só `linhas` é paginado (`por_pagina` por página, na ordem da curva).
    """

    status: str | None
    documento: str | None
    metodo: str | None
    total_linhas: int
    linhas_conferidas: int
    linhas_com_servico: int
    total_planilha: str
    valor_estimado: str | None
    # total ÷ estimado; `confere_estimado` a ±2%. Nulos sem estimado ou sem linhas.
    razao_estimado: str | None
    confere_estimado: bool | None
    abc: list[ClasseAbcOut]
    bdis: list[BdiDeclaradoOut]
    pagina: int
    paginas: int
    por_pagina: int
    linhas: list[LinhaPlanilhaOut]


def planilha_out(tabela: TabelaCustos) -> PlanilhaOut:
    return PlanilhaOut(
        status=tabela.status,
        documento=tabela.documento,
        metodo=tabela.metodo,
        total_linhas=tabela.total_linhas,
        linhas_conferidas=tabela.linhas_conferidas,
        linhas_com_servico=tabela.linhas_com_servico,
        total_planilha=str(tabela.total_planilha),
        valor_estimado=_decimal(tabela.valor_estimado),
        razao_estimado=_decimal(tabela.razao_estimado),
        confere_estimado=tabela.confere_estimado,
        abc=[
            ClasseAbcOut(
                classe=c.classe, linhas=c.linhas, valor=str(c.valor), percentual=str(c.percentual)
            )
            for c in tabela.abc
        ],
        bdis=[BdiDeclaradoOut(bdi=str(b), linhas=n) for b, n in tabela.bdis],
        pagina=tabela.pagina,
        paginas=tabela.paginas,
        por_pagina=tabela.por_pagina,
        linhas=[
            LinhaPlanilhaOut(
                ordem=c.linha.ordem,
                item=c.linha.item,
                codigo_referencia=c.linha.codigo_referencia,
                fonte_referencia=c.linha.fonte_referencia,
                data_base=None if c.linha.data_base is None else c.linha.data_base.isoformat(),
                secao=c.linha.secao,
                descricao=c.linha.descricao,
                unidade=c.linha.unidade,
                quantidade=str(c.linha.quantidade),
                preco_sem_bdi=_decimal(c.linha.preco_sem_bdi),
                preco_unitario=str(c.linha.preco_unitario),
                preco_total=str(c.linha.preco_total),
                bdi=_decimal(c.linha.bdi),
                conferida=c.linha.conferida,
                servico=c.linha.servico,
                pagina_documento=c.linha.pagina,
                percentual=str(c.percentual),
                percentual_acumulado=str(c.acumulado),
                classe=c.classe,
            )
            for c in tabela.linhas
        ],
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
