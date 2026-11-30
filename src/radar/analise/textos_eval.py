"""O texto de um edital para os evals (`evals/textos/<slug>.json`), igual ao que o modelo recebe.

Mesma leitura do pipeline: os documentos que ele escolheria (PNCP ou Sanepar), ZIP aberto,
PDF e Word, e `preparar_paginas` (comunicado sem a norma anexa, sem cabeçalho e rodapé
repetidos, páginas de comunicado e de minuta marcadas). CPF e RG de pessoas citadas são
mascarados: o texto vai para o repositório público.
"""

import hashlib
from decimal import Decimal

from radar.analise.arquivos_pncp import ArquivoPNCP
from radar.analise.evals import TextoEval, mascarar_dados_pessoais
from radar.analise.extracao import status_do_texto
from radar.analise.pipeline import Baixador, abrir_documento, preparar_paginas


def preparar_texto(
    id_publico: str,
    baixador: Baixador,
    arquivos: list[ArquivoPNCP],
    valor_estimado: Decimal | None,
) -> TextoEval:
    """Baixa e lê os `arquivos` na ordem; só os extraídos inteiros entram no texto."""
    documentos: list[dict[str, object]] = []
    lidos: list[tuple[ArquivoPNCP, list[str]]] = []
    for arquivo in arquivos:
        baixado = baixador.baixar(arquivo.url)
        dados, titulo, extrator = abrir_documento(baixado, arquivo.titulo)
        item: dict[str, object] = {
            "sequencial": arquivo.sequencial,
            "titulo": titulo,
            "tipo": arquivo.tipo_nome,
            "url": arquivo.url,
            "sha256": hashlib.sha256(baixado).hexdigest(),
            # O do conteúdo depois de abrir o ZIP: é o que entra no `hash_documentos`.
            "sha256_aberto": hashlib.sha256(dados).hexdigest(),
        }
        if extrator is None:
            item["status"] = "nao_pdf"
        else:
            texto = extrator(dados)
            item.update(status=status_do_texto(texto), paginas=len(texto.paginas))
            if item["status"] == "extraido":
                item["pagina_inicial"] = sum(len(p) for _, p in lidos) + 1
                lidos.append((arquivo, texto.paginas))
        documentos.append(item)
    preparadas = preparar_paginas(lidos)
    return TextoEval(
        edital=id_publico,
        valor_estimado=valor_estimado,
        documentos=documentos,
        paginas=[mascarar_dados_pessoais(p) for p in preparadas.paginas],
        paginas_de_retificacao=sorted(preparadas.retificacao),
        paginas_informativas=sorted(preparadas.informativas),
    )
