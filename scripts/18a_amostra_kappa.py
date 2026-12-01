#!/usr/bin/env python3
r"""
Etapa 18a - AMOSTRA para a CONCORDÂNCIA ENTRE REVISORAS (kappa de Cohen). Nada no dataset muda.

Pedido do professor (30/11/2026, item 6): a revisão foi feita por uma única pessoa, o que impede medir a concordância
entre revisoras. A segunda revisora revisa às cegas 100 imagens JÁ revisadas por uma pessoa, e a Etapa 18b calcula
o kappa contra o rótulo que está no dataset.

Desenho:
  * universo: imagens incluídas cujo fogo E ambiente vieram de revisão humana (fonte_fogo = fonte_ambiente =
    revisao_humana), das duas fontes;
  * sorteio estratificado por ambiente|fogo, proporcional, com pelo menos --minimo por estrato, para que classes
    raras (casa, prédios sem fogo) também apareçam; semente fixa;
  * a página é CEGA: cada imagem aparece com um código (K001...), sem nome de arquivo, pasta, fonte, split nem
    sugestão. Os rótulos do dataset ficam só em amostra.csv, que a 18b lê;
  * a página é um único arquivo HTML com as imagens embutidas (reduzidas a no máximo --lado px), para poder ser
    enviada à segunda revisora por e-mail ou WhatsApp e aberta em qualquer navegador, sem o repositório.
    O progresso fica salvo no navegador; o botão Exportar baixa revisao_kappa_<revisora>_preenchida.csv.

Uso (PowerShell, na raiz do repositório):
  .\.venv\Scripts\python.exe scripts\18a_amostra_kappa.py --revisora heduarda
Saídas em relatorios/18_kappa/: amostra.csv (com os rótulos do dataset), revisao_kappa_<revisora>.html, resumo.txt
Depois: a revisora exporta o CSV, que vai para relatorios/18_kappa/, e então:
  .\.venv\Scripts\python.exe scripts\18b_kappa.py --revisora heduarda
"""
import argparse, base64, csv, io, json, random
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
AMBIENTES = ["floresta", "cidade", "casa", "predios", "outros", "incerto"]


