#!/usr/bin/env python3
r"""
Etapa 19b - Quanto muda o resultado com a divisão v1.2 (pares juntos)? Só leitura. Pergunta 4 do professor (30/11).

Compara o treino na divisão v1.1 com o treino na v1.2, da mesma rede e semente, de dois jeitos:
  1. cada um no seu próprio teste (o da v1.2 é menor: perdeu as imagens que tinham "irmã" no treino);
  2. os dois nas MESMAS imagens: as do teste que não mudaram de split (comparação justa, mesmo conjunto).
Usa predicoes_teste.csv e config.json da Etapa 12 (limiar de cada treino, calibrado na sua validação).
Uso: .\.venv\Scripts\python.exe scripts\19b_comparar_v12.py [--antes efficientnet_b0_torchvision --depois efficientnet_b0_v12]
Saída: relatorios/19_pares/comparacao.txt
"""
import argparse, csv, json
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def ler(c):
    with open(c, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def metr(linhas, lim):
    fogo = [l for l in linhas if l["classe_real"] == "Fire"]; sem = [l for l in linhas if l["classe_real"] != "Fire"]
    fn = sum(float(l["prob_fogo"]) < lim for l in fogo); fp = sum(float(l["prob_fogo"]) >= lim for l in sem)
    vp = len(fogo) - fn
    rec = vp / len(fogo) if fogo else float("nan"); pre = vp / (vp + fp) if vp + fp else float("nan")
    f2 = 5 * pre * rec / (4 * pre + rec) if pre + rec else 0.0
    return dict(n=len(linhas), recall=rec, f2=f2, fn=fn, fp=fp)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--antes", default="efficientnet_b0_torchvision")
    ap.add_argument("--depois", default="efficientnet_b0_v12")
    a = ap.parse_args()
    t = RAIZ / "relatorios/12_treino"
    for n in (a.antes, a.depois):
        if not (t / n / "predicoes_teste.csv").is_file():
            raise SystemExit(f"[PARADO] Falta o treino {n} (relatorios/12_treino/{n}/predicoes_teste.csv).")
    lim = {n: json.loads((t / n / "config.json").read_text(encoding="utf-8"))["limiar_calibrado_na_validacao"] for n in (a.antes, a.depois)}
    pa = {Path(l["path"]).name: l for l in ler(t / a.antes / "predicoes_teste.csv")}
    pd = {Path(l["path"]).name: l for l in ler(t / a.depois / "predicoes_teste.csv")}
    comuns = sorted(set(pa) & set(pd))
    pct = lambda v: f"{100 * v:.1f}%".replace(".", ",")
    linha = lambda nome, m: f"  {nome:<44} {m['n']:>4}   {pct(m['recall']):>7}   {pct(m['f2']):>7}   {m['fn']:>4}   {m['fp']:>4}"
    txt = [f"Etapa 19b | v1.1 ({a.antes}, limiar {lim[a.antes]:.3f}) x v1.2 ({a.depois}, limiar {lim[a.depois]:.3f})", "",
           f"  {'conjunto':<44} {'n':>4}   {'recall':>7}   {'F2':>7}   {'FN':>4}   {'FP':>4}",
           linha(f"v1.1 no próprio teste", metr(list(pa.values()), lim[a.antes])),
           linha(f"v1.2 no próprio teste", metr(list(pd.values()), lim[a.depois])),
           linha(f"v1.1 nas {len(comuns)} imagens comuns", metr([pa[k] for k in comuns], lim[a.antes])),
           linha(f"v1.2 nas {len(comuns)} imagens comuns", metr([pd[k] for k in comuns], lim[a.depois])), "",
           f"Imagens do teste da v1.1 que saíram do teste na v1.2: {len(set(pa) - set(pd))}.",
           "Leitura: se v1.1 e v1.2 ficam iguais nas imagens comuns, os pares não inflavam o resultado. Uma diferença de",
           "1 ou 2 imagens está dentro da variação por semente (Etapa 17: fogo perdido de 0 a 4 só trocando a semente)."]
    sai = RAIZ / "relatorios/19_pares"; sai.mkdir(parents=True, exist_ok=True)
    (sai / "comparacao.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    print("\n".join(txt))


if __name__ == "__main__":
    main()
