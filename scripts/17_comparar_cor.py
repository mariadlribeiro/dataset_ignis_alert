#!/usr/bin/env python3
r"""
Etapa 17 - DEPENDÊNCIA DE COR: compara o treino atual com o treino com aumento de cor (nada é treinado aqui).

Pergunta (feedback do professor, 30/11/2026): com aumento de dados em cinza e variação forte de matiz/saturação
no treino, quanto cai o alarme falso no pôr do sol, e quanto muda o recall de fogo no teste principal?

Lê, para cada versão (sufixo) da mesma rede, os resultados que JÁ foram gerados pelos scripts:
  * relatorios/12_treino/<rede>_<sufixo>/metricas_teste.json      (teste principal, 207 imagens, usado uma vez)
  * relatorios/14_negativos/resultado[_<sufixo>]/metricas.csv     (negativos difíceis, revisão cega)
  * relatorios/15_robustez/cinza[_<sufixo>]/metricas.csv          (mesmo teste em tons de cinza)
e monta uma tabela lado a lado, com intervalo de 95% (Wilson) nas taxas de cenas difíceis.

O número principal é o ALARME FALSO NO PÔR DO SOL, sem perder recall de fogo no teste principal.
Com 27 fotos de pôr do sol, só diferenças grandes são confiáveis: o script diz quando os intervalos se sobrepõem.

Ordem para rodar (PowerShell, na raiz do repositório):
  .\.venv\Scripts\python.exe scripts\12_treinar.py --rede efficientnet_b0 --aumento cor
  .\.venv\Scripts\python.exe scripts\14b_avaliar_negativos.py --revisao relatorios\14_negativos\revisao_negativos_preenchida.csv --redes efficientnet_b0 --sufixo cor
  .\.venv\Scripts\python.exe scripts\15c_teste_cinza.py --redes efficientnet_b0 --sufixo cor
  .\.venv\Scripts\python.exe scripts\17_comparar_cor.py
Várias sementes (treinos com --semente N --nome efficientnet_b0_cor_sN; avaliar cada um com --sufixo cor_sN):
  .\.venv\Scripts\python.exe scripts\17_comparar_cor.py --versoes torchvision torchvision_s7 torchvision_s2026 cor cor_s7 cor_s2026

Saídas: relatorios/17_cor/<rede>/ (comparacao.csv, mesmo_limiar.csv, resumo.txt)
"""
import argparse, csv, json, math, sys
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CENAS = {"por_do_sol": "Pôr ou nascer do sol", "luzes_noite": "Luzes à noite", "neblina": "Neblina ou névoa",
         "nuvens": "Nuvens", "outono": "Folhagem de outono", "reflexo_brilho": "Reflexo ou brilho de sol"}


def wilson(k, n, z=1.96):
    if not n: return float("nan"), float("nan")
    p = k / n; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d; m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - m), min(1.0, c + m)


def pct(v):
    return "—" if v is None or v == "" else f"{100 * float(v):.1f}%".replace(".", ",")


def ler_csv(c, rede, **filtro):
    if not c.is_file(): return None
    with c.open(newline="", encoding="utf-8-sig") as f:
        for l in csv.DictReader(f):
            if l.get("rede") == rede and all(l.get(k) == v for k, v in filtro.items()): return l
    return None


def coletar(rede, suf):
    pasta = lambda base: base if suf == "torchvision" else f"{base}_{suf}"
    nome = f"{rede}_{suf}"
    mt = RAIZ / "relatorios/12_treino" / nome / "metricas_teste.json"
    d = {"versao": suf, "existe": mt.is_file()}
    if not mt.is_file(): return d
    t = json.loads(mt.read_text(encoding="utf-8"))
    d |= {"recall_fogo": t["recall_fogo"], "f2_fogo": t["f2_fogo"], "especificidade": t["especificidade"],
          "fogo_perdido": t["fn"], "alarme_falso": t["fp"]}
    neg = ler_csv(RAIZ / "relatorios/14_negativos" / pasta("resultado") / "metricas.csv", rede)
    if neg:
        d["fa_dificeis"] = float(neg["fa_dificeis"]); d["n_dificeis"] = int(neg["imagens_dificeis"])
        for c in CENAS:
            if neg.get(f"n_{c}"):
                n = int(neg[f"n_{c}"]); fa = float(neg[f"fa_{c}"]) if neg[f"fa_{c}"] else 0.0
                d[f"fa_{c}"] = fa; d[f"n_{c}"] = n; d[f"k_{c}"] = round(fa * n)
    cz = ler_csv(RAIZ / "relatorios/15_robustez" / pasta("cinza") / "metricas.csv", rede, versao="cinza")
    if cz: d["recall_cinza"] = float(cz["recall_fogo"])
    return d


