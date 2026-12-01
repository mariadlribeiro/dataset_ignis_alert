#!/usr/bin/env python3
r"""
Etapa 18b - KAPPA DE COHEN entre a segunda revisora (cega, Etapa 18a) e o rótulo humano do dataset. Só leitura.

Para fogo, fumaça e ambiente: concordância simples com intervalo de 95% (Wilson), kappa de Cohen, matriz de
confusão e a lista das divergências (para desempate). "incerto" de qualquer lado é contado à parte e fica fora do kappa,
como no GUIA_ROTULAGEM (incerto não entra em métrica). Na fumaça, só entram as imagens cuja fumaça no dataset
veio de revisão humana.
Leitura usual do kappa (Landis e Koch): < 0,40 fraca; 0,41–0,60 moderada; 0,61–0,80 substancial; > 0,80 quase perfeita.

Uso: .\.venv\Scripts\python.exe scripts\18b_kappa.py --revisora heduarda
Saídas em relatorios/18_kappa/: kappa_<revisora>.txt, divergencias_<revisora>.csv
Se a revisora for a mesma pessoa que deu os rótulos do dataset, use --intra (concordância intra-avaliadora).
"""
import argparse, csv, math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CAMPOS = ["fogo", "fumaca", "ambiente"]


def ler(c):
    with open(c, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def wilson(k, n, z=1.96):
    if not n: return float("nan"), float("nan")
    p = k / n; d = 1 + z * z / n; c = (p + z * z / (2 * n)) / d
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - m), min(1.0, c + m)


def kappa(pares):
    n = len(pares)
    if not n: return float("nan")
    po = sum(a == b for a, b in pares) / n
    ca, cb = Counter(a for a, _ in pares), Counter(b for _, b in pares)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return float("nan") if pe == 1 else (po - pe) / (1 - pe)


def leitura(k):
    if k != k: return "indefinido"
    return "fraca" if k <= 0.40 else "moderada" if k <= 0.60 else "substancial" if k <= 0.80 else "quase perfeita"


def f(v): return f"{100 * v:.1f}%".replace(".", ",")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--revisora", default="heduarda")
    ap.add_argument("--intra", action="store_true", help="a revisora é a mesma pessoa que deu os rótulos do dataset (concordância intra-avaliadora)")
    a = ap.parse_args()
    pasta = RAIZ / "relatorios/18_kappa"
    amostra = {r["codigo"]: r for r in ler(pasta / "amostra.csv")}
    arq = pasta / f"revisao_kappa_{a.revisora}_preenchida.csv"
    if not arq.is_file():
        raise SystemExit(f"[PARADO] Falta {arq}. A revisora exporta pela página e o arquivo vem para esta pasta.")
    rev = {r["codigo"]: r for r in ler(arq)}
    vazias = [c for c in amostra if not all(rev.get(c, {}).get(k) for k in CAMPOS)]
    txt = [f"Etapa 18b | {datetime.now(timezone.utc).isoformat(timespec='seconds')} | revisora {a.revisora} (cega) x rótulo humano do dataset | "
           + ("INTRA-AVALIADORA: mesma pessoa que rotulou o dataset, em outro momento" if a.intra else "ENTRE REVISORAS"),
           f"imagens na amostra: {len(amostra)} | completas: {len(amostra) - len(vazias)}" + (f" | sem resposta completa: {len(vazias)} (ficam de fora)" if vazias else ""), ""]
    div = []
    for campo in CAMPOS:
        pares, inc = [], 0
        for c, r in amostra.items():
            if c in vazias: continue
            if campo == "fumaca" and r.get("fonte_fumaca") != "revisao_humana": continue   # só compara rótulo humano
            x, y = rev[c][campo], r[f"{campo}_dataset"]
            if "incerto" in (x, y):
                inc += 1
                if x != y: div.append({"codigo": c, "campo": campo, "revisora": x, "dataset": y, "destino": r["destino"]})
                continue
            pares.append((x, y))
            if x != y: div.append({"codigo": c, "campo": campo, "revisora": x, "dataset": y, "destino": r["destino"]})
        k = sum(x == y for x, y in pares); n = len(pares); lo, hi = wilson(k, n); kp = kappa(pares)
        txt += [f"{campo.upper()}: concordância {k}/{n} = {f(k / n) if n else '—'} (95%: {f(lo)} a {f(hi)}) | kappa {kp:.2f} ({leitura(kp)})"
                .replace(".", ",", 1) if n else f"{campo.upper()}: sem pares", f"  com 'incerto' de algum lado (fora do kappa): {inc}"]
        cats = sorted({v for p in pares for v in p})
        if cats:
            txt.append("  matriz (linhas = revisora, colunas = dataset): " + " | ".join(cats))
            m = Counter(pares)
            for x in cats: txt.append(f"    {x:<10}" + "".join(f"{m[(x, y)]:>10}" for y in cats))
        txt.append("")
    txt += ["Leitura: kappa corrige a concordância pelo acaso. Com uma classe muito rara, o kappa pode sair baixo mesmo",
            "com concordância alta (paradoxo da prevalência); por isso os dois números são reportados.",
            "O rótulo do dataset foi dado por uma pessoa que, na fonte 1, via a sugestão do CLIP; a segunda revisora não viu nada.",
            "Divergências não mudam o dataset: o desempate é uma decisão humana registrada à parte."]
    with open(pasta / f"divergencias_{a.revisora}.csv", "w", newline="", encoding="utf-8") as fo:
        w = csv.DictWriter(fo, fieldnames=["codigo", "campo", "revisora", "dataset", "destino"], lineterminator="\n")
        w.writeheader(); w.writerows(div)
    (pasta / f"kappa_{a.revisora}.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    print("\n".join(txt)); print(f"[OK] {pasta / f'kappa_{a.revisora}.txt'} | divergências: {len(div)} em divergencias_{a.revisora}.csv")


if __name__ == "__main__":
    main()
