#!/usr/bin/env python3
r"""
Etapa 23 - MODELO DE BASE CONGELADO (DINOv2 ou CLIP) + REGRESSÃO LOGÍSTICA. Nenhuma imagem é alterada.

Pergunta: a confusão fogo x pôr do sol vem da REDE (EfficientNet treinada só com as nossas 971 imagens) ou da
FOTO PARADA (sem movimento, fogo e pôr do sol se parecem demais)? Um modelo de base, treinado antes com milhões
de imagens variadas, tende a codificar forma e textura além da cor. Se ele separar melhor fogo de pôr do sol com o
MESMO recall, a mudança de modelo vale a pena; se errar igual, o limite é a foto parada (e o caminho é o vídeo).

Como funciona (o modelo de base NÃO é ajustado; só a última camada é treinada):
  1) Cada imagem vira um vetor (DINOv2: CLS + média dos patches, como na Etapa 15a; CLIP: vetor da imagem).
  2) Uma regressão logística (L2, classes com o mesmo peso) aprende fogo x sem fogo SÓ com o split de treino.
     A força da regularização é escolhida pela perda na validação; o limiar, pelo maior F2 na validação
     (o mesmo critério da Etapa 12). O teste interno é usado uma vez.
  3) Só com CLIP: também o "zero-shot", sem treino nenhum: a imagem é comparada com frases fixas
     ("uma foto de fogo" x "uma foto de pôr do sol", ...). As frases estão no código e NÃO devem ser ajustadas
     olhando o externo ou os negativos difíceis (isso seria escolher o resultado). Fumaça sem chama fica do lado
     "sem fogo", pela regra do GUIA_ROTULAGEM.
  4) Mede nos mesmos conjuntos das Etapas 17, 20 e 22: teste interno, teste em tons de cinza, externo
     (outra fonte, rótulo cego) e negativos difíceis; e compara com a(s) EfficientNet de referência imagem por
     imagem (McNemar exato), por AUC fogo x pôr do sol (bootstrap pareado) e com o MESMO recall de 90% no externo.

Requisitos: os mesmos da Etapa 12/15a (torch, transformers, pillow, numpy). Não precisa de scikit-learn.
Na CPU: DINOv2-small ~5 a 10 min para ~2.000 imagens; os vetores ficam em cache em data/embeddings/.

Uso (PowerShell, na raiz do repositório, depois do 20_imagens_novas.py avaliar):
  .\.venv\Scripts\python.exe scripts\23_modelo_base.py --modelo facebook/dinov2-small
  .\.venv\Scripts\python.exe scripts\23_modelo_base.py --modelo openai/clip-vit-base-patch16
  .\.venv\Scripts\python.exe scripts\23_modelo_base.py --modelo facebook/dinov2-base --dados data\treino_ignis_v12_neg
  (opcional) --exportar-20  grava também relatorios\20_imagens_novas\predicoes_<nome>.csv, para o 21_limiar_mcnemar.py
Saídas: relatorios/23_modelo_base/<nome>/ (resumo.txt, config.json, predicoes_*.csv, comparacao.csv)
"""
import argparse, csv, hashlib, importlib.util, json, math, os, random, re, sys
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
T20 = RAIZ / "relatorios/20_imagens_novas"
SAI0 = RAIZ / "relatorios/23_modelo_base"
CACHE = RAIZ / "data/embeddings"

# Frases do zero-shot (CLIP). Fixadas antes de olhar resultado; não trocar depois de ver o externo.
FRASES_FOGO = ["a photo of fire", "a photo of flames", "a photo of a wildfire with visible flames",
               "a photo of a building on fire", "a photo of a burning car"]
FRASES_SEM = ["a photo of a sunset", "a photo of a sunrise", "a photo of city lights at night",
              "a photo of car headlights at night", "a photo of fog", "a photo of clouds in the sky",
              "a photo of autumn leaves", "a photo of a forest", "a photo of a room", "a photo of a street",
              "a photo of smoke without flames", "a photo of the sun reflecting on water"]