def mesmo_limiar(rede, versoes, limiares):
    """Separa o efeito do treino do efeito do limiar: aplica o limiar de cada versão às probabilidades de todas.
    Usa as predições salvas pelas Etapas 14b (negativos) e 15c (teste colorido e em cinza)."""
    pasta = lambda base, s: base if s == "torchvision" else f"{base}_{s}"
    out = []
    for s in versoes:
        pn = RAIZ / "relatorios/14_negativos" / pasta("resultado", s) / f"predicoes_{rede}.csv"
        pt = RAIZ / "relatorios/15_robustez" / pasta("cinza", s) / f"predicoes_{rede}.csv"
        if not pn.is_file() or not pt.is_file(): return None
        neg = list(csv.DictReader(pn.open(encoding="utf-8"))); tst = list(csv.DictReader(pt.open(encoding="utf-8")))
        for s_lim, lim in limiares:
            sol = [l for l in neg if l["cena"] == "por_do_sol"]; dif = [l for l in neg if l["grupo"] == "dificil"]
            fogo = [l for l in tst if l["classe_real"] == "Fire"]; sem = [l for l in tst if l["classe_real"] != "Fire"]
            a = lambda X, col="prob_fogo": sum(float(l[col]) >= lim for l in X)
            out.append({"treino": s, "limiar_de": s_lim, "limiar": round(lim, 4),
                        "fogo_perdido_teste": len(fogo) - a(fogo, "prob_colorida"), "alarme_falso_teste": a(sem, "prob_colorida"),
                        "alarme_por_do_sol": a(sol), "n_por_do_sol": len(sol), "alarme_dificeis": a(dif), "n_dificeis": len(dif),
                        "fogo_perdido_cinza": len(fogo) - a(fogo, "prob_cinza"), "n_fogo": len(fogo)})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rede", default="efficientnet_b0")
    ap.add_argument("--versoes", nargs="+", default=["torchvision", "cor"],
                    help="sufixos a comparar; o primeiro é a referência (padrão: torchvision cor)")
    a = ap.parse_args()
    dados = [coletar(a.rede, s) for s in a.versoes]
    faltam = [d["versao"] for d in dados if not d["existe"]]
    if faltam:
        sys.exit(f"[PARADO] Falta o treino {', '.join(f'{a.rede}_{s}' for s in faltam)}. "
                 f"Rode antes: scripts\\12_treinar.py --rede {a.rede} --aumento {faltam[0]}")
    sai = RAIZ / "relatorios/17_cor" / a.rede; sai.mkdir(parents=True, exist_ok=True)

    linhas = [("Recall de fogo, teste principal", "recall_fogo"), ("F2, teste principal", "f2_fogo"),
              ("Especificidade, teste principal", "especificidade"), ("Fogo perdido (de 112)", "fogo_perdido"),
              ("Alarme falso (de 95)", "alarme_falso"), ("Recall de fogo em tons de cinza", "recall_cinza"),
              ("Alarme falso, todos os negativos difíceis", "fa_dificeis")] + \
             [(f"Alarme falso: {n.lower()}", f"fa_{c}") for c, n in CENAS.items()]
    w0 = 44
    wc = max(16, max(len(d["versao"]) for d in dados) + 2)
    res = [f"Etapa 17 | {datetime.now(timezone.utc).isoformat(timespec='seconds')} | dependência de cor | rede {a.rede}", "",
           f"  {'medida':<{w0}}" + "".join(f"{d['versao']:>{wc}}" for d in dados)]
    tab = []
    for rot, k in linhas:
        vals = [d.get(k) for d in dados]
        inteiro = k in ("fogo_perdido", "alarme_falso")
        txt = [("—" if v is None else str(v)) if inteiro else pct(v) for v in vals]
        res.append(f"  {rot:<{w0}}" + "".join(f"{x:>{wc}}" for x in txt))
        tab.append({"medida": rot} | {d["versao"]: ("" if v is None else v) for d, v in zip(dados, vals)})

    res += ["", "Pôr do sol com intervalo de 95% (Wilson):"]
    ics = []
    for d in dados:
        if "n_por_do_sol" in d:
            k, n = d["k_por_do_sol"], d["n_por_do_sol"]; lo, hi = wilson(k, n); ics.append((lo, hi))
            res.append(f"  {d['versao']:<{wc}} {k}/{n} = {pct(k / n)} (de {pct(lo)} a {pct(hi)})")
        else:
            res.append(f"  {d['versao']:<14} falta rodar a Etapa 14b com --sufixo {d['versao']}")
    if len(ics) == 2:
        sobrepoe = ics[0][0] <= ics[1][1] and ics[1][0] <= ics[0][1]
        res.append("  Os intervalos se sobrepõem: com 27 fotos, a diferença ainda pode ser acaso." if sobrepoe else
                   "  Os intervalos NÃO se sobrepõem: a diferença no pôr do sol é maior que o acaso.")

    ref, novo = dados[0], dados[-1]
    if "recall_fogo" in ref and "recall_fogo" in novo:
        dr = 100 * (novo["recall_fogo"] - ref["recall_fogo"])
        res += ["", f"Recall de fogo no teste principal: {dr:+.1f} pontos ({novo['fogo_perdido'] - ref['fogo_perdido']:+d} fogo(s) perdido(s))."
                .replace(".", ",", 1)]
    lims = []
    for d in dados:
        cfg = RAIZ / "relatorios/12_treino" / f"{a.rede}_{d['versao']}" / "config.json"
        if cfg.is_file(): lims.append((d["versao"], json.loads(cfg.read_text(encoding="utf-8"))["limiar_calibrado_na_validacao"]))
    ml = mesmo_limiar(a.rede, [d["versao"] for d in dados], lims) if len(lims) == len(dados) == 2 else None

    # várias sementes: média e faixa por grupo (o grupo é o sufixo sem "_s<semente>")
    grupos = {}
    for d in dados:
        g = d["versao"].split("_s")[0] if "_s" in d["versao"] and d["versao"].rsplit("_s", 1)[1].isdigit() else d["versao"]
        grupos.setdefault(g, []).append(d)
    if any(len(v) > 1 for v in grupos.values()):
        res += ["", "Por grupo, juntando as sementes (média, e entre parênteses o menor e o maior valor):",
                f"  {'medida':<{w0}}" + "".join(f"{g + ' (' + str(len(v)) + ')':>22}" for g, v in grupos.items())]
        for rot, k in linhas[:7] + [("Alarme falso: pôr ou nascer do sol", "fa_por_do_sol")]:
            cel = []
            for v in grupos.values():
                xs = [d[k] for d in v if d.get(k) is not None]
                if not xs: cel.append("—"); continue
                if k in ("fogo_perdido", "alarme_falso"):
                    cel.append(f"{sum(xs) / len(xs):.1f} ({min(xs)}–{max(xs)})".replace(".", ","))
                else:
                    cel.append(f"{pct(sum(xs) / len(xs))} ({pct(min(xs))}–{pct(max(xs))})")
            res.append(f"  {rot:<{w0}}" + "".join(f"{c:>22}" for c in cel))
        res += ["  Se as faixas dos grupos se sobrepõem, a diferença entre eles é menor que a variação por semente."]
    if ml:
        res += ["", "Efeito do LIMIAR x efeito do TREINO (o limiar de cada versão aplicado às probabilidades de todas):",
                f"  {'treino':<13} {'limiar':<20} {'fogo perdido':>13} {'alarme falso':>13} {'pôr do sol':>11} {'difíceis':>9} {'fogo perdido':>13}",
                f"  {'':<13} {'':<20} {'(teste)':>13} {'(teste)':>13} {'':>11} {'':>9} {'(cinza)':>13}"]
        for r in ml:
            res.append(f"  {r['treino']:<13} {r['limiar_de'] + ' (' + format(r['limiar'], '.3f') + ')':<20} {r['fogo_perdido_teste']:>13} "
                       f"{r['alarme_falso_teste']:>13} {str(r['alarme_por_do_sol']) + '/' + str(r['n_por_do_sol']):>11} "
                       f"{str(r['alarme_dificeis']) + '/' + str(r['n_dificeis']):>9} {str(r['fogo_perdido_cinza']) + '/' + str(r['n_fogo']):>13}")
        res += ["  Se, com o MESMO limiar, os dois treinos dão alarmes parecidos no pôr do sol, a queda vem do limiar",
                "  (calibrado na validação), não de a rede ter aprendido a separar o céu laranja da chama."]
        with (sai / "mesmo_limiar.csv").open("w", newline="", encoding="utf-8") as f:
            wr = csv.DictWriter(f, fieldnames=list(ml[0]), lineterminator="\n"); wr.writeheader(); wr.writerows(ml)
    res += ["", "Leitura: o aumento de cor só ajuda se o alarme falso no pôr do sol cair SEM o recall de fogo cair no teste",
            "principal. Subir o recall em cinza é esperado (a rede passa a ver cinza no treino) e mostra que ela usa também",
            "forma e textura. Nenhuma configuração foi escolhida olhando estes números do teste: a escolha da época e do",
            "limiar continua na validação (Etapa 12)."]
    with (sai / "comparacao.csv").open("w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=["medida"] + [d["versao"] for d in dados], lineterminator="\n")
        wr.writeheader(); wr.writerows(tab)
    (sai / "resumo.txt").write_text("\n".join(res) + "\n", encoding="utf-8")
    print("\n".join(res)); print(f"\n[OK] {sai}")


if __name__ == "__main__":
    main()
