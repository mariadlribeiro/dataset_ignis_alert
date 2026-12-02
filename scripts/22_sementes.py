#!/usr/bin/env python3
r"""
Etapa 22 - EFEITO DOS NEGATIVOS DIFÍCEIS COM 3 SEMENTES. Não treina nem roda rede: lê as predições já salvas
pela Etapa 12 (validação) e pela Etapa 20 (externo e negativos difíceis).

Por que: a Etapa 21 mostrou que trocar só a semente muda o resultado tanto quanto o efeito que queremos medir
(o limiar escolhido na validação variou de 0,06 a 0,50). Então comparamos de dois jeitos:
  A) MESMA SEMENTE: <base>_sX contra <outra>_sX, cada uma com o seu limiar da validação (o que iria para o uso),
     imagem por imagem (McNemar exato). Um efeito real deveria aparecer nas três sementes.
  B) MÉDIA DAS SEMENTES: a probabilidade de fogo de cada imagem é a média das três redes; o limiar é escolhido
     na média da VALIDAÇÃO (maior F2, como na Etapa 12). Reduz a variação entre sementes. Custa 3x no uso.
Regra de rótulo: a atual (só chama visível é fogo; fumaça sem chama conta como sem fogo).

Uso (PowerShell, na raiz, depois do 20_imagens_novas.py avaliar com todas as versões juntas):
  .\.venv\Scripts\python.exe scripts\22_sementes.py
  .\.venv\Scripts\python.exe scripts\22_sementes.py --bases efficientnet_b0_v12 efficientnet_b0_v12_neg --sementes "" _s7 _s2026
("" é a semente 42, a padrão, que não tem sufixo no nome.)
Saídas: relatorios/22_sementes/ (resumo.txt, mesma_semente.csv, media_sementes.csv)
"""
import argparse, csv, math, sys
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
T12 = RAIZ / "relatorios/12_treino"
T20 = RAIZ / "relatorios/20_imagens_novas"
SAI = RAIZ / "relatorios/22_sementes"

GRUPOS = [  # nome, filtro, deve alarmar?
    ("fogo no externo", lambda r: r["grupo"] == "externo" and r["fogo"] == "sim", True),
    ("sem fogo no externo", lambda r: r["grupo"] == "externo" and r["fogo"] == "nao", False),
    ("fumaça sem chama (externo)", lambda r: r["grupo"] == "externo" and r["fogo"] == "nao" and r["fumaca"] == "sim", False),
    ("negativos difíceis", lambda r: r["grupo"] == "negativo", False),
    ("pôr ou nascer do sol", lambda r: r["grupo"] == "negativo" and r["cena"] == "por_do_sol", False),
    ("luzes à noite", lambda r: r["grupo"] == "negativo" and r["cena"] == "luzes_noite", False),
]


