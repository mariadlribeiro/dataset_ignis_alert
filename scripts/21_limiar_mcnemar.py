#!/usr/bin/env python3
r"""
Etapa 21 - LIMIAR CALIBRADO NO EXTERNO e COMPARAÇÃO PAREADA (McNemar). Não treina nem roda rede: só lê as
predições que a Etapa 20 (avaliar) já salvou em relatorios/20_imagens_novas/predicoes_<versao>.csv.

1) Divide o EXTERNO (outra fonte, rótulo humano cego) em duas metades fixas, estratificadas por fogo e fumaça:
     CALIBRAÇÃO -> escolhe o limiar de cada versão (maior F2, o mesmo critério da Etapa 12)
     FINAL      -> intocada: só mede, uma vez, com o limiar escolhido na outra metade
   Os negativos difíceis (pôr do sol, luzes à noite...) não entram na calibração; são medidos inteiros.
2) Compara as versões aos pares, imagem por imagem, com o teste exato de McNemar (só os pares discordantes
   contam) e correção de Holm dentro de cada medida. Também compara a AUC externa (sem limiar) por bootstrap pareado.
3) Mostra tudo nas duas regras para fumaça sem chama, para a decisão ser tomada com números:
     chama  : fumaça sem chama é "sem fogo" (regra atual do GUIA_ROTULAGEM); alarme nela é alarme falso
     fumaca : fumaça sem chama também deve alarmar; alarme nela é acerto, não alarmar é perda
   A rede é a mesma nas duas; muda só o que conta como acerto.

Uso (PowerShell, na raiz do repositório, depois do 20_imagens_novas.py avaliar):
  .\.venv\Scripts\python.exe scripts\21_limiar_mcnemar.py
  .\.venv\Scripts\python.exe scripts\21_limiar_mcnemar.py --versoes efficientnet_b0_v12 efficientnet_b0_v12_neg efficientnet_b0_torchvision efficientnet_b0_cor
Saídas: relatorios/21_limiar_mcnemar/ (resumo.txt, limiares.csv, mcnemar.csv, divisao_externo.csv)
"""
import argparse, csv, math, random, sys
from collections import Counter
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ENT = RAIZ / "relatorios/20_imagens_novas"
SAI = RAIZ / "relatorios/21_limiar_mcnemar"
CENAS = {"por_do_sol": "Pôr ou nascer do sol", "luzes_noite": "Luzes à noite", "nuvens": "Nuvens",
         "neblina": "Neblina ou névoa", "reflexo_brilho": "Reflexo ou brilho de sol", "outono": "Folhagem de outono"}


def ler(c):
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


def positivo(x, regra):
    """Deve alarmar? chama: só chama visível. fumaca: chama ou fumaça (incerto em fumaça conta como não)."""
    return x["fogo"] == "sim" or (regra == "fumaca" and x["fumaca"] == "sim")


def f2(vp, fp, fn):
    pre = vp / (vp + fp) if vp + fp else 0.0; rec = vp / (vp + fn) if vp + fn else 0.0
    return 5 * pre * rec / (4 * pre + rec) if pre + rec else 0.0


def calibrar(ps, ys, criterio="f2", alvo=0.9):
    """f2: limiar de maior F2 (empate: o maior limiar, que dá menos alarme falso), o mesmo critério da Etapa 12.
    recall: o maior limiar que ainda encontra pelo menos `alvo` dos positivos da calibração."""
    if criterio == "recall":
        pos = sorted((p for p, y in zip(ps, ys) if y), reverse=True)
        if not pos: return 0.5
        return pos[max(0, math.ceil(alvo * len(pos)) - 1)]
    melhor, lim = -1.0, 0.5
    for t in sorted(set(ps)):
        vp = sum(p >= t and y for p, y in zip(ps, ys)); fp = sum(p >= t and not y for p, y in zip(ps, ys))
        fn = sum(p < t and y for p, y in zip(ps, ys))
        v = f2(vp, fp, fn)
        if v >= melhor - 1e-12: melhor, lim = v, t
    return lim


def mcnemar(b, c):
    """Teste exato (binomial) bilateral sobre os pares discordantes b e c."""
    n = b + c
    if n == 0: return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def holm(ps):
    ordem = sorted(range(len(ps)), key=lambda i: ps[i]); aj = [0.0] * len(ps); acum = 0.0
    for r, i in enumerate(ordem):
        acum = max(acum, min(1.0, (len(ps) - r) * ps[i])); aj[i] = acum
    return aj