def ler(c):
    with open(c, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def cotas(contagem, total, minimo):
    """Proporcional ao tamanho do estrato, com mínimo por estrato (maiores restos recebem as sobras)."""
    q = {k: min(v, minimo) for k, v in contagem.items()}
    resto = total - sum(q.values())
    if resto < 0: raise SystemExit("[ERRO] --minimo grande demais para o total")
    disp = {k: contagem[k] - q[k] for k in contagem}
    tot = sum(disp.values())
    ideal = {k: resto * disp[k] / tot for k in disp}
    for k in q: q[k] += min(disp[k], int(ideal[k]))
    falta = total - sum(q.values())
    for k in sorted(ideal, key=lambda k: ideal[k] - int(ideal[k]), reverse=True):
        if falta <= 0: break
        if q[k] < contagem[k]: q[k] += 1; falta -= 1
    return q


def miniatura(caminho, lado):
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(caminho)).convert("RGB")
    im.thumbnail((lado, lado))
    b = io.BytesIO(); im.save(b, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


PAGINA = r"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Revisão cega para o kappa – Ignis Alert</title>
<style>
:root{--papel:#f3f4f1;--folha:#fff;--tinta:#1e2421;--mudo:#5f6862;--linha:#d5d9d3;--brasa:#b93d0f;--mata:#2d6a4a;--foco:#1f5fbf}
*{box-sizing:border-box}body{margin:0;background:var(--papel);color:var(--tinta);font:15px/1.45 "Segoe UI",system-ui,sans-serif}
header{display:flex;gap:16px;align-items:center;padding:10px 18px;background:var(--folha);border-bottom:1px solid var(--linha);position:sticky;top:0}
header b{font-size:17px}#prog{flex:1;height:8px;background:var(--linha);border-radius:4px;overflow:hidden}#prog i{display:block;height:100%;background:var(--mata)}
main{display:grid;grid-template-columns:1fr 420px;gap:18px;padding:18px;max-width:1500px;margin:auto}
#palco{background:#1a1d1b;border-radius:10px;display:flex;align-items:center;justify-content:center;min-height:70vh}
#palco img{max-width:100%;max-height:80vh}
aside{background:var(--folha);border:1px solid var(--linha);border-radius:10px;padding:16px;display:flex;flex-direction:column;gap:14px}
fieldset{border:1px solid var(--linha);border-radius:8px;padding:10px 12px}legend{font-weight:700}
.ops{display:flex;flex-wrap:wrap;gap:6px}.ops button{border:1px solid var(--linha);background:var(--folha);border-radius:6px;padding:7px 12px;font:inherit;cursor:pointer}
.ops button.on{background:var(--tinta);color:#fff;border-color:var(--tinta)}.crit{font-size:13px;color:var(--mudo);margin:6px 0 0}
nav{display:flex;gap:8px}nav button,.exp{font:inherit;padding:9px 14px;border-radius:6px;border:1px solid var(--linha);background:var(--folha);cursor:pointer}
.exp{background:var(--mata);color:#fff;border-color:var(--mata)}#cod{font-size:20px;font-weight:700}#aviso{color:var(--brasa);font-weight:600}
</style></head><body>
<header><b>Revisão cega · kappa</b><span id="cont"></span><div id="prog"><i></i></div><button class="exp" onclick="exportar()">Exportar CSV</button></header>
<main><div id="palco"><img id="img" alt="imagem a revisar"></div>
<aside><div id="cod"></div>
<p class="crit">Rotule o que está na imagem, sem pensar em pasta ou nome de arquivo. Atalhos: F/N/I (fogo), S/X/U (fumaça), 1–6 (ambiente), ← → para navegar.</p>
<fieldset><legend>Fogo</legend><div class="ops" data-c="fogo"><button data-v="sim">sim</button><button data-v="nao">não</button><button data-v="incerto">incerto</button></div>
<p class="crit">Sim = chama visível, mesmo pequena. Céu laranja, brasa sem chama, só fumaça, reflexo ou luz artificial = não.</p></fieldset>
<fieldset><legend>Fumaça</legend><div class="ops" data-c="fumaca"><button data-v="sim">sim</button><button data-v="nao">não</button><button data-v="incerto">incerto</button></div>
<p class="crit">Sim = fumaça de queima (sai de um ponto, coluna ou pluma). Neblina, nuvem, vapor ou poeira = não.</p></fieldset>
<fieldset><legend>Ambiente</legend><div class="ops" data-c="ambiente"><button data-v="floresta">floresta</button><button data-v="cidade">cidade</button><button data-v="casa">casa</button><button data-v="predios">prédios</button><button data-v="outros">outros</button><button data-v="incerto">incerto</button></div>
<p class="crit">Onde a cena acontece. Floresta: vegetação domina. Casa: residência é o assunto. Prédios: comercial/industrial. Outros: campo aberto, montanha, lago, veículo, objeto.</p></fieldset>
<p id="aviso"></p>
<nav><button onclick="ir(-1)">← anterior</button><button onclick="ir(1)">próxima →</button><button onclick="proxVazia()">próxima sem resposta</button></nav>
</aside></main>
<script>
const ITENS=__ITENS__, CHAVE="__CHAVE__", ARQ="__ARQ__";
let R={};try{R=JSON.parse(localStorage.getItem(CHAVE)||"{}")}catch(e){}
let i=0;
function salvar(){try{localStorage.setItem(CHAVE,JSON.stringify(R))}catch(e){}}
function feito(c){const r=R[c]||{};return r.fogo&&r.fumaca&&r.ambiente}
function mostrar(){const it=ITENS[i];document.getElementById('img').src=it.img;document.getElementById('cod').textContent=it.codigo+"  ("+(i+1)+" de "+ITENS.length+")";
 document.querySelectorAll('.ops').forEach(o=>{const c=o.dataset.c;o.querySelectorAll('button').forEach(b=>b.classList.toggle('on',(R[it.codigo]||{})[c]===b.dataset.v))});
 const n=ITENS.filter(x=>feito(x.codigo)).length;document.getElementById('cont').textContent=n+" de "+ITENS.length+" completas";document.querySelector('#prog i').style.width=(100*n/ITENS.length)+"%";
 document.getElementById('aviso').textContent=feito(it.codigo)?"":"Faltam campos nesta imagem."}
function marcar(c,v){const k=ITENS[i].codigo;R[k]=Object.assign(R[k]||{},{[c]:v,quando:new Date().toISOString()});salvar();mostrar();if(feito(k))setTimeout(()=>ir(1),150)}
document.querySelectorAll('.ops').forEach(o=>o.addEventListener('click',e=>{if(e.target.dataset.v)marcar(o.dataset.c,e.target.dataset.v)}));
function ir(d){i=Math.max(0,Math.min(ITENS.length-1,i+d));mostrar()}
function proxVazia(){for(let k=1;k<=ITENS.length;k++){const j=(i+k)%ITENS.length;if(!feito(ITENS[j].codigo)){i=j;mostrar();return}}alert("Todas completas. Clique em Exportar CSV.")}
document.addEventListener('keydown',e=>{const m={f:['fogo','sim'],n:['fogo','nao'],i:['fogo','incerto'],s:['fumaca','sim'],x:['fumaca','nao'],u:['fumaca','incerto'],
 '1':['ambiente','floresta'],'2':['ambiente','cidade'],'3':['ambiente','casa'],'4':['ambiente','predios'],'5':['ambiente','outros'],'6':['ambiente','incerto']}[e.key.toLowerCase()];
 if(m)marcar(m[0],m[1]);else if(e.key==='ArrowRight')ir(1);else if(e.key==='ArrowLeft')ir(-1)});
function exportar(){const l=[["codigo","fogo","fumaca","ambiente","quando"]];ITENS.forEach(x=>{const r=R[x.codigo]||{};l.push([x.codigo,r.fogo||"",r.fumaca||"",r.ambiente||"",r.quando||""])});
 const csv=l.map(x=>x.map(v=>'"'+String(v).replace(/"/g,'""')+'"').join(",")).join("\n");const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(["﻿"+csv],{type:"text/csv"}));a.download=ARQ;a.click()}
mostrar();
</script></body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inventario", default="relatorios/10_nova_fonte/inventario_combinado.csv")
    ap.add_argument("--revisora", default="heduarda")
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--minimo", type=int, default=3)
    ap.add_argument("--lado", type=int, default=900)
    ap.add_argument("--semente", type=int, default=42)
    a = ap.parse_args()
    inv = [r for r in ler(RAIZ / a.inventario)
           if r["situacao"] == "incluida" and r["fonte_fogo"] == "revisao_humana" and r["fonte_ambiente"] == "revisao_humana"]
    est = lambda r: f"{r['ambiente']}|{r['fogo']}"
    grupos = defaultdict(list)
    for r in inv: grupos[est(r)].append(r)
    q = cotas(Counter({k: len(v) for k, v in grupos.items()}), a.n, a.minimo)
    rng = random.Random(a.semente)
    amostra = []
    for k in sorted(grupos):
        amostra += rng.sample(sorted(grupos[k], key=lambda r: r["sha256"]), q[k])
    rng.shuffle(amostra)
    faltam = [r["destino"] for r in amostra if not (RAIZ / r["destino"]).is_file()]
    if faltam:
        raise SystemExit(f"[PARADO] {len(faltam)} imagens não estão em data/dataset_organizado (ex.: {faltam[0]}). Rode a Etapa 7 antes.")
    sai = RAIZ / "relatorios/18_kappa"; sai.mkdir(parents=True, exist_ok=True)
    itens, linhas = [], []
    for j, r in enumerate(amostra, 1):
        cod = f"K{j:03d}"
        itens.append({"codigo": cod, "img": miniatura(RAIZ / r["destino"], a.lado)})
        linhas.append({"codigo": cod, "estrato": est(r), "dataset": r["dataset"], "split": r["split"], "destino": r["destino"],
                       "sha256": r["sha256"], "fogo_dataset": r["fogo"], "fumaca_dataset": r["fumaca"],
                       "fonte_fumaca": r["fonte_fumaca"], "ambiente_dataset": r["ambiente"]})
    with open(sai / "amostra.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0]), lineterminator="\n"); w.writeheader(); w.writerows(linhas)
    arq = f"revisao_kappa_{a.revisora}_preenchida.csv"
    html = (PAGINA.replace("__ITENS__", json.dumps(itens)).replace("__CHAVE__", f"ignis_kappa_{a.revisora}_{a.semente}")
            .replace("__ARQ__", arq))
    (sai / f"revisao_kappa_{a.revisora}.html").write_text(html, encoding="utf-8")
    c = Counter(est(r) for r in amostra)
    txt = [f"Etapa 18a | {datetime.now(timezone.utc).isoformat(timespec='seconds')} | semente {a.semente}",
           f"universo (fogo e ambiente por revisão humana): {len(inv)} | amostra: {len(amostra)} | revisora: {a.revisora}", "",
           "  estrato (ambiente|fogo)       no universo   na amostra"]
    txt += [f"  {k:<28} {len(grupos[k]):>10} {c[k]:>12}" for k in sorted(grupos)]
    txt += ["", f"Página cega: relatorios/18_kappa/revisao_kappa_{a.revisora}.html ({(sai / f'revisao_kappa_{a.revisora}.html').stat().st_size / 1e6:.1f} MB, imagens embutidas).",
            f"A revisora exporta {arq} e o arquivo vai para relatorios/18_kappa/. Depois: scripts\\18b_kappa.py --revisora {a.revisora}"]
    (sai / "resumo.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    print("\n".join(txt))


if __name__ == "__main__":
    main()
