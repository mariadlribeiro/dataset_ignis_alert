#!/usr/bin/env python3
r"""
Etapa 20 - IMAGENS NOVAS pedidas pelo professor em 30/11/2026 (itens 2b, 3 e 4). Nada dos originais é alterado.

Três listas, todas revisadas por uma pessoa ÀS CEGAS antes de entrar em qualquer conta:
  E  EXTERNO (item 3): ~150 imagens de OUTRA fonte (por padrão The Wildfire Dataset, El-Madafri et al., 2023,
     imagens de domínio público), com e sem fogo. Só para AVALIAÇÃO: mede generalização com rótulo humano.
  A  AMPLIAÇÃO (item 4): mais pôr do sol e luzes/faróis à noite, para chegar perto de 100 de cada nos negativos
     difíceis. Só para AVALIAÇÃO (somam-se às imagens já revisadas da Etapa 14a).
  T  TREINO (item 2b): cenas laranja SEM fogo (pôr do sol, luzes à noite, outono) da 2ª fonte, para ENTRAR NO TREINO
     como "sem fogo". Ficam separadas das listas de avaliação: nenhuma é quase igual (dHash <= --dist-min) a uma
     imagem de E, de A, dos negativos da 14a ou do dataset.
O CLIP só escolhe candidatas (o mesmo da 14a). A pasta de origem NUNCA vira rótulo: The Wildfire Dataset separa
"fire/Smoke_from_fires" (fumaça sem chama), que pela regra do projeto é fogo = não. Quem decide é a revisão.
As páginas mostram só um código (X001, A001, T001), sem nome de arquivo nem pasta.

Passos (PowerShell, na raiz do repositório):
  1) baixar a fonte externa (uma vez):
       .\.venv\Scripts\python.exe -c "import kagglehub; print(kagglehub.dataset_download('elmadafri/the-wildfire-dataset'))"
  2) selecionar (CLIP na CPU: ~15 a 30 min):
       .\.venv\Scripts\python.exe scripts\20_imagens_novas.py selecionar --externa "<pasta que o passo 1 imprimiu>" --nova "C:\Users\maria\.cache\kagglehub\datasets\cristiancristancho\forest-fire-image-dataset\versions\2"
     Revisar as três páginas em relatorios\20_imagens_novas\ e exportar os CSVs para a mesma pasta.
  3) treino com os negativos laranja (sobre a divisão v1.2 da Etapa 19a):
       .\.venv\Scripts\python.exe scripts\20_imagens_novas.py exportar-treino
       .\.venv\Scripts\python.exe scripts\12_treinar.py --rede efficientnet_b0 --dados data\treino_ignis_v12_neg --nome efficientnet_b0_v12_neg
  3b) se o externo tiver poucas imagens com chama (a revisão decide), completar com mais candidatas da pasta "fire":
       .\.venv\Scripts\python.exe scripts\20_imagens_novas.py completar-externo --externa "<pasta da fonte externa>"
  4) avaliar (externo e negativos ampliados) as versões que quiser comparar:
       .\.venv\Scripts\python.exe scripts\20_imagens_novas.py avaliar --versoes efficientnet_b0_torchvision efficientnet_b0_cor efficientnet_b0_v12 efficientnet_b0_v12_neg
Saídas: relatorios/20_imagens_novas/ (listas, páginas, resumos); data/treino_ignis_v12_neg/ (fora do git)
"""
import argparse, csv, hashlib, importlib.util, json, math, os, random, re, shutil, sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

import numpy as np
from PIL import Image

RAIZ = Path(__file__).resolve().parent.parent
SAI = RAIZ / "relatorios/20_imagens_novas"
EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
NOME2 = "cristiancristancho_forest-fire-image-dataset"
LARANJA = ("por_do_sol", "luzes_noite", "outono")
LISTAS = {"E": ("externo", "X"), "A": ("ampliacao", "A"), "T": ("treino", "T")}