def auc(pos, neg):
    if not pos or not neg: return float("nan")
    s = sorted([(p, 1) for p in pos] + [(p, 0) for p in neg]); postos = {}; i = 0
    while i < len(s):
        j = i
        while j < len(s) and s[j][0] == s[i][0]: j += 1
        for k in range(i, j): postos[k] = (i + j + 1) / 2
        i = j
    soma = sum(postos[k] for k, (_, y) in enumerate(s) if y)
    return (soma - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--versoes", nargs="+", help="padrão: todas com predicoes_<versao>.csv em relatorios/20_imagens_novas")
    ap.add_argument("--semente", type=int, default=2026, help="semente da divisão do externo (fixa: não trocar depois de olhar)")
    ap.add_argument("--bootstrap", type=int, default=2000)
    ap.add_argument("--criterio", choices=("f2", "recall"), default="f2",
                    help="f2 = maior F2 (como na Etapa 12); recall = maior limiar com recall >= --recall-alvo na calibração")
    ap.add_argument("--recall-alvo", type=float, default=0.90)
    a = ap.parse_args()

    versoes = a.versoes or sorted(p.stem[len("predicoes_"):] for p in ENT.glob("predicoes_*.csv"))
    faltam = [v for v in versoes if not (ENT / f"predicoes_{v}.csv").is_file()]
    if faltam: sys.exit(f"[PARADO] Sem predições para {faltam}. Rode antes: 20_imagens_novas.py avaliar --versoes {' '.join(faltam)}")
    if len(versoes) < 2: sys.exit("[PARADO] Preciso de pelo menos duas versões.")
    P = {v: ler(ENT / f"predicoes_{v}.csv") for v in versoes}

    # as linhas precisam ser as mesmas imagens, na mesma ordem, em todas as versões
    chave = lambda r: (r["codigo"], r["grupo"], r["fogo"], r["fumaca"], r["cena"])
    ref = [chave(r) for r in P[versoes[0]]]
    for v in versoes[1:]:
        if [chave(r) for r in P[v]] != ref:
            sys.exit(f"[PARADO] predicoes_{v}.csv não tem as mesmas imagens que predicoes_{versoes[0]}.csv. "
                     "Rode o 20_imagens_novas.py avaliar com todas as versões juntas, na mesma revisão.")
    base = P[versoes[0]]
    ext = [i for i, r in enumerate(base) if r["grupo"] == "externo"]
    neg = [i for i, r in enumerate(base) if r["grupo"] == "negativo"]
    cods = [base[i]["codigo"] for i in ext]
    if len(set(cods)) != len(cods): sys.exit("[PARADO] códigos repetidos no externo.")
    prob = {v: [float(r["prob_fogo"]) for r in P[v]] for v in versoes}
    lim_val = {v: None for v in versoes}
    av = ENT / "avaliacao.csv"
    if av.is_file():
        for r in ler(av):
            if r["versao"] in lim_val: lim_val[r["versao"]] = float(r["limiar"])
    for v in versoes:   # se não achou no csv, deduz do próprio arquivo (menor prob que alarmou)
        if lim_val[v] is None:
            al = [prob[v][i] for i, r in enumerate(P[v]) if r["alarme"] == "1"]
            lim_val[v] = min(al) if al else 0.5

    # --- divisão fixa do externo: metade calibração, metade final, estratificada por (fogo, fumaça)
    SAI.mkdir(parents=True, exist_ok=True)
    arq_div = SAI / "divisao_externo.csv"
    if arq_div.is_file():
        div = {r["codigo"]: r["parte"] for r in ler(arq_div)}
        if set(div) != set(cods): sys.exit(f"[PARADO] {arq_div} não bate com o externo atual. Apague-o só se o externo mudou de propósito.")
        origem_div = f"lida de {arq_div.name} (fixa)"
    else:
        rng = random.Random(a.semente); div = {}
        estratos = {}
        for i in ext: estratos.setdefault((base[i]["fogo"], base[i]["fumaca"]), []).append(base[i]["codigo"])
        for k in sorted(estratos):
            g = sorted(estratos[k]); rng.shuffle(g)
            for j, c in enumerate(g): div[c] = "calibracao" if j % 2 == 0 else "final"
        gravar(arq_div, [{"codigo": c, "parte": div[c], "fogo": base[i]["fogo"], "fumaca": base[i]["fumaca"]}
                         for c, i in zip(cods, ext)], ["codigo", "parte", "fogo", "fumaca"])
        origem_div = f"criada agora (semente {a.semente}) e salva em {arq_div.name}"
    cal = [i for i in ext if div[base[i]["codigo"]] == "calibracao"]
    fin = [i for i in ext if div[base[i]["codigo"]] == "final"]

    txt = [f"Etapa 21 (limiar no externo + McNemar) | {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
           f"versões: {', '.join(versoes)} | critério do limiar no externo: {a.criterio}"
           + (f" (alvo {pct(a.recall_alvo)})" if a.criterio == "recall" else ""),
           f"externo {len(ext)} imagens -> calibração {len(cal)} / final {len(fin)} | divisão {origem_div}",
           "  final: " + ", ".join(f"fogo={f} fumaça={s}: {n}" for (f, s), n in sorted(Counter((base[i]['fogo'], base[i]['fumaca']) for i in fin).items())),
           f"negativos difíceis: {len(neg)} (não entram na calibração)", ""]
    lim_rows, mc_rows = [], []

    for regra, titulo in (("chama", "REGRA ATUAL: fumaça sem chama = sem fogo"),
                          ("fumaca", "REGRA ALTERNATIVA: fumaça sem chama também deve alarmar")):
        y = {i: positivo(base[i], regra) for i in ext}
        txt += ["=" * 100, titulo, "=" * 100]
        lim = {}
        for v in versoes:
            lim[v] = calibrar([prob[v][i] for i in cal], [y[i] for i in cal], a.criterio, a.recall_alvo)
        # medidas na metade final, com os dois limiares
        crit = "maior F2" if a.criterio == "f2" else f"recall >= {pct(a.recall_alvo)}"
        for nome_lim, L in (("limiar da validação (Etapa 12)", lim_val), (f"limiar calibrado na metade de calibração do externo ({crit})", lim)):
            txt.append(f"\n-- {nome_lim}; medido na METADE FINAL do externo e em todos os negativos difíceis")
            for v in versoes:
                al = lambda i: prob[v][i] >= L[v]
                vp = sum(al(i) for i in fin if y[i]); np_ = sum(y[i] for i in fin)
                fp = sum(al(i) for i in fin if not y[i]); nn = len(fin) - np_
                ng = sum(al(i) for i in neg)
                sol = [i for i in neg if base[i]["cena"] == "por_do_sol"]; luz = [i for i in neg if base[i]["cena"] == "luzes_noite"]
                txt.append(f"  {v:34s} limiar {L[v]:.3f} | recall {taxa(vp, np_)} | alarme falso {taxa(fp, nn)} | F2 {pct(f2(vp, fp, np_ - vp))}")
                txt.append(f"  {'':34s} negativos difíceis {taxa(ng, len(neg))} | pôr do sol {taxa(sum(al(i) for i in sol), len(sol))}"
                           f" | luzes à noite {taxa(sum(al(i) for i in luz), len(luz))}")
                if L is lim and nn and fp / nn > 0.5:
                    txt.append(f"  {'':34s} ATENÇÃO: limiar degenerado (alarma em mais da metade das cenas sem alvo). Com esta regra a rede"
                               " não separa o alvo do resto; o número não serve para comparar versões.")
                if regra == "chama":
                    fs = [i for i in fin if base[i]["fogo"] == "nao" and base[i]["fumaca"] == "sim"]
                    txt.append(f"  {'':34s} alarme em fumaça sem chama {taxa(sum(al(i) for i in fs), len(fs))}")
                lim_rows.append({"regra": regra, "limiar_de": "validacao" if L is lim_val else "externo_calibracao", "versao": v,
                                 "limiar": round(L[v], 4), "final_recall": round(vp / np_, 4) if np_ else "",
                                 "final_alarme_falso": round(fp / nn, 4) if nn else "", "final_f2": round(f2(vp, fp, np_ - vp), 4),
                                 "neg_alarme_falso": round(ng / len(neg), 4) if neg else "",
                                 "por_do_sol_alarme_falso": round(sum(al(i) for i in sol) / len(sol), 4) if sol else ""})

        # McNemar com o limiar calibrado no externo, metade final + negativos
        txt.append("\n-- Comparação PAREADA (McNemar exato, Holm por medida), limiar calibrado no externo")
        txt.append("   b = só a 1ª acerta, c = só a 2ª acerta (os pares em que as duas acertam ou erram não informam)")
        medidas = {"fogo encontrado (final)": [i for i in fin if y[i]],
                   "sem alarme falso (final)": [i for i in fin if not y[i]],
                   "sem alarme falso (negativos difíceis)": neg,
                   "sem alarme falso (pôr do sol)": [i for i in neg if base[i]["cena"] == "por_do_sol"]}
        for med, idx in medidas.items():
            linhas = []
            for v1, v2 in combinations(versoes, 2):
                ok1 = [(prob[v1][i] >= lim[v1]) == positivo(base[i], regra) if base[i]["grupo"] == "externo" else prob[v1][i] < lim[v1] for i in idx]
                ok2 = [(prob[v2][i] >= lim[v2]) == positivo(base[i], regra) if base[i]["grupo"] == "externo" else prob[v2][i] < lim[v2] for i in idx]
                b = sum(x and not z for x, z in zip(ok1, ok2)); c = sum(z and not x for x, z in zip(ok1, ok2))
                linhas.append([v1, v2, sum(ok1), sum(ok2), b, c, mcnemar(b, c)])
            for l, pa in zip(linhas, holm([l[6] for l in linhas])):
                l.append(pa)
            txt.append(f"\n   {med} (n={len(idx)})")
            for v1, v2, a1, a2, b, c, p, pa in linhas:
                sinal = "  <- diferença" if pa < 0.05 else ""
                txt.append(f"     {v1} {a1} x {a2} {v2} | b={b} c={c} | p={p:.4f} | p Holm={pa:.4f}{sinal}")
                mc_rows.append({"regra": regra, "medida": med, "n": len(idx), "versao_1": v1, "versao_2": v2, "acertos_1": a1,
                                "acertos_2": a2, "so_1_acerta": b, "so_2_acerta": c, "p": round(p, 5), "p_holm": round(pa, 5)})

        # AUC externa (todas as 270; não depende de limiar) com bootstrap pareado estratificado
        rng = random.Random(a.semente + 1)
        posi = [i for i in ext if y[i]]; nega = [i for i in ext if not y[i]]
        A = {v: auc([prob[v][i] for i in posi], [prob[v][i] for i in nega]) for v in versoes}
        txt.append(f"\n-- AUC no externo inteiro (sem limiar; {len(posi)} positivos, {len(nega)} negativos), bootstrap pareado {a.bootstrap}x")
        txt.append("   " + " | ".join(f"{v} {A[v]:.3f}" for v in versoes))
        reams = [([rng.choice(posi) for _ in posi], [rng.choice(nega) for _ in nega]) for _ in range(a.bootstrap)]
        for v1, v2 in combinations(versoes, 2):
            d = sorted(auc([prob[v1][i] for i in p], [prob[v1][i] for i in n]) - auc([prob[v2][i] for i in p], [prob[v2][i] for i in n]) for p, n in reams)
            lo, hi = d[int(0.025 * len(d))], d[int(0.975 * len(d)) - 1]
            txt.append(f"   {v1} - {v2}: {A[v1] - A[v2]:+.3f} (IC 95% {lo:+.3f} a {hi:+.3f}){'  <- diferença' if lo > 0 or hi < 0 else ''}")
        txt.append("")

    txt += ["Leitura:",
            "  * A metade final do externo só foi usada para medir; o limiar veio da outra metade. Com ~26 fogos na metade",
            "    final, o intervalo do recall é largo (cerca de ±15 pontos): diferença pequena entre versões não é conclusiva.",
            "  * Todas as versões já foram olhadas no externo inteiro (Etapa 20) antes desta divisão; para um número final",
            "    sem nenhum viés de escolha, o ideal é um terceiro conjunto, novo, avaliado uma única vez.",
            "  * McNemar só usa as imagens em que as duas versões discordam; por isso detecta diferenças que os intervalos",
            "    separados escondem. Sem '<- diferença', não dá para dizer que uma versão é melhor que a outra naquela medida."]
    gravar(SAI / "limiares.csv", lim_rows, list(lim_rows[0]))
    gravar(SAI / "mcnemar.csv", mc_rows, list(mc_rows[0]))
    (SAI / "resumo.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    print("\n".join(txt))
    print(f"\n[OK] Relatórios em {SAI}")


if __name__ == "__main__":
    main()
