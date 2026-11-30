"""Converte o ZIP oficial do SINISA (água, base municipal) no CSV de `radar mercado carregar`.

Fonte: Ministério das Cidades, SINISA, "Resultados SINISA", módulo Abastecimento de Água,
"Planilhas de Informações e Indicadores" (ZIP, ano de referência 2023, publicado em 12/03/2025):
https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa/resultados-sinisa
(arquivo `SINISA_Resultados_Ref2023.zip`, ~20 MB, download direto, sem login).

Uso (o openpyxl não é dependência do projeto; entra só nesta execução):

    uv run --with openpyxl python scripts/sinisa_para_csv.py SINISA_Resultados_Ref2023.zip \
        --saida indicadores_sinisa_2023.csv --uf SP --uf PR --uf PE --uf MG --uf DF
    uv run radar mercado carregar --arquivo indicadores_sinisa_2023.csv

Lê de "Água - Base Municipal" (um registro por município, prestadores consolidados):
- `SINISA_AGUA_Indicadores_Base Municipal_<ano>.xlsx`, aba "Estruturais e Operacionais":
  IAG1003 (incidência da hidrometração, ~IN009 do SNIS), IAG2012 (perdas de
  faturamento, ~IN013), IAG2013 (perdas totais na distribuição, ~IN049) e IAG2015 (perdas
  totais por ligação, l/lig/dia, ~IN051);
- `SINISA_AGUA_Informacoes_Gestao Tecnica Agua_Base Municipal_<ano>.xlsx`: DFE0001
  (população total), GTA0001 + GTA0002 (população urbana e rural atendida), CAD0002/5/6
  (natureza jurídica, prestador e sigla), CAD2004 (instrumento de delegação) e CAD2006 (data de
  término da prestação).

Licença: o portal gov.br publica o conteúdo sob CC BY-ND 3.0. Por isso o repositório não guarda
o CSV gerado (é um recorte reformatado da planilha); cada um baixa e converte localmente.
"""

import argparse
import csv
import io
import re
import sys
import zipfile
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl

COLUNAS = (
    "codigo_ibge",
    "ano",
    "uf",
    "municipio",
    "prestador",
    "sigla_prestador",
    "natureza_juridica",
    "populacao_total",
    "populacao_atendida",
    "perdas_distribuicao",
    "perdas_por_ligacao",
    "hidrometracao",
    "perdas_faturamento",
    "instrumento_delegacao",
    "termino_delegacao",
    "fonte",
)
INDICADORES = {
    "IAG1003": "hidrometracao",
    "IAG2012": "perdas_faturamento",
    "IAG2013": "perdas_distribuicao",
    "IAG2015": "perdas_por_ligacao",
}


def _membro(arquivo: zipfile.ZipFile, trecho: str) -> str:
    for nome in arquivo.namelist():
        if trecho in nome and "Base Municipal" in nome and nome.endswith(".xlsx"):
            return nome
    raise SystemExit(f"o ZIP não tem a planilha com {trecho!r} da base municipal")


def _linhas(arquivo: zipfile.ZipFile, membro: str, aba: str | None) -> list[dict[str, Any]]:
    """Linhas da aba como dicionário pelo código da coluna (a linha que começa com cod_IBGE)."""
    livro = openpyxl.load_workbook(io.BytesIO(arquivo.read(membro)), read_only=True)
    folha = livro[aba] if aba else livro.worksheets[0]
    cabecalho: tuple[Any, ...] | None = None
    saida = []
    for linha in folha.iter_rows(values_only=True):
        if cabecalho is None:
            if linha and linha[0] == "cod_IBGE":
                cabecalho = linha
            continue
        if not linha or not isinstance(linha[0], int | float):
            continue
        saida.append({c: v for c, v in zip(cabecalho, linha, strict=False) if c})
    livro.close()
    return saida


def _texto(valor: Any) -> str:
    if valor is None:
        return ""
    if isinstance(valor, datetime):
        return valor.date().isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor).strip()


def _soma(*valores: Any) -> str:
    """Soma só se nenhuma parcela vier como texto ("Consultar dado..."): senão, sem dado,
    para não gravar só a população urbana como se fosse a atendida."""
    if any(v is not None and not isinstance(v, int | float) for v in valores):
        return ""
    numeros = [v for v in valores if isinstance(v, int | float)]
    return str(int(sum(numeros))) if numeros else ""


def converter(zip_path: Path, ufs: set[str], ano: int | None) -> list[dict[str, str]]:
    with zipfile.ZipFile(zip_path) as arquivo:
        membro_ind = _membro(arquivo, "AGUA_Indicadores")
        membro_inf = _membro(arquivo, "Gestao Tecnica Agua")
        achado = re.search(r"_(\d{4})\.xlsx$", membro_ind)
        ano_ref = ano or (int(achado.group(1)) if achado else None)
        if ano_ref is None:
            raise SystemExit("ano de referência não está no nome do arquivo: use --ano")
        indicadores = {
            int(r["cod_IBGE"]): r
            for r in _linhas(arquivo, membro_ind, "Estruturais e Operacionais")
        }
        informacoes = _linhas(arquivo, membro_inf, None)
    saida = []
    for info in informacoes:
        uf = _texto(info.get("UF")).upper()
        if ufs and uf not in ufs:
            continue
        codigo = int(info["cod_IBGE"])
        ind = indicadores.get(codigo, {})
        linha = {
            "codigo_ibge": str(codigo),
            "ano": str(ano_ref),
            "uf": uf,
            "municipio": _texto(info.get("Município")),
            "prestador": _texto(info.get("CAD0005")),
            "sigla_prestador": _texto(info.get("CAD0006")),
            "natureza_juridica": _texto(info.get("CAD0002")),
            "populacao_total": _texto(info.get("DFE0001")),
            "populacao_atendida": _soma(info.get("GTA0001"), info.get("GTA0002")),
            "instrumento_delegacao": _texto(info.get("CAD2004")),
            "termino_delegacao": _texto(info.get("CAD2006")),
            "fonte": f"SINISA {ano_ref}",
        }
        for codigo_ind, coluna in INDICADORES.items():
            valor = ind.get(codigo_ind)
            linha[coluna] = _texto(valor) if isinstance(valor, int | float) else ""
        saida.append(linha)
    return saida


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("zip", type=Path, help="SINISA_Resultados_Ref<ano>.zip")
    parser.add_argument("--saida", type=Path, required=True, help="CSV a gravar")
    parser.add_argument("--uf", action="append", default=[], help="Só estas UFs (repetível)")
    parser.add_argument("--ano", type=int, help="Ano de referência (padrão: o do nome)")
    args = parser.parse_args()
    linhas = converter(args.zip, {u.upper() for u in args.uf}, args.ano)
    with args.saida.open("w", encoding="utf-8", newline="") as destino:
        escritor = csv.DictWriter(destino, fieldnames=COLUNAS)
        escritor.writeheader()
        escritor.writerows(linhas)
    print(f"gravado {args.saida}: {len(linhas)} municípios", file=sys.stderr)


if __name__ == "__main__":
    main()