def m14a():
    spec = importlib.util.spec_from_file_location("sel14a", RAIZ / "scripts" / "14a_selecao_negativos.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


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


def arquivos(raiz):
    return sorted(str(p.relative_to(raiz)) for p in raiz.rglob("*") if p.suffix.lower() in EXTS and p.is_file())


def hamming_min(h, arr):
    if len(arr) == 0: return 64
    return int(min(bin(int(x)).count("1") for x in (arr ^ np.uint64(h))))


def medir(m, raiz, rels, ref, dist_min):
    """dHash e descritor; tira as quase iguais a ref (np.uint64)."""
    ok, desc, dh, fora = [], [], [], 0
    for k, rel in enumerate(rels):
        try:
            with m.abrir(raiz, rel) as im: rgb = im.convert("RGB")
        except Exception:
            fora += 1; continue
        h = m.dhash(rgb)
        if hamming_min(h, ref) <= dist_min: fora += 1; continue
        ok.append(rel); desc.append(m.descritor(rgb)); dh.append(h)
        if k % 200 == 0: print(f"  dHash {k}/{len(rels)}", end="\r")
    print()
    return ok, (np.stack(desc) if desc else np.zeros((0, 1))), dh, fora


def pagina(m, itens, nome, chave):
    """Reaproveita a página cega da 14a (cena, fogo, fumaça); troca só o nome do CSV exportado."""
    dados = [{"n": i["codigo"], "caminho": i["codigo"], "url": i["url"]} for i in itens]
    html = (m.PAGINA.replace("__DATA__", json.dumps(dados, ensure_ascii=False).replace("</", "<\\/"))
            .replace("__CHAVE__", json.dumps(chave)).replace("revisao_negativos_preenchida.csv", f"revisao_{nome}_preenchida.csv"))
    (SAI / f"revisao_{nome}.html").write_text(html, encoding="utf-8")


def url_de(raiz_txt, rel):
    raiz = (PureWindowsPath if os.name != "nt" and re.match(r"^[A-Za-z]:[\\/]", raiz_txt) else Path)(raiz_txt)
    return (raiz / rel).as_uri()


def selecionar(a):
    m = m14a(); SAI.mkdir(parents=True, exist_ok=True); rng = random.Random(a.semente)
    ext, nova = Path(a.externa), Path(a.nova)
    for p in (ext, nova):
        if not p.is_dir(): sys.exit(f"[PARADO] Pasta não existe: {p}")
    man = ler(RAIZ / a.manifesto)
    ref = np.array([int(r["dhash"], 16) for r in man], dtype=np.uint64)

    # --- E e parte de A: fonte externa
    rel_e = arquivos(ext)
    print(f"Fonte externa: {len(rel_e)} imagens. Conferindo quase iguais ao dataset...")
    ok_e, X_e, dh_e, fora_e = medir(m, ext, rel_e, ref, a.dist_min)
    notas_e = m.notas_falsas(ok_e, a.semente) if a.teste_sem_modelo else m.notas_clip(ext, ok_e, a.modelo)
    fogo_e = np.array([s["fogo"] + s["fumaca"] for s in notas_e])
    ordem = np.argsort(-fogo_e); meio = len(ordem) // 2
    esc_e = []
    for parte in (ordem[:meio], ordem[meio:]):          # metade "parece fogo", metade "não parece" (pelo CLIP)
        parte = list(parte)
        esc_e += [parte[i] for i in m.k_centros(X_e[parte], a.n_externo // 2)] if parte else []
    E = [{"fonte": "externa", "raiz": str(ext.resolve()), "rel": ok_e[i], "dhash": dh_e[i],
          "tipo_sugerido": max(m.TIPOS, key=lambda t: notas_e[i][t]), "nota_fogo": round(float(fogo_e[i]), 4)} for i in esc_e]
    usados_e = {e["rel"] for e in E}
    ref_E = np.array([e["dhash"] for e in E], dtype=np.uint64)

    # --- 2ª fonte: o que não entrou no dataset, na opção A, no teste de atalho nem nos negativos da 14a
    p10 = RAIZ / "relatorios/10_nova_fonte" / NOME2
    usadas = {r["caminho_relativo"] for r in ler(p10 / "selecao_A/revisao.csv")}
    usadas |= {r["caminho_relativo"] for r in ler(RAIZ / "relatorios/13_atalho/revisao.csv")}
    neg14 = ler(RAIZ / "relatorios/14_negativos/candidatos.csv")
    usadas |= {r["caminho_relativo"] for r in neg14}
    pool2 = sorted(r["caminho_relativo"] for r in ler(p10 / "sugestoes.csv") if r["situacao"] == "candidata" and r["caminho_relativo"] not in usadas)
    print(f"2ª fonte: {len(pool2)} candidatas fora do que já foi usado. Conferindo quase iguais ao dataset e ao externo...")
    ok_2, X_2, dh_2, fora_2 = medir(m, nova, pool2, np.concatenate([ref, ref_E]), a.dist_min)
    notas_2 = m.notas_falsas(ok_2, a.semente + 1) if a.teste_sem_modelo else m.notas_clip(nova, ok_2, a.modelo)

    # --- A: pôr do sol e luzes à noite, da fonte externa (fora de E) e da 2ª fonte
    cand = []
    for i, rel in enumerate(ok_e):
        if rel in usados_e: continue
        cand.append(("externa", str(ext.resolve()), rel, dh_e[i], X_e[i], notas_e[i]))
    for i, rel in enumerate(ok_2):
        cand.append(("segunda", str(nova.resolve()), rel, dh_2[i], X_2[i], notas_2[i]))
    A = []
    for t in ("por_do_sol", "luzes_noite"):
        grupo = sorted((c for c in cand if max(m.TIPOS, key=lambda x: c[5][x]) == t), key=lambda c: -c[5][t])[:a.pool]
        if grupo:
            idx = m.k_centros(np.stack([c[4] for c in grupo]), a.n_ampliacao)
            A += [{"fonte": grupo[i][0], "raiz": grupo[i][1], "rel": grupo[i][2], "dhash": grupo[i][3], "tipo_sugerido": t,
                   "nota_fogo": round(grupo[i][5]["fogo"] + grupo[i][5]["fumaca"], 4)} for i in idx]
    chaves_A = {(x["raiz"], x["rel"]) for x in A}

    # --- T: cenas laranja da 2ª fonte, longe (dHash) de tudo que é avaliação: E, A e negativos da 14a
    ref_aval = [e["dhash"] for e in E] + [x["dhash"] for x in A]
    for r in neg14:
        with m.abrir(nova, r["caminho_relativo"]) as im: ref_aval.append(m.dhash(im.convert("RGB")))
    ref_aval = np.array(ref_aval, dtype=np.uint64)
    T = []
    for t in LARANJA:
        grupo = [(i, rel) for i, rel in enumerate(ok_2) if (str(nova.resolve()), rel) not in chaves_A
                 and max(m.TIPOS, key=lambda x: notas_2[i][x]) == t and hamming_min(dh_2[i], ref_aval) > a.dist_min]
        grupo = sorted(grupo, key=lambda g: -notas_2[g[0]][t])[:a.pool]
        if grupo:
            idx = m.k_centros(X_2[[g[0] for g in grupo]], a.n_treino)
            T += [{"fonte": "segunda", "raiz": str(nova.resolve()), "rel": grupo[i][1], "dhash": dh_2[grupo[i][0]],
                   "tipo_sugerido": t, "nota_fogo": round(notas_2[grupo[i][0]]["fogo"] + notas_2[grupo[i][0]]["fumaca"], 4)} for i in idx]

    resumo = [f"Etapa 20 (seleção) | {datetime.now(timezone.utc).isoformat(timespec='seconds')} | semente {a.semente} | "
              f"{'NOTAS FALSAS (teste do script)' if a.teste_sem_modelo else a.modelo}",
              f"fonte externa: {ext} | imagens {len(rel_e)} | quase iguais ao dataset ou ilegíveis: {fora_e}",
              f"2ª fonte: candidatas {len(pool2)} | quase iguais ao dataset/externo ou ilegíveis: {fora_2}", ""]
    for chave, lista in (("E", E), ("A", A), ("T", T)):
        nome, pre = LISTAS[chave]
        rng.shuffle(lista)
        for k, x in enumerate(lista, 1):
            x["codigo"] = f"{pre}{k:03d}"; x["url"] = url_de(x["raiz"], x["rel"])
        gravar(SAI / f"lista_{nome}.csv", lista, ["codigo", "fonte", "raiz", "rel", "dhash", "tipo_sugerido", "nota_fogo"])
        pagina(m, lista, nome, f"ignis_20_{nome}_{a.semente}")
        c = Counter((x["fonte"], x["tipo_sugerido"]) for x in lista)
        resumo.append(f"{nome.upper()}: {len(lista)} imagens -> revisao_{nome}.html | " + ", ".join(f"{f}/{t}: {v}" for (f, t), v in sorted(c.items())))
    resumo += ["", "Revise as três páginas (cena, fogo, fumaça), exporte os CSVs para relatorios\\20_imagens_novas\\ e siga o passo 3.",
               "Atenção: na lista de treino, só entram imagens com fogo = não E cena = pôr do sol, luzes à noite ou outono."]
    (SAI / "resumo_selecao.txt").write_text("\n".join(resumo) + "\n", encoding="utf-8")
    print("\n".join(resumo))


def completar_externo(a):
    """Mais imagens com chama para o EXTERNO. A pasta "fire" da fonte externa só serve para ESCOLHER candidatas
    (lá há muita fumaça sem chama): o rótulo continua vindo da revisão cega. Códigos continuam a partir do último X."""
    m = m14a(); rng = random.Random(a.semente + 7); ext = Path(a.externa)
    if not ext.is_dir(): sys.exit(f"[PARADO] Pasta não existe: {ext}")
    usados = set()
    for nome in ("externo", "ampliacao", "externo2"):
        if (SAI / f"lista_{nome}.csv").is_file(): usados |= {x["rel"] for x in ler(SAI / f"lista_{nome}.csv")}
    ult = max(int(x["codigo"][1:]) for nome in ("externo", "externo2") if (SAI / f"lista_{nome}.csv").is_file()
              for x in ler(SAI / f"lista_{nome}.csv"))
    cand = [r for r in arquivos(ext) if Path(r).parent.name.lower() == "fire" and r not in usados]
    rng.shuffle(cand); cand = sorted(cand[:a.pre])
    man = ler(RAIZ / a.manifesto)
    ref = np.array([int(r["dhash"], 16) for r in man] + [int(x["dhash"]) for x in ler(SAI / "lista_externo.csv")], dtype=np.uint64)
    print(f"Candidatas na pasta fire ainda não usadas: {len(cand)} (sorteio de até {a.pre}). Conferindo quase iguais...")
    ok, X, dh, fora = medir(m, ext, cand, ref, a.dist_min)
    esc = m.k_centros(X, a.n) if ok else []
    lista = [{"fonte": "externa", "raiz": str(ext.resolve()), "rel": ok[i], "dhash": dh[i], "tipo_sugerido": "", "nota_fogo": ""} for i in esc]
    rng.shuffle(lista)
    for k, x in enumerate(lista, ult + 1):
        x["codigo"] = f"X{k:03d}"; x["url"] = url_de(x["raiz"], x["rel"])
    gravar(SAI / "lista_externo2.csv", lista, ["codigo", "fonte", "raiz", "rel", "dhash", "tipo_sugerido", "nota_fogo"])
    pagina(m, lista, "externo2", f"ignis_20_externo2_{a.semente}")
    txt = [f"Etapa 20 (completar-externo) | {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
           f"candidatas sorteadas: {len(cand)} | quase iguais ou ilegíveis: {fora} | escolhidas (k-centros): {len(lista)} -> revisao_externo2.html",
           "Revisão cega igual à do externo; exporte revisao_externo2_preenchida.csv para relatorios\\20_imagens_novas\\."]
    (SAI / "resumo_externo2.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    print("\n".join(txt))


def revisadas(nome):
    lista = {x["codigo"]: x for x in ler(SAI / f"lista_{nome}.csv")}
    arq = SAI / f"revisao_{nome}_preenchida.csv"
    if not arq.is_file(): return None
    out = []
    for r in ler(arq):
        if r.get("revisado") != "sim" or r["caminho_relativo"] not in lista: continue
        out.append(dict(lista[r["caminho_relativo"]], cena=r["cena"], fogo=r["fogo"], fumaca=r["fumaca"]))
    return out


def exportar_treino(a):
    T = revisadas("treino")
    if T is None: sys.exit("[PARADO] Falta relatorios\\20_imagens_novas\\revisao_treino_preenchida.csv.")
    entra = [x for x in T if x["fogo"] == "nao" and x["cena"] in a.cenas]
    base, dest = RAIZ / a.base, RAIZ / a.saida
    if not (base / "split_manifest.csv").is_file(): sys.exit(f"[PARADO] Falta {a.base}\\split_manifest.csv (rode 19a e 11 antes).")
    if dest.exists():
        if not a.sobrescrever: sys.exit(f"[PARADO] {a.saida} já existe (use --sobrescrever).")
        shutil.rmtree(dest)
    shutil.copytree(base, dest)
    man = ler(dest / "split_manifest.csv"); cols = list(man[0].keys())
    dh_ds = np.array([int(r["dhash"], 16) for r in man], dtype=np.uint64)
    novas, pul = [], []
    for k, x in enumerate(sorted(entra, key=lambda x: x["codigo"]), 1):
        orig = Path(x["raiz"]) / Path(*x["rel"].replace("\\", "/").split("/"))
        b = orig.read_bytes(); sha = hashlib.sha256(b).hexdigest()
        with Image.open(orig) as im:
            w, h = im.size; modo = im.mode; m = m14a(); dh = m.dhash(im.convert("RGB"))
        if hamming_min(dh, dh_ds) <= 10: pul.append((x["codigo"], "quase igual a imagem do dataset")); continue
        nome = f"laranja__{x['codigo']}{orig.suffix.lower()}"
        alvo = dest / "train" / "NoFire" / nome; alvo.write_bytes(b)
        if hashlib.sha256(alvo.read_bytes()).hexdigest() != sha: sys.exit(f"[ERRO] cópia diferente: {nome}")
        novas.append({"label": "NoFire", "source_id": "forest-fire-image-dataset-laranja", "original_path": x["rel"], "filename": nome,
                      "sha256": sha, "dhash": f"{dh:016x}", "width": w, "height": h, "mode": modo,
                      "group_key": f"L{x['codigo']}", "split": "train", "path": f"train/NoFire/{nome}"})
        dh_ds = np.append(dh_ds, np.uint64(dh))
    gravar(dest / "split_manifest.csv", man + novas, cols)
    if (dest / "estratos.csv").is_file():
        est = ler(dest / "estratos.csv"); ce = list(est[0].keys())
        cena = {f"laranja__{x['codigo']}": x for x in entra}
        extra = [{c: "" for c in ce} | {k: v for k, v in {"path": n["path"], "split": "train", "label": "NoFire", "ambiente": "outros",
                                                           "fonte": "forest-fire-image-dataset",
                                                           "fumaca": cena.get(Path(n["filename"]).stem, {}).get("fumaca", ""),
                                                           "group_key": n["group_key"]}.items() if k in ce} for n in novas]
        gravar(dest / "estratos.csv", est + extra, ce)
    c = Counter(x["cena"] for x in entra)
    txt = [f"Etapa 20 (exportar-treino) | {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
           f"base: {a.base} | saída: {a.saida}", f"revisadas na lista de treino: {len(T)} | entram (fogo = não e cena em {a.cenas}): {len(entra)} -> {dict(c)}",
           f"copiadas para train/NoFire: {len(novas)} | puladas: {len(pul)} {pul[:3]}", "",
           f"Próximo: 12_treinar.py --rede efficientnet_b0 --dados {a.saida} --nome efficientnet_b0_v12_neg"]
    (SAI / "resumo_treino.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    print("\n".join(txt))


def probabilidades(b, itens, rede, suf, falso):
    """Como a 14b, mas com caminhos absolutos (as imagens vêm de pastas diferentes)."""
    if falso:
        rng = np.random.default_rng(0); return {rede: (rng.random(len(itens)) ** 3, 0.5, {})}
    import torch
    spec = importlib.util.spec_from_file_location("treino12", RAIZ / "scripts" / "12_treinar.py")
    t12 = importlib.util.module_from_spec(spec); spec.loader.exec_module(t12)
    _, aval = t12.transformacoes(224, "nenhum")
    nome = f"{rede}_{suf}"
    pesos = RAIZ / "data/modelos" / nome / "modelo.pth"; cfg = RAIZ / "relatorios/12_treino" / nome / "config.json"
    if not pesos.exists() or not cfg.exists(): return {}
    lim = json.loads(cfg.read_text(encoding="utf-8"))["limiar_calibrado_na_validacao"]
    md = t12.criar_rede(rede, pre_treinada=False)
    md.load_state_dict(torch.load(pesos, map_location="cpu")["estado"]); md.eval()
    ps = []
    for k in range(0, len(itens), 32):
        X = []
        for i in itens[k:k + 32]:
            with Image.open(i["cam"]) as im: X.append(aval(im.convert("RGB")))
        with torch.no_grad(): ps.append(torch.softmax(md(torch.stack(X)), 1)[:, 1].numpy())
    return {rede: (np.concatenate(ps), lim, {})}


def avaliar(a):
    sys.path.insert(0, str(RAIZ / "scripts"))
    spec = importlib.util.spec_from_file_location("av14b", RAIZ / "scripts" / "14b_avaliar_negativos.py")
    b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
    E = revisadas("externo"); A = revisadas("ampliacao")
    E2 = revisadas("externo2") if (SAI / "lista_externo2.csv").is_file() else None
    if E2: E = (E or []) + E2
    if E is None and A is None: sys.exit("[PARADO] Faltam os CSVs revisados do externo e da ampliação.")
    # negativos da 14a já revisados (mesma regra da 14b) somam-se à ampliação
    n14 = json.loads((RAIZ / "relatorios/14_negativos/origem.json").read_text(encoding="utf-8"))["caminho_local"]
    cand14 = {r["caminho_relativo"] for r in ler(RAIZ / "relatorios/14_negativos/candidatos.csv")}
    antigos = [{"raiz": n14, "rel": r["caminho_relativo"], "cena": r["cena"], "fogo": r["fogo"], "codigo": "14a"}
               for r in ler(RAIZ / "relatorios/14_negativos/revisao_negativos_preenchida.csv")
               if r.get("revisado") == "sim" and r["caminho_relativo"] in cand14]
    neg = [x for x in (A or []) + antigos if x["fogo"] == "nao" and x["cena"] in b.TIPOS]
    ext = [x for x in (E or []) if x["fogo"] in ("sim", "nao")]
    junta = lambda x: (PureWindowsPath if os.name != "nt" and re.match(r"^[A-Za-z]:[\\/]", x["raiz"]) else Path)(x["raiz"]) / Path(*x["rel"].replace("\\", "/").split("/"))
    itens = [{"cam": str(junta(x))} for x in ext + neg]
    txt = [f"Etapa 20 (avaliação) | {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
           f"EXTERNO (outra fonte, rótulo humano cego): {len(ext)} imagens ({sum(x['fogo'] == 'sim' for x in ext)} com fogo, "
           f"{sum(x['fogo'] == 'nao' for x in ext)} sem) | 'incerto' fora: {sum(x['fogo'] == 'incerto' for x in (E or []))}",
           f"NEGATIVOS DIFÍCEIS AMPLIADOS (14a + Etapa 20): {len(neg)} | " + ", ".join(f"{b.TIPOS.get(t, t)} {v}" for t, v in Counter(x['cena'] for x in neg).most_common()), ""]
    linhas = []
    for v in a.versoes:
        rede = next(r for r in b.REDES if v.startswith(r)); suf = v[len(rede) + 1:]
        pr = probabilidades(b, itens, rede, suf, a.teste_sem_modelo) if itens else {}
        if rede not in pr: txt.append(f"{v}: pulado (faltam pesos ou config)"); continue
        p, lim, _ = pr[rede]; al = p >= lim
        pe, pn = al[:len(ext)], al[len(ext):]
        vf = sum(bool(pe[i]) for i, x in enumerate(ext) if x["fogo"] == "sim"); nf = sum(x["fogo"] == "sim" for x in ext)
        fp = sum(bool(pe[i]) for i, x in enumerate(ext) if x["fogo"] == "nao"); nn = len(ext) - nf
        rec = vf / nf if nf else float("nan"); pre = vf / (vf + fp) if vf + fp else float("nan")
        f2 = 5 * pre * rec / (4 * pre + rec) if pre == pre and rec == rec and (pre + rec) else float("nan")
        fs = [i for i, x in enumerate(ext) if x["fogo"] == "nao" and x.get("fumaca") == "sim"]
        fl = [i for i, x in enumerate(ext) if x["fogo"] == "nao" and x.get("fumaca") != "sim"]
        txt += [f"{v} (limiar {lim:.3f})",
                f"  externo: recall de fogo {taxa(vf, nf)} | alarme falso {taxa(fp, nn)} | F2 {pct(f2)}",
                f"    alarme em fumaça SEM chama: {taxa(sum(bool(pe[i]) for i in fs), len(fs))} | em cena sem fumaça: {taxa(sum(bool(pe[i]) for i in fl), len(fl))}",
                f"  negativos difíceis (todos): alarme falso {taxa(sum(bool(x) for x in pn), len(neg))}"]
        lin = {"versao": v, "limiar": round(lim, 4), "externo_recall": round(rec, 4) if nf else "", "externo_fa": round(fp / nn, 4) if nn else "",
               "externo_f2": round(f2, 4) if f2 == f2 else "", "neg_fa": round(sum(bool(x) for x in pn) / len(neg), 4) if neg else ""}
        for t in b.TIPOS:
            idx = [i for i, x in enumerate(neg) if x["cena"] == t]
            if idx:
                k = sum(bool(pn[i]) for i in idx); txt.append(f"    {b.TIPOS[t]:<26} {taxa(k, len(idx))}")
                lin[f"fa_{t}"] = round(k / len(idx), 4); lin[f"n_{t}"] = len(idx)
        pos = [float(p[i]) for i, x in enumerate(ext) if x["fogo"] == "sim"]
        sem = [float(p[i]) for i, x in enumerate(ext) if x["fogo"] == "nao"]
        sol = [float(p[len(ext) + i]) for i, x in enumerate(neg) if x["cena"] == "por_do_sol"]
        auc = lambda ps, ns: sum((q > n) + 0.5 * (q == n) for q in ps for n in ns) / (len(ps) * len(ns)) if ps and ns else float("nan")
        if pos and sol:
            t90 = sorted(pos)[int(math.floor(0.10 * len(pos)))]
            fa90 = sum(q >= t90 for q in sol) / len(sol)
            txt.append(f"  sem limiar: AUC externo {auc(pos, sem):.3f} | AUC fogo x pôr do sol {auc(pos, sol):.3f} | "
                       f"pôr do sol com o limiar que dá 90% de recall no externo: {pct(fa90)} (análise; limiar escolhido no próprio externo)")
            lin |= {"auc_externo": round(auc(pos, sem), 4), "auc_fogo_por_do_sol": round(auc(pos, sol), 4), "fa_por_do_sol_recall90": round(fa90, 4)}
        txt.append(""); linhas.append(lin)
        gravar(SAI / f"predicoes_{v}.csv", [{"codigo": x.get("codigo", ""), "grupo": "externo" if k < len(ext) else "negativo",
                                             "fogo": x["fogo"], "fumaca": x.get("fumaca", ""), "cena": x.get("cena", ""),
                                             "prob_fogo": round(float(p[k]), 4), "alarme": int(bool(al[k]))}
                                            for k, x in enumerate(ext + neg)], ["codigo", "grupo", "fogo", "fumaca", "cena", "prob_fogo", "alarme"])
    txt += ["Leitura: o externo mede se a rede generaliza para fotos de outra fonte; a taxa em cada cena difícil, com",
            "cerca de 100 imagens, tem intervalo bem mais estreito que com 27. Nenhuma destas imagens entrou no treino."]
    if linhas:
        cols = sorted({k for l in linhas for k in l}, key=lambda k: (k != "versao", k))
        gravar(SAI / "avaliacao.csv", linhas, cols)
    (SAI / "avaliacao.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    print("\n".join(txt))


def main():
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("selecionar")
    s.add_argument("--externa", required=True); s.add_argument("--nova", required=True)
    s.add_argument("--n-externo", type=int, default=150); s.add_argument("--n-ampliacao", type=int, default=90)
    s.add_argument("--n-treino", type=int, default=50); s.add_argument("--pool", type=int, default=300)
    s.add_argument("--dist-min", type=int, default=10); s.add_argument("--semente", type=int, default=42)
    s.add_argument("--modelo", default="openai/clip-vit-base-patch16")
    s.add_argument("--manifesto", default="data/treino_ignis/split_manifest.csv"); s.add_argument("--teste-sem-modelo", action="store_true")
    e = sub.add_parser("exportar-treino")
    e.add_argument("--base", default="data/treino_ignis_v12"); e.add_argument("--saida", default="data/treino_ignis_v12_neg")
    e.add_argument("--sobrescrever", action="store_true")
    e.add_argument("--cenas", nargs="+", default=["por_do_sol", "luzes_noite", "outono", "reflexo_brilho"],
                   help="cenas (pela revisão) que entram como sem fogo no treino; reflexo_brilho entrou em 02/12, antes de qualquer "
                        "treino ou avaliação com elas: a revisão marcou assim a maioria das sugeridas como outono")
    c = sub.add_parser("completar-externo")
    c.add_argument("--externa", required=True); c.add_argument("--n", type=int, default=120); c.add_argument("--pre", type=int, default=600)
    c.add_argument("--dist-min", type=int, default=10); c.add_argument("--semente", type=int, default=42)
    c.add_argument("--manifesto", default="data/treino_ignis/split_manifest.csv")
    v = sub.add_parser("avaliar")
    v.add_argument("--versoes", nargs="+", default=["efficientnet_b0_torchvision", "efficientnet_b0_cor"])
    v.add_argument("--teste-sem-modelo", action="store_true")
    a = ap.parse_args()
    {"selecionar": selecionar, "completar-externo": completar_externo, "exportar-treino": exportar_treino, "avaliar": avaliar}[a.cmd](a)


if __name__ == "__main__":
    main()
