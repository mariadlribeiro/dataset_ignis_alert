#!/usr/bin/env python3
r"""
Etapa 19a - DIVISÃO v1.2: junta num único conjunto os pares de MESMA CENA ou MESMO INCÊNDIO confirmados na Etapa 15a.

Pedido do professor (30/11/2026, item 5): os 34 pares confirmados pela revisão cega (4 "mesma cena" e 30 "mesmo
incêndio em outra foto") ainda estavam em conjuntos diferentes. A v1.2 trata cada par como as duplicatas do dHash:
o grupo inteiro fica num único split.

Regra (fixada antes de olhar qualquer resultado):
  * pares de triagem_pares.csv com confirmado_pela_revisora = sim ou mesmo_incendio são ligados (união de grupos);
    os grupos de duplicatas da Etapa 3 (unidade_divisao) continuam inteiros;
  * cada componente ligado vai para o split "mais a montante" entre os seus membros: treino > validação > teste.
    Assim nenhuma imagem nova entra no teste, e o teste continua sem imagem que tenha "irmã" no treino;
  * nada mais muda: rótulos, arquivos e os outros splits ficam iguais.

NÃO altera o inventário original: grava uma CÓPIA (inventario_v1_2.csv) ao lado dele.
Uso (PowerShell, na raiz):
  .\.venv\Scripts\python.exe scripts\19a_reagrupar_pares.py
  .\.venv\Scripts\python.exe scripts\11_exportar_treino.py --inventario data\dataset_organizado\inventario_v1_2.csv --saida data\treino_ignis_v12
  .\.venv\Scripts\python.exe scripts\12_treinar.py --rede efficientnet_b0 --dados data\treino_ignis_v12 --nome efficientnet_b0_v12
  .\.venv\Scripts\python.exe scripts\19b_comparar_v12.py
Saídas: data/dataset_organizado/inventario_v1_2.csv (fora do git) e relatorios/19_pares/ (movidas.csv, resumo.txt)
"""
import argparse, csv
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PRIORIDADE = {"treino": 0, "validacao": 1, "teste": 2}


def ler(c):
    with open(c, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inventario", default="data/dataset_organizado/inventario.csv")
    ap.add_argument("--pares", default="relatorios/15_robustez/duplicatas_clip-vit-base-patch16/triagem_pares.csv")
    ap.add_argument("--saida", default="data/dataset_organizado/inventario_v1_2.csv")
    a = ap.parse_args()
    inv = ler(RAIZ / a.inventario)
    cols = list(inv[0].keys())
    por_nome = {r["nome_novo"]: r for r in inv if r["situacao"] == "incluida"}
    pares = [p for p in ler(RAIZ / a.pares) if p["confirmado_pela_revisora"] in ("sim", "mesmo_incendio")]

    pai = {}
    def raiz(x):
        pai.setdefault(x, x)
        while pai[x] != x: pai[x] = pai[pai[x]]; x = pai[x]
        return x
    def une(x, y): pai[raiz(x)] = raiz(y)

    faltam = []
    for p in pares:
        na, nb = Path(p["a"]).name, Path(p["b"]).name
        if na not in por_nome or nb not in por_nome: faltam.append((na, nb)); continue
        une(por_nome[na]["unidade_divisao"], por_nome[nb]["unidade_divisao"])
    if faltam: raise SystemExit(f"[PARADO] {len(faltam)} imagens dos pares não estão no inventário, ex.: {faltam[0]}")

    membros = defaultdict(list)                      # componente -> linhas do inventário
    for r in por_nome.values():
        if r["unidade_divisao"] in pai: membros[raiz(r["unidade_divisao"])].append(r)
    movidas = []
    for comp, rs in membros.items():
        destino = min((r["split"] for r in rs), key=PRIORIDADE.get)
        nova_unidade = min(r["unidade_divisao"] for r in rs)
        for r in rs:
            if r["split"] != destino:
                movidas.append({"nome_novo": r["nome_novo"], "fogo": r["fogo"], "ambiente": r["ambiente"],
                                "de": r["split"], "para": destino, "unidade_antiga": r["unidade_divisao"], "unidade_nova": nova_unidade})
            r["split"] = destino; r["unidade_divisao"] = nova_unidade

    with open(RAIZ / a.saida, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n"); w.writeheader(); w.writerows(inv)
    sai = RAIZ / "relatorios/19_pares"; sai.mkdir(parents=True, exist_ok=True)
    with open(sai / "movidas.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["nome_novo", "fogo", "ambiente", "de", "para", "unidade_antiga", "unidade_nova"], lineterminator="\n")
        w.writeheader(); w.writerows(movidas)
    antes = Counter((r["split"], r["fogo"]) for r in ler(RAIZ / a.inventario) if r["situacao"] == "incluida")
    depois = Counter((r["split"], r["fogo"]) for r in inv if r["situacao"] == "incluida")
    txt = [f"Etapa 19a | {datetime.now(timezone.utc).isoformat(timespec='seconds')} | divisão v1.2",
           f"pares confirmados: {len(pares)} (mesma cena {sum(p['confirmado_pela_revisora'] == 'sim' for p in pares)}, "
           f"mesmo incêndio {sum(p['confirmado_pela_revisora'] == 'mesmo_incendio' for p in pares)}) | componentes ligados: {len(membros)}",
           f"imagens que mudam de split: {len(movidas)} -> " + ", ".join(f"{k[0]}→{k[1]}: {v}" for k, v in sorted(Counter((m['de'], m['para']) for m in movidas).items())), "",
           "  split        com fogo (v1.1 → v1.2)   sem fogo (v1.1 → v1.2)   total"]
    for s in ("treino", "validacao", "teste"):
        txt.append(f"  {s:<12} {antes[(s, 'sim')]:>8} → {depois[(s, 'sim')]:<12} {antes[(s, 'nao')]:>8} → {depois[(s, 'nao')]:<12} "
                   f"{antes[(s, 'sim')] + antes[(s, 'nao')]} → {depois[(s, 'sim')] + depois[(s, 'nao')]}")
    txt += ["", f"Inventário v1.2: {a.saida} (o original não foi alterado).",
            "Próximo: 11_exportar_treino.py --inventario ... --saida data\\treino_ignis_v12, depois 12_treinar.py --dados data\\treino_ignis_v12."]
    (sai / "resumo.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    print("\n".join(txt))


if __name__ == "__main__":
    main()