GRUPOS = [  # nome, filtro (linhas da Etapa 20), deve alarmar?
    ("fogo no externo", lambda r: r["grupo"] == "externo" and r["fogo"] == "sim", True),
    ("sem fogo no externo", lambda r: r["grupo"] == "externo" and r["fogo"] == "nao", False),
    ("fumaça sem chama (externo)", lambda r: r["grupo"] == "externo" and r["fogo"] == "nao" and r["fumaca"] == "sim", False),
    ("negativos difíceis", lambda r: r["grupo"] == "negativo", False),
    ("pôr ou nascer do sol", lambda r: r["grupo"] == "negativo" and r["cena"] == "por_do_sol", False),
    ("luzes à noite", lambda r: r["grupo"] == "negativo" and r["cena"] == "luzes_noite", False),
]


# ------------------------------------------------------------------ utilidades (mesmas contas das Etapas 21/22)
def ler(c):
    if not Path(c).is_file(): sys.exit(f"[PARADO] Falta {Path(c)}")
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


def f2(vp, fp, fn):
    pre = vp / (vp + fp) if vp + fp else 0.0; rec = vp / (vp + fn) if vp + fn else 0.0
    return 5 * pre * rec / (4 * pre + rec) if pre + rec else 0.0


def calibrar(ps, ys):
    """Maior F2 na validação; empate: o maior limiar (como nas Etapas 12 e 22)."""
    def m(t):
        vp = sum(p >= t and y for p, y in zip(ps, ys)); fp = sum(p >= t and not y for p, y in zip(ps, ys))
        return f2(vp, fp, sum(ys) - vp)
    melhor, lim = m(0.5), 0.5
    for t in sorted(set(round(float(p), 4) for p in ps)):
        v = m(t)
        if v > melhor + 1e-12: melhor, lim = v, t
    return lim


