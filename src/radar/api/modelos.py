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
    Concorrencia,
    ContratoVencido,
    EditalDetalhe,
    EditalResumo,
    Fonte,
    HistoricoOrgao,
    Mercado,
    MercadoDoEdital,
    MunicipioMercado,
    OrigemHistorico,
    Painel,
    Situacao,
    TriagemResumo,
    id_publico,
)
from radar.precos import Abrangencia, Origem, Referencia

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
