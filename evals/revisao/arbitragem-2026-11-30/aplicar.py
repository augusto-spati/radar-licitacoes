"""Aplica a arbitragem (saida/<slug>.json) aos gabaritos de evals/referencia/ como uma segunda
rodada de auditoria. Itens sem divergência ficam `confirma` (consenso do gabarito com os dois
modelos fortes); disputas e candidatos seguem o árbitro. Uso (no worktree):
    uv run --no-sync python aplicar.py <pasta_divergencias> <pasta_saida> <relatorio.md>
"""

import json
import sys
from collections import Counter
from pathlib import Path

from radar.analise import escrever_gabarito
from radar.analise.auditoria import (
    AuditoriaEdital,
    Faltante,
    ItemAuditado,
    aplicar_auditoria,
    relatorio_auditoria,
)
from radar.analise.evals import Gabarito, slug

ORIGEM = "referencia:sonnet-4-6+auditoria:opus+arbitragem:fable-5-2"
divergencias, saidas, relatorio = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
resultados, totais, problemas = [], Counter(), []
for arq_saida in sorted(saidas.glob("*.json")):
    arb = json.loads(arq_saida.read_text(encoding="utf-8"))
    div = json.loads((divergencias / arq_saida.name).read_text(encoding="utf-8"))
    destino = Path("evals/referencia") / f"{slug(div['edital'])}.json"
    gab = Gabarito.model_validate_json(destino.read_text(encoding="utf-8"))
    ex = gab.exigencias
    vereditos = {(d["campo"], d.get("indice")): d for d in arb.get("disputas_ref", [])}
    esperadas = {(d["campo"], d.get("indice")) for d in div["disputas_ref"]}
    if set(vereditos) != esperadas:
        problemas.append(f"{arq_saida.name}: disputas não fecham {esperadas ^ set(vereditos)}")
        continue
    itens = []
    for campo, valor in ex:
        if isinstance(valor, list):
            pares = [(campo, i) for i in range(len(valor))]
        elif valor is not None:
            pares = [(campo, None)]
        else:
            pares = []
        for par in pares:
            v = vereditos.get(par)
            if v is None:
                itens.append(
                    ItemAuditado(
                        campo=par[0],
                        indice=par[1],
                        veredito="confirma",
                        motivo="arbitragem: consenso com Opus 5.5/Sonnet 5.5",
                    )
                )
            else:
                ver = v["veredito"]
                totais[f"ref:{ver}"] += 1
                itens.append(
                    ItemAuditado(
                        campo=par[0],
                        indice=par[1],
                        veredito=ver,
                        motivo=f"arbitragem (Fable 5.2): {v.get('motivo', '')}",
                        correcao=v.get("correcao"),
                        pagina_verificada=v.get("pagina_verificada"),
                    )
                )
    faltantes = []
    for c in arb.get("candidatos", []):
        totais[f"cand:{c['veredito']}"] += 1
        if c["veredito"] == "aceita" and c.get("item"):
            faltantes.append(
                Faltante(
                    campo=c["campo"],
                    item=c["item"],
                    motivo=f"arbitragem (Fable 5.2): {c.get('motivo', '')}",
                )
            )
    if len(arb.get("candidatos", [])) != len(div["candidatos"]):
        problemas.append(
            f"{arq_saida.name}: candidatos {len(arb.get('candidatos', []))} de "
            f"{len(div['candidatos'])}"
        )
    auditoria = AuditoriaEdital(edital=div["edital"], itens=itens, faltantes=faltantes)
    try:
        novo, r = aplicar_auditoria(gab, auditoria)
    except ValueError as erro:
        problemas.append(f"{arq_saida.name}: {erro}")
        continue
    escrever_gabarito(destino, novo.model_copy(update={"origem": ORIGEM}))
    resultados.append(r)
relatorio.write_text(relatorio_auditoria(resultados, {}), encoding="utf-8")
print(
    json.dumps(
        {"aplicados": len(resultados), "totais": totais, "problemas": problemas},
        ensure_ascii=False,
        indent=1,
    )
)