def mcnemar(b, c):
    n = b + c
    return 1.0 if n == 0 else min(1.0, 2 * sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


def auc(pos, neg):
    pos = np.asarray(pos, float); neg = np.asarray(neg, float)
    if not len(pos) or not len(neg): return float("nan")
    return float(((pos[:, None] > neg[None, :]).sum() + 0.5 * (pos[:, None] == neg[None, :]).sum()) / (len(pos) * len(neg)))


# ------------------------------------------------------------------ imagens da Etapa 20 (mesma ordem das predições)
def itens_etapa20():
    """Monta externo + negativos difíceis exatamente como o 20_imagens_novas.py avaliar, para casar linha a linha."""
    def mod(nome, arq):
        spec = importlib.util.spec_from_file_location(nome, RAIZ / "scripts" / arq)
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
    m20 = mod("m20", "20_imagens_novas.py"); b = mod("av14b", "14b_avaliar_negativos.py")
    E = m20.revisadas("externo"); A = m20.revisadas("ampliacao")
    if (T20 / "lista_externo2.csv").is_file():
        E2 = m20.revisadas("externo2")
        if E2: E = (E or []) + E2
    n14 = json.loads((RAIZ / "relatorios/14_negativos/origem.json").read_text(encoding="utf-8"))["caminho_local"]
    cand14 = {r["caminho_relativo"] for r in ler(RAIZ / "relatorios/14_negativos/candidatos.csv")}
    antigos = [{"raiz": n14, "rel": r["caminho_relativo"], "cena": r["cena"], "fogo": r["fogo"], "codigo": "14a"}
               for r in ler(RAIZ / "relatorios/14_negativos/revisao_negativos_preenchida.csv")
               if r.get("revisado") == "sim" and r["caminho_relativo"] in cand14]
    neg = [x for x in (A or []) + antigos if x["fogo"] == "nao" and x["cena"] in b.TIPOS]
    ext = [x for x in (E or []) if x["fogo"] in ("sim", "nao")]
    junta = lambda x: (PureWindowsPath if os.name != "nt" and re.match(r"^[A-Za-z]:[\\/]", x["raiz"]) else Path)(x["raiz"]) / Path(*x["rel"].replace("\\", "/").split("/"))
    linhas = [{"codigo": x.get("codigo", ""), "grupo": "externo" if k < len(ext) else "negativo", "fogo": x["fogo"],
               "fumaca": x.get("fumaca", ""), "cena": x.get("cena", ""), "cam": str(junta(x))} for k, x in enumerate(ext + neg)]
    return linhas


# ------------------------------------------------------------------ vetores
class Codificador:
    def __init__(self, modelo, falso=False):
        self.modelo, self.falso = modelo, falso
        if falso: return
        import torch
        self.torch = torch; self.disp = "cuda" if torch.cuda.is_available() else "cpu"
        self.clip = "clip" in modelo.lower()
        if self.clip:
            from transformers import CLIPModel, CLIPProcessor
            self.m = CLIPModel.from_pretrained(modelo).to(self.disp).eval(); self.proc = CLIPProcessor.from_pretrained(modelo)
        else:
            from transformers import AutoImageProcessor, AutoModel
            self.m = AutoModel.from_pretrained(modelo).to(self.disp).eval(); self.proc = AutoImageProcessor.from_pretrained(modelo)

    def _feat(self, o):
        return o if self.torch.is_tensor(o) else o.pooler_output

    def imagens(self, ims):
        t = self.torch
        with t.no_grad():
            x = self.proc(images=ims, return_tensors="pt").to(self.disp)
            if self.clip: return self._feat(self.m.get_image_features(**x)).float().cpu().numpy()
            h = self.m(**x).last_hidden_state
            return t.cat([h[:, 0], h[:, 1:].mean(1)], 1).float().cpu().numpy()   # CLS + média dos patches (como a 15a)

    def frases(self, txts):
        t = self.torch
        with t.no_grad():
            x = self.proc(text=txts, return_tensors="pt", padding=True).to(self.disp)
            return self._feat(self.m.get_text_features(**x)).float().cpu().numpy()


def vetores(cod, caminhos, cinza=False, rotulos=None, lote=16):
    """Vetor de cada imagem, com cache em data/embeddings/ (chave: modelo + lista de caminhos + cinza)."""
    if cod.falso:   # SÓ PARA TESTAR O SCRIPT: vetores aleatórios com um sinal fraco ligado ao rótulo
        rng = np.random.default_rng(len(caminhos) + 7 * cinza); X = rng.normal(size=(len(caminhos), 64))
        if rotulos is not None: X[:, 0] += 1.5 * np.asarray(rotulos, float) * (0.6 if cinza else 1.0)
        return X
    chave = hashlib.sha256(("\n".join([cod.modelo, str(cinza)] + list(caminhos))).encode()).hexdigest()[:16]
    CACHE.mkdir(parents=True, exist_ok=True)
    arq = CACHE / f"23_{re.sub(r'[^A-Za-z0-9._-]+', '_', cod.modelo)}_{chave}.npz"
    if arq.is_file(): return np.load(arq)["X"]
    from PIL import Image
    X = []
    for k in range(0, len(caminhos), lote):
        ims = []
        for c in caminhos[k:k + lote]:
            with Image.open(c) as im:
                im = im.convert("RGB"); ims.append(im.convert("L").convert("RGB") if cinza else im)
        X.append(cod.imagens(ims))
        print(f"  {'cinza ' if cinza else ''}vetores {min(k + lote, len(caminhos))}/{len(caminhos)}", end="\r")
    print()
    X = np.concatenate(X); np.savez_compressed(arq, X=X); return X


# ------------------------------------------------------------------ regressão logística L2 (Newton/IRLS, só numpy)
def sigm(z): return 1 / (1 + np.exp(-np.clip(z, -35, 35)))


def treinar_logistica(X, y, lam, iters=50):
    """Classes com o mesmo peso (como a perda da Etapa 12). Intercepto sem penalização."""
    n, d = X.shape; Xb = np.hstack([X, np.ones((n, 1))])
    w_cl = np.where(y == 1, n / (2 * y.sum()), n / (2 * (n - y.sum())))
    w = np.zeros(d + 1); R = lam * np.eye(d + 1); R[-1, -1] = 0
    for _ in range(iters):
        p = sigm(Xb @ w); g = Xb.T @ (w_cl * (p - y)) + R @ w
        H = (Xb * (w_cl * p * (1 - p))[:, None]).T @ Xb + R + 1e-8 * np.eye(d + 1)
        passo = np.linalg.solve(H, g); w -= passo
        if np.abs(passo).max() < 1e-7: break
    return w


def prever(w, X): return sigm(np.hstack([X, np.ones((len(X), 1))]) @ w)


def perda_log(p, y):
    p = np.clip(p, 1e-7, 1 - 1e-7); wc = np.where(y == 1, len(y) / (2 * y.sum()), len(y) / (2 * (len(y) - y.sum())))
    return float(-(wc * (y * np.log(p) + (1 - y) * np.log(1 - p))).mean())


# ------------------------------------------------------------------ principal
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modelo", default="facebook/dinov2-small",
                    help="facebook/dinov2-small | facebook/dinov2-base | openai/clip-vit-base-patch16 | ...")
    ap.add_argument("--dados", default="data/treino_ignis_v12", help="pasta com split_manifest.csv (treino/val/test)")
    ap.add_argument("--nome", help="padrão: base_<modelo>_<pasta de dados>")
    ap.add_argument("--referencias", nargs="+", default=["efficientnet_b0_v12", "efficientnet_b0_v12_neg"],
                    help="versões já avaliadas na Etapa 20 para comparar (predicoes_<versao>.csv)")
    ap.add_argument("--bootstrap", type=int, default=2000)
    ap.add_argument("--semente", type=int, default=2026)
    ap.add_argument("--exportar-20", action="store_true", help="grava também predicoes_<nome>.csv na pasta da Etapa 20")
    ap.add_argument("--teste-sem-modelo", action="store_true", help="vetores falsos; só para testar o script")
    a = ap.parse_args()

    pasta = (RAIZ / a.dados) if not Path(a.dados).is_absolute() else Path(a.dados)
    nome = a.nome or f"base_{a.modelo.split('/')[-1]}_{pasta.name}".replace("-", "_")
    sai = SAI0 / nome; sai.mkdir(parents=True, exist_ok=True)
    man = ler(pasta / "split_manifest.csv")
    por = {s: [l for l in man if l["split"] == s] for s in ("train", "val", "test")}
    if not all(por.values()): sys.exit(f"[PARADO] {pasta / 'split_manifest.csv'} precisa ter train, val e test.")
    cam = lambda l: str(pasta / l["path"])
    Y = {s: np.array([l["label"] == "Fire" for l in por[s]], float) for s in por}

    linhas20 = itens_etapa20()
    if not linhas20: sys.exit("[PARADO] Sem imagens da Etapa 20 (externo/negativos).")
    chave = lambda r: (r["codigo"], r["grupo"], r["fogo"], r["fumaca"], r["cena"])
    REF = {}
    for v in a.referencias:
        rows = ler(T20 / f"predicoes_{v}.csv")
        if [chave(r) for r in rows] != [chave(r) for r in linhas20]:
            sys.exit(f"[PARADO] predicoes_{v}.csv não tem as mesmas imagens, na mesma ordem, que a lista atual da Etapa 20. "
                     "Rode de novo o 20_imagens_novas.py avaliar com as referências.")
        REF[v] = rows
    if not a.teste_sem_modelo:
        faltam = [c for c in [cam(l) for s in por for l in por[s]] + [r["cam"] for r in linhas20] if not Path(c).is_file()]
        if faltam: sys.exit(f"[PARADO] {len(faltam)} imagens não encontradas, por exemplo {faltam[0]}")

    print(f"Modelo de base: {a.modelo} | dados: {pasta} | {sum(map(len, por.values()))} imagens + {len(linhas20)} da Etapa 20")
    cod = Codificador(a.modelo, a.teste_sem_modelo)
    y20 = np.array([r["fogo"] == "sim" for r in linhas20], float)
    V = {s: vetores(cod, [cam(l) for l in por[s]], rotulos=Y[s]) for s in por}
    V["cinza"] = vetores(cod, [cam(l) for l in por["test"]], cinza=True, rotulos=Y["test"])
    V["e20"] = vetores(cod, [r["cam"] for r in linhas20], rotulos=y20)

    # padronização com média/desvio do TREINO apenas
    mu = V["train"].mean(0); sd = V["train"].std(0) + 1e-6
    Z = {k: (x - mu) / sd for k, x in V.items()}

    # força da regularização pela perda na validação
    grade = [0.1, 1, 10, 100, 1000, 10000]
    perdas = {}
    for lam in grade:
        w = treinar_logistica(Z["train"], Y["train"], lam); perdas[lam] = perda_log(prever(w, Z["val"]), Y["val"])
    lam = min(grade, key=lambda l: (perdas[l], -l))   # empate: a mais regularizada
    w = treinar_logistica(Z["train"], Y["train"], lam)
    P = {k: prever(w, Z[k]) for k in ("train", "val", "test", "cinza", "e20")}
    lim = calibrar(P["val"].tolist(), Y["val"].astype(bool).tolist())

    modelos = {nome: {"val": P["val"], "test": P["test"], "cinza": P["cinza"], "e20": P["e20"], "lim": lim}}

    # zero-shot (só CLIP)
    if a.teste_sem_modelo or "clip" in a.modelo.lower():
        if a.teste_sem_modelo:
            T = np.random.default_rng(1).normal(size=(len(FRASES_FOGO) + len(FRASES_SEM), V["train"].shape[1]))
        else:
            T = cod.frases(FRASES_FOGO + FRASES_SEM)
        Tn = T / np.linalg.norm(T, axis=1, keepdims=True)
        def zs(X):
            Xn = X / np.linalg.norm(X, axis=1, keepdims=True); s = 100 * Xn @ Tn.T
            s = np.exp(s - s.max(1, keepdims=True)); s /= s.sum(1, keepdims=True)
            return s[:, :len(FRASES_FOGO)].sum(1)
        Pz = {k: zs(V[k]) for k in ("val", "test", "cinza", "e20")}
        modelos[nome + "_zeroshot"] = dict(Pz, lim=calibrar(Pz["val"].tolist(), Y["val"].astype(bool).tolist()))

    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    txt = [f"Etapa 23 (modelo de base congelado) | {agora}",
           f"modelo: {a.modelo} | dados: {a.dados} (treino {len(por['train'])}, validação {len(por['val'])}, teste {len(por['test'])})",
           f"regressão logística L2: lambda escolhido na validação = {lam} (perdas: " + ", ".join(f"{l}: {perdas[l]:.3f}" for l in grade) + ")",
           f"Etapa 20: externo {sum(r['grupo'] == 'externo' for r in linhas20)} | negativos difíceis {sum(r['grupo'] == 'negativo' for r in linhas20)}",
           "regra: só chama visível é fogo (fumaça sem chama = sem fogo)"
           + (" | DADOS FALSOS (--teste-sem-modelo): números sem significado" if a.teste_sem_modelo else ""), ""]

    # ---- teste interno e cinza
    txt += ["=" * 100, "1) TESTE INTERNO (usado uma vez) e o mesmo teste em TONS DE CINZA, limiar da validação", "=" * 100]
    resumo = []
    for m, d in modelos.items():
        yt = Y["test"].astype(bool); al = d["test"] >= d["lim"]; alc = d["cinza"] >= d["lim"]
        vp = int((al & yt).sum()); fp = int((al & ~yt).sum()); fn = int((~al & yt).sum()); vn = int((~al & ~yt).sum())
        txt += [f"{m} (limiar {d['lim']:.3f})",
                f"  recall de fogo {taxa(vp, vp + fn)} | especificidade {taxa(vn, vn + fp)} | F2 {pct(f2(vp, fp, fn))} | AUC {auc(d['test'][yt], d['test'][~yt]):.3f}",
                f"  recall de fogo em tons de cinza {taxa(int((alc & yt).sum()), int(yt.sum()))}"]
        resumo.append({"versao": m, "limiar": round(d["lim"], 4), "teste_recall": round(vp / (vp + fn), 4),
                       "teste_especificidade": round(vn / (vn + fp), 4), "teste_f2": round(f2(vp, fp, fn), 4),
                       "recall_cinza": round(float((alc & yt).sum() / yt.sum()), 4)})
    txt.append("  (EfficientNet, Etapa 17: recall em cinza 25% a 64% com o aumento padrão; 88% a 96% com o aumento de cor)")

    # ---- externo e negativos
    def probs_ref(v): return np.array([float(r["prob_fogo"]) for r in REF[v]]), np.array([r["alarme"] == "1" for r in REF[v]])
    todos = {m: (d["e20"], d["e20"] >= d["lim"]) for m, d in modelos.items()}
    todos |= {v: probs_ref(v) for v in REF}
    idx = {g: [i for i, r in enumerate(linhas20) if f(r)] for g, f, _ in GRUPOS}
    txt += ["", "=" * 100, "2) EXTERNO E NEGATIVOS DIFÍCEIS, cada modelo com o seu limiar da validação", "=" * 100]
    for m, (p, al) in todos.items():
        txt.append(f"{m}{' (referência)' if m in REF else ''}")
        for g, _, pos in GRUPOS:
            k = int(al[idx[g]].sum()); txt.append(f"  {g:28s} {'recall (alarmou)' if pos else 'alarme falso':16s} {taxa(k, len(idx[g]))}")
    txt += ["", "-- Sem limiar e com o MESMO recall de 90% no externo (limiar escolhido no próprio externo; só para comparar)"]
    pos_i, neg_i, sol_i = idx["fogo no externo"], idx["sem fogo no externo"], idx["pôr ou nascer do sol"]
    for m, (p, _) in todos.items():
        t90 = sorted(p[pos_i])[int(math.floor(0.10 * len(pos_i)))] if pos_i else float("nan")
        s90 = int((p[sol_i] >= t90).sum()); n90 = int((p[neg_i] >= t90).sum())
        lin = {"versao": m, "auc_externo": round(auc(p[pos_i], p[neg_i]), 4), "auc_fogo_por_do_sol": round(auc(p[pos_i], p[sol_i]), 4),
               "por_do_sol_recall90": round(s90 / len(sol_i), 4) if sol_i else "", "externo_fa_recall90": round(n90 / len(neg_i), 4) if neg_i else ""}
        txt.append(f"  {m:40s} AUC externo {lin['auc_externo']:.3f} | AUC fogo x pôr do sol {lin['auc_fogo_por_do_sol']:.3f} | "
                   f"recall 90%: pôr do sol {taxa(s90, len(sol_i))}, sem fogo no externo {taxa(n90, len(neg_i))}")
        for r in resumo:
            if r["versao"] == m: r |= lin; break
        else: resumo.append(lin)

    # ---- comparação pareada com as referências
    txt += ["", "=" * 100, "3) COMPARAÇÃO PAREADA com as referências", "=" * 100]
    comp = []; rng = random.Random(a.semente)
    reams = [([rng.choice(pos_i) for _ in pos_i], [rng.choice(sol_i) for _ in sol_i]) for _ in range(a.bootstrap)] if pos_i and sol_i else []
    for m in modelos:
        pm, am = todos[m]
        for v in REF:
            pv, av = todos[v]
            txt.append(f"\n{m}  x  {v} (cada um com o seu limiar da validação; McNemar exato)")
            for g, _, pos in GRUPOS:
                ii = idx[g]; ok1 = am[ii] == pos; ok2 = av[ii] == pos
                b = int((ok1 & ~ok2).sum()); c = int((ok2 & ~ok1).sum()); pval = mcnemar(b, c)
                lado = "" if pval >= 0.05 else (f"  <- {m} melhor" if b > c else f"  <- {v} melhor")
                txt.append(f"  {g:28s} acertos {int(ok1.sum()):3d} x {int(ok2.sum()):3d} | só o 1º acerta {b:2d}, só o 2º {c:2d} | p={pval:.4f}{lado}")
                comp.append({"modelo": m, "referencia": v, "grupo": g, "n": len(ii), "acertos_modelo": int(ok1.sum()),
                             "acertos_ref": int(ok2.sum()), "so_modelo": b, "so_ref": c, "p": round(pval, 5)})
            if reams:
                d = sorted(auc(pm[pp], pm[ss]) - auc(pv[pp], pv[ss]) for pp, ss in reams)
                lo, hi = d[int(0.025 * len(d))], d[int(0.975 * len(d)) - 1]
                dif = auc(pm[pos_i], pm[sol_i]) - auc(pv[pos_i], pv[sol_i])
                txt.append(f"  AUC fogo x pôr do sol: diferença {dif:+.3f} (IC 95% bootstrap pareado {lo:+.3f} a {hi:+.3f})"
                           + ("  <- diferença" if lo > 0 or hi < 0 else "  (sem diferença clara)"))
                comp.append({"modelo": m, "referencia": v, "grupo": "AUC fogo x pôr do sol (diferença)", "n": len(pos_i) + len(sol_i),
                             "dif_auc": round(dif, 4), "ic_lo": round(lo, 4), "ic_hi": round(hi, 4)})

    txt += ["", "Leitura:",
            "  * O modelo de base não foi ajustado; só a última camada (regressão logística) aprendeu com o nosso treino.",
            "    Nenhuma imagem do externo nem dos negativos difíceis entrou no treino, na escolha do lambda ou do limiar.",
            "  * A comparação que responde à pergunta é a de MESMO recall (pôr do sol com recall de 90%) e a AUC fogo x pôr do sol:",
            "    elas não dependem do limiar. Se o modelo de base ficar claramente acima da EfficientNet (IC da diferença acima de 0),",
            "    a troca de modelo ajuda. Se ficar igual, a foto parada é o limite e o próximo passo é usar movimento (vídeo).",
            "  * Uma rodada só (sem sementes): a regressão logística é determinística, mas o resultado depende do modelo de base",
            "    escolhido. Rode pelo menos DINOv2 e CLIP antes de concluir; não escolha o modelo olhando o externo e depois",
            "    relate esse mesmo externo como resultado final sem dizer isso.",
            "  * Zero-shot: as frases são fixas no código; trocá-las depois de ver o externo invalida a comparação."]

    # ---- saídas
    for m, d in modelos.items():
        rows = [dict({k: r[k] for k in ("codigo", "grupo", "fogo", "fumaca", "cena")}, prob_fogo=round(float(d["e20"][i]), 4),
                     alarme=int(d["e20"][i] >= d["lim"])) for i, r in enumerate(linhas20)]
        cols = ["codigo", "grupo", "fogo", "fumaca", "cena", "prob_fogo", "alarme"]
        gravar(sai / f"predicoes_etapa20_{m}.csv", rows, cols)
        if a.exportar_20 and not a.teste_sem_modelo: gravar(T20 / f"predicoes_{m}.csv", rows, cols)
        for s, chave_p in (("validacao", "val"), ("teste", "test")):
            ls = por["val" if s == "validacao" else "test"]
            gravar(sai / f"predicoes_{s}_{m}.csv", [{"path": l["path"], "classe_real": l["label"], "prob_fogo": round(float(d[chave_p][i]), 4),
                                                     "previsto": "Fire" if d[chave_p][i] >= d["lim"] else "NoFire"} for i, l in enumerate(ls)],
                   ["path", "classe_real", "prob_fogo", "previsto"])
    gravar(sai / "comparacao.csv", comp, ["modelo", "referencia", "grupo", "n", "acertos_modelo", "acertos_ref", "so_modelo", "so_ref", "p", "dif_auc", "ic_lo", "ic_hi"])
    gravar(sai / "metricas.csv", resumo, sorted({k for r in resumo for k in r}, key=lambda k: (k != "versao", k)))
    (sai / "config.json").write_text(json.dumps({
        "etapa": 23, "quando": agora, "modelo_base": a.modelo, "dados": a.dados, "lambda": lam, "perdas_validacao": {str(k): v for k, v in perdas.items()},
        "limiar_calibrado_na_validacao": lim, "limiares": {m: d["lim"] for m, d in modelos.items()}, "referencias": a.referencias,
        "frases_fogo": FRASES_FOGO, "frases_sem_fogo": FRASES_SEM, "dados_falsos": a.teste_sem_modelo}, ensure_ascii=False, indent=2), encoding="utf-8")
    np.savez_compressed(sai / "pesos_logistica.npz", w=w, media=mu, desvio=sd)
    (sai / "resumo.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    print("\n".join(txt))
    print(f"\n[OK] Relatórios em {sai}")


if __name__ == "__main__":
    main()