def ler(c):
    if not c.is_file(): sys.exit(f"[PARADO] Falta {c.relative_to(RAIZ)}")
    with open(c, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def gravar(c, linhas, cols):
    with open(c, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", lineterminator="\n"); w.writeheader(); w.writerows(linhas)


def wilson(k, n, z=1.96):
    if not n: return float("nan"), float("nan")
    p = k / n; d = 1 + z * z / n; c = (p + z * z / (2 * n)) / d
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - m), min(1.0, c + m)


def pct(v): return "—" if v != v else f"{100 * v:.1f}%".replace(".", ",")


def taxa(k, n):
    if not n: return "—"
    lo, hi = wilson(k, n); return f"{k}/{n} = {pct(k / n)} ({pct(lo)} a {pct(hi)})"


def mcnemar(b, c):
    n = b + c
    return 1.0 if n == 0 else min(1.0, 2 * sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


def f2(vp, fp, fn):
    pre = vp / (vp + fp) if vp + fp else 0.0; rec = vp / (vp + fn) if vp + fn else 0.0
    return 5 * pre * rec / (4 * pre + rec) if pre + rec else 0.0


def calibrar(ps, ys):
    """Maior F2; empate: o maior limiar. Mesmo critério da Etapa 12 (que começa em 0,5 e só troca se F2 melhora)."""
    def m(t):
        vp = sum(p >= t and y for p, y in zip(ps, ys)); fp = sum(p >= t and not y for p, y in zip(ps, ys))
        return f2(vp, fp, sum(y for y in ys) - vp)
    melhor, lim = m(0.5), 0.5
    for t in sorted(set(round(p, 4) for p in ps)):
        v = m(t)
        if v > melhor + 1e-12: melhor, lim = v, t
    return lim


def auc(pos, neg):
    if not pos or not neg: return float("nan")
    return sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bases", nargs=2, default=["efficientnet_b0_v12", "efficientnet_b0_v12_neg"],
                    help="as duas receitas a comparar (sem o sufixo da semente)")
    ap.add_argument("--sementes", nargs="+", default=["", "_s7", "_s2026"], help='sufixos; "" = semente 42')
    a = ap.parse_args()
    b1, b2 = a.bases
    nome_s = lambda s: s[2:] if s else "42"

    # predições da Etapa 20: mesmas imagens, mesma ordem, em todas as versões
    P = {b + s: ler(T20 / f"predicoes_{b + s}.csv") for b in a.bases for s in a.sementes}
    chave = lambda r: (r["codigo"], r["grupo"], r["fogo"], r["fumaca"], r["cena"])
    ref = [chave(r) for r in next(iter(P.values()))]
    for v, rows in P.items():
        if [chave(r) for r in rows] != ref:
            sys.exit(f"[PARADO] predicoes_{v}.csv não tem as mesmas imagens das outras. Rode o 20_imagens_novas.py avaliar com todas juntas.")
    base = next(iter(P.values()))
    lim_val = {}
    for v in P:
        cfg = T12 / v / "config.json"
        if not cfg.is_file(): sys.exit(f"[PARADO] Falta {cfg.relative_to(RAIZ)}")
        import json; lim_val[v] = float(json.loads(cfg.read_text(encoding="utf-8"))["limiar_calibrado_na_validacao"])

    txt = [f"Etapa 22 (sementes) | {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
           f"comparação: {b1}  x  {b2} | sementes: {', '.join(nome_s(s) for s in a.sementes)}",
           f"imagens: externo {sum(r['grupo'] == 'externo' for r in base)} | negativos difíceis {sum(r['grupo'] == 'negativo' for r in base)}",
           "regra: só chama visível é fogo (fumaça sem chama = sem fogo)", ""]

    # ---------------- A) mesma semente
    txt += ["=" * 100, "A) MESMA SEMENTE, cada rede com o seu limiar da validação (McNemar exato, imagem por imagem)", "=" * 100]
    lin_a = []
    for s in a.sementes:
        v1, v2 = b1 + s, b2 + s
        al1 = [r["alarme"] == "1" for r in P[v1]]; al2 = [r["alarme"] == "1" for r in P[v2]]
        txt.append(f"\nsemente {nome_s(s)} | limiar {v1} {lim_val[v1]:.3f} | {v2} {lim_val[v2]:.3f}")
        for g, f, pos in GRUPOS:
            idx = [i for i, r in enumerate(base) if f(r)]
            ok1 = [al1[i] == pos for i in idx]; ok2 = [al2[i] == pos for i in idx]
            b = sum(x and not y for x, y in zip(ok1, ok2)); c = sum(y and not x for x, y in zip(ok1, ok2)); p = mcnemar(b, c)
            lado = "" if p >= 0.05 else (f"  <- {b2} melhor" if c > b else f"  <- {b1} melhor")
            medida = "acertos"
            txt.append(f"  {g:28s} {medida} {sum(ok1):3d} x {sum(ok2):3d} | só a 1ª acerta {b:2d}, só a 2ª {c:2d} | p={p:.4f}{lado}")
            lin_a.append({"semente": nome_s(s), "grupo": g, "n": len(idx), "versao_1": v1, "versao_2": v2,
                          "acertos_1": sum(ok1), "acertos_2": sum(ok2), "so_1": b, "so_2": c, "p": round(p, 5)})
    txt.append("\nResumo (p < 0,05 a favor de cada lado, nas sementes):")
    for g, _, _ in GRUPOS:
        ls = [l for l in lin_a if l["grupo"] == g]
        v2m = sum(l["p"] < 0.05 and l["so_2"] > l["so_1"] for l in ls); v1m = sum(l["p"] < 0.05 and l["so_1"] > l["so_2"] for l in ls)
        txt.append(f"  {g:28s} {b2} melhor em {v2m} de {len(ls)} | {b1} melhor em {v1m} de {len(ls)}")

    # ---------------- B) média das sementes
    txt += ["", "=" * 100, "B) MÉDIA DAS SEMENTES (probabilidade média; limiar escolhido na média da validação)", "=" * 100]
    lin_b, alarmes = [], {}
    for b in a.bases:
        vs = [b + s for s in a.sementes]
        V = [{r["path"]: float(r["prob_fogo"]) for r in ler(T12 / v / "predicoes_validacao.csv")} for v in vs]
        lab = {r["path"]: r["classe_real"] == "Fire" for r in ler(T12 / vs[0] / "predicoes_validacao.csv")}
        if any(set(d) != set(lab) for d in V): sys.exit(f"[PARADO] As validações de {vs} não têm as mesmas imagens.")
        ks = sorted(lab); pv = [sum(d[k] for d in V) / len(V) for k in ks]
        lim = calibrar(pv, [lab[k] for k in ks])
        p = [sum(float(P[v][i]["prob_fogo"]) for v in vs) / len(vs) for i in range(len(base))]
        al = [x >= lim for x in p]; alarmes[b] = al
        pos = [p[i] for i, r in enumerate(base) if r["grupo"] == "externo" and r["fogo"] == "sim"]
        neg = [p[i] for i, r in enumerate(base) if r["grupo"] == "externo" and r["fogo"] == "nao"]
        sol = [p[i] for i, r in enumerate(base) if r["grupo"] == "negativo" and r["cena"] == "por_do_sol"]
        txt.append(f"\n{b} (média de {len(vs)} sementes) | limiar {lim:.3f}")
        lin = {"versao": b + "_media", "sementes": len(vs), "limiar": round(lim, 4),
               "auc_externo": round(auc(pos, neg), 4), "auc_fogo_por_do_sol": round(auc(pos, sol), 4)}
        for g, f, pos_ in GRUPOS:
            idx = [i for i, r in enumerate(base) if f(r)]; k = sum(al[i] for i in idx)
            rot = "recall (alarmou)" if pos_ else "alarme falso"
            txt.append(f"  {g:28s} {rot:16s} {taxa(k, len(idx))}")
            lin[g] = round(k / len(idx), 4) if idx else ""
        t90 = sorted(pos)[int(math.floor(0.10 * len(pos)))]   # limiar que dá 90% de recall no externo (análise)
        sol90 = sum(q >= t90 for q in sol); neg90 = sum(q >= t90 for q in neg)
        txt.append(f"  sem limiar: AUC externo {lin['auc_externo']:.3f} | AUC fogo x pôr do sol {lin['auc_fogo_por_do_sol']:.3f}")
        txt.append(f"  com o MESMO recall de 90% no externo (limiar {t90:.3f}, escolhido no próprio externo; só para comparar):"
                   f" pôr do sol {taxa(sol90, len(sol))} | sem fogo no externo {taxa(neg90, len(neg))}")
        lin |= {"limiar_recall90": round(t90, 4), "por_do_sol_recall90": round(sol90 / len(sol), 4), "externo_fa_recall90": round(neg90 / len(neg), 4)}
        lin_b.append(lin)
    txt.append(f"\nMcNemar, média {b1} x média {b2}:")
    A, B = alarmes[b1], alarmes[b2]
    for g, f, pos in GRUPOS:
        idx = [i for i, r in enumerate(base) if f(r)]
        b = sum((A[i] == pos) and not (B[i] == pos) for i in idx); c = sum((B[i] == pos) and not (A[i] == pos) for i in idx); p = mcnemar(b, c)
        lado = "" if p >= 0.05 else (f"  <- {b2} melhor" if c > b else f"  <- {b1} melhor")
        txt.append(f"  {g:28s} só {b1} acerta {b:2d}, só {b2} {c:2d} | p={p:.4f}{lado}")

    # cada semente sozinha, para mostrar a faixa
    txt += ["", "Faixa entre sementes (cada rede sozinha, limiar da validação):"]
    for b in a.bases:
        for g, f, pos in GRUPOS:
            idx = [i for i, r in enumerate(base) if f(r)]
            vals = [sum(P[b + s][i]["alarme"] == "1" for i in idx) / len(idx) for s in a.sementes]
            txt.append(f"  {b:28s} {g:28s} {pct(min(vals))} a {pct(max(vals))}")

    txt += ["", "Leitura:",
            "  * Na parte A, um efeito só conta como real se aparece nas três sementes; se muda de lado, é ruído de semente/limiar.",
            "  * Na parte B, a média tira boa parte desse ruído; o preço é rodar três redes no uso (3x tempo e memória).",
            "  * Os limiares da validação empatam muito (a validação está quase saturada); o desempate muda o ponto de operação.",
            "    Por isso a comparação justa é a de MESMO recall (parte B) e a AUC: elas não dependem do limiar escolhido.",
            "  * Nenhuma imagem do externo nem dos negativos difíceis entrou no treino; o limiar só olha a validação."]
    SAI.mkdir(parents=True, exist_ok=True)
    gravar(SAI / "mesma_semente.csv", lin_a, list(lin_a[0]))
    gravar(SAI / "media_sementes.csv", lin_b, list(lin_b[0]))
    (SAI / "resumo.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    print("\n".join(txt))
    print(f"\n[OK] Relatórios em {SAI}")


if __name__ == "__main__":
    main()
