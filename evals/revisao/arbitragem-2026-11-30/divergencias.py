"""Divergências entre o gabarito de referência auditado e as extrações (replay) de modelos
fortes, para arbitragem independente. Uso (no worktree):
    uv run python <este arquivo> <pasta_saida> modelo1 modelo2 ...
Disputa: item do gabarito que nenhum modelo forte achou, item em dúvida, e item que algum
modelo achou e o gabarito não tem (candidato a faltante).
"""

import json
import sys
from pathlib import Path
from typing import Any

from radar.analise import CacheArquivos, ProvedorComCache, carregar_config_ia
from radar.analise.evals import (
    _IGUAIS_NA_LISTA,
    CATEGORICOS,
    ESCALARES,
    EXTRAS_AUDITADOS,
    _gabaritos,
    _Medidor,
    _perto,
    _sem_texto,
    _valor_categorico,
    itens_com_id,
    ler_texto,
    slug,
)
from radar.analise.extrator import extrair_exigencias

RAIZ = Path("evals")
saida = Path(sys.argv[1])
modelos = sys.argv[2:]
saida.mkdir(parents=True, exist_ok=True)
config = carregar_config_ia(Path("config/ia.toml"))
provedor = _Medidor(
    ProvedorComCache(None, CacheArquivos(RAIZ / "respostas"), "replay", config),
    config,
    coletar_ausentes=True,
)


def iguais(metrica: str, a: Any, b: Any) -> bool:
    base = metrica.split(".")[0]
    if metrica in ESCALARES:
        return _perto(a.numero, b.numero)
    if metrica in CATEGORICOS:
        return _valor_categorico(metrica, a) == _valor_categorico(metrica, b)
    return _IGUAIS_NA_LISTA[base](a, b)


def itens(exig: Any) -> list[tuple[str, int, Any]]:
    return [(m, i, it) for m, i, it, _ in itens_com_id(exig) if m not in EXTRAS_AUDITADOS]


resumo = {"editais": 0, "disputas_ref": 0, "candidatos": 0, "sem_replay": []}
for _, gab in _gabaritos(RAIZ, "referencia"):
    if gab.fora_da_metrica:
        continue
    texto = ler_texto(RAIZ, gab.edital)
    previstos: dict[str, Any] = {}
    for modelo in modelos:
        if _sem_texto(texto.paginas):
            continue
        antes = len(getattr(provedor, "ausentes", []))
        try:
            ext = extrair_exigencias(
                texto.paginas,
                provedor,
                modelo,
                config,
                texto.valor_estimado,
                paginas_de_retificacao=frozenset(texto.paginas_de_retificacao),
                paginas_informativas=frozenset(texto.paginas_informativas),
            )
        except Exception as erro:
            resumo["sem_replay"].append(f"{gab.edital}:{modelo}:{type(erro).__name__}")
            continue
        if len(provedor.ausentes) > antes:  # replay sem todas as respostas gravadas
            resumo["sem_replay"].append(f"{gab.edital}:{modelo}:ausentes")
            continue
        previstos[modelo] = ext.exigencias
    if len(previstos) < len(modelos):
        continue
    duvidas = gab.ids_em_duvida()
    ref = gab.exigencias
    disputas, candidatos = [], []
    for metrica, indice, item, ident in itens_com_id(ref):
        if metrica in EXTRAS_AUDITADOS:
            continue
        apoio = [
            m
            for m, p in previstos.items()
            if any(mm == metrica and iguais(metrica, item, it) for mm, _, it in itens(p))
        ]
        if ident in duvidas or not apoio:
            disputas.append(
                {
                    "campo": metrica.split(".")[0],
                    "indice": None if indice < 0 else indice,
                    "metrica": metrica,
                    "item": json.loads(item.model_dump_json()),
                    "motivo": "duvida da auditoria"
                    if ident in duvidas
                    else "nenhum modelo forte achou",
                }
            )
    for modelo, p in previstos.items():
        for metrica, _, it in itens(p):
            no_ref = any(mm == metrica and iguais(metrica, it, r) for mm, _, r in itens(ref))
            if no_ref:
                continue
            igual = next(
                (
                    c
                    for c in candidatos
                    if c["metrica"] == metrica and iguais(metrica, it, c["_obj"])
                ),
                None,
            )
            if igual:
                if modelo not in igual["modelos"]:
                    igual["modelos"].append(modelo)
                continue
            candidatos.append(
                {
                    "campo": metrica.split(".")[0],
                    "metrica": metrica,
                    "item": json.loads(it.model_dump_json()),
                    "modelos": [modelo],
                    "_obj": it,
                }
            )
    for c in candidatos:
        del c["_obj"]
    (saida / f"{slug(gab.edital)}.json").write_text(
        json.dumps(
            {"edital": gab.edital, "disputas_ref": disputas, "candidatos": candidatos},
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    resumo["editais"] += 1
    resumo["disputas_ref"] += len(disputas)
    resumo["candidatos"] += len(candidatos)
print(json.dumps(resumo, ensure_ascii=False, indent=1))
