# dataset_ignis_alert – preparação do dataset (Ignis Alert)

**Site do projeto:** https://mariadlribeiro.github.io/dataset_ignis_alert/

**Benchmark parametrizável (LEAS):** [`benchmark/`](benchmark/README.md) — escolha uma campanha de experimentos e rode com `python benchmark/rodar.py --campanha <nome>`.

O site fica na pasta `docs/` (página, vídeo da retrospectiva e imagem de capa) e é publicado pelo GitHub Pages a partir dela.

Pipeline reprodutível, um dataset por vez. Originais nunca são modificados; imagens ficam fora do git
(`data/` no `.gitignore`) e a rastreabilidade vem dos manifestos SHA-256 e dos CSVs em `relatorios/`.

Hoje o dataset tem **1.388 imagens**: as da fonte 1 (`fire-dataset`, 999 arquivos) mais **400 imagens de floresta**
escolhidas entre os 11.034 arquivos da fonte 2 (`forest-fire-image-dataset`). Fogo = chamas visíveis; fumaça sozinha não conta como fogo.
Cada grupo de duplicatas fica inteiro em uma só parte (treino, validação ou teste).

Revisão humana da 2ª fonte (24 a 26/11/2026): **as 400 imagens novas** passaram por revisão humana cega, por uma revisora. O fogo bateu com a revisão por IA em 399 de 400; a única diferença foi uma imagem marcada como incerta, que ficou em "outros" e sem fogo (`decisoes_pendencias.csv`). Nenhum rótulo de fogo do teste mudou. O ambiente estava errado em 87 das 400 (81 na primeira amostra de 184 e 6 nas 216 restantes), quase sempre "outros" no lugar de floresta. Com a correção, a floresta tem **511 imagens com fogo e 579 sem fogo** (antes: 510 e 510). Números consolidados no `DATASHEET.md`.

| Etapa | Script(s) | O que faz |
|---|---|---|
| 1. Origem | `01_origem.py` | Inventário e manifesto SHA-256 dos originais |
| 2. Validação | `02_validacao.py` | Arquivos corrompidos, formatos e tamanhos |
| 3. Duplicatas | `03_duplicatas.py`, `04b_pagina_pares.py` | Exatas (SHA) e quase iguais (dHash, limiar 6) |
| 4. Divisão | `04_divisao.py` | Treino/validação/teste por grupo, nunca por imagem |
| 5. Revisão | `05a`–`05d` | Sugestões do CLIP; a decisão final é humana e vira CSV |
| 6. Plano | `06_plano.py` | Plano da organização, aprovado antes de copiar |
| 7. Cópia | `07_organizar.py` | Cópia conferida por SHA para `data/dataset_organizado/` |
| 8. Equilíbrio | `08_equilibrio.py` | Pesos do sampler por classe, estrato ou ambiente |
| 9. Condições | `09a`–`09e` | Medidas de luz, tamanho, formato, nitidez, cor e moldura |
| 10. Segunda fonte | `10a`–`10j` | Inventário, sugestões, seleção por diversidade, integração, revisão humana cega das rotuladas por IA, desempate, aplicação dos rótulos humanos e revisão das 216 que ainda têm só o rótulo da IA (`10j`) |
| 11. Exportar para o treino | `11_exportar_treino.py` | Cópia em `train/val/test` × `Fire/NoFire` com `split_manifest.csv` no formato do RD_Ignisalert |
| 12. Treino e avaliação | `12_treinar.py` | ResNet18, DenseNet121 ou EfficientNet-B0; limiar calibrado na validação; teste usado uma vez e quebrado por condição |
| 13. Teste de atalho | `13a`, `13b` | Imagens de floresta quadradas e pequenas da 2ª fonte, com e sem fogo, revisadas às cegas; mede se a rede usa o formato em vez da chama |
| 14. Negativos difíceis | `14a`–`14c` | Cenas sem fogo que parecem fogo ou fumaça (pôr do sol, neblina, nuvens, outono, luzes à noite, reflexos), da 2ª fonte e fora do dataset, revisadas às cegas; mede a taxa de falso alarme só nelas. `14c`: 2ª rodada com faróis e chama controlada (lareira, vela, fogão), aceitando fotos da equipe |
| 15. Robustez | `15a`–`15d` | Quase-duplicatas por conteúdo (CLIP/DINOv2) entre splits e fontes; linha de base só com cor; teste em tons de cinza; Grad-CAM (onde a rede olha) |
| 17. Dependência de cor | `12 --aumento cor`, `17` | Treina a mesma rede com variação forte de matiz/saturação e 25% das imagens em cinza (só no treino) e compara com o treino atual: recall de fogo no teste, alarme falso no pôr do sol (com intervalo de 95%) e recall em cinza. Pedido do professor em 30/11/2026 |
| 18. Kappa entre revisoras | `18a`, `18b` | Amostra estratificada de 100 imagens já revisadas; página cega com as imagens embutidas (pode ser enviada à 2ª revisora) e kappa de Cohen para fogo, fumaça e ambiente. Pedido do professor em 30/11/2026 |
| 19. Divisão v1.2 | `19a`, `19b` | Junta num só conjunto os 34 pares de mesma cena ou mesmo incêndio da Etapa 15a (treino > validação > teste) numa cópia do inventário; compara o treino v1.1 × v1.2 nas mesmas imagens de teste |
| 20. Imagens novas | `20` | Fonte externa (The Wildfire Dataset) para testar generalização; mais pôr do sol e luzes à noite nos negativos difíceis; cenas laranja sem fogo para o treino, separadas por dHash de tudo que é avaliação. Tudo com revisão humana cega |
| 16. Privacidade e versão | `16` | Remove EXIF/GPS sem recodificar, borra rostos e placas marcados por uma pessoa e gera a cópia pública versionada com manifesto |

Achado principal (etapa 9): igualar a quantidade não igualou as condições. Imagens sem fogo são mais
quadradas e menores; imagens com fogo são mais escuras. Isso é risco de atalho para o modelo e está
documentado no site, com as medidas propostas para o treino.

O que ficou de fora de cada etapa não é apagado: vai para um CSV com o motivo (por exemplo
`relatorios/10_nova_fonte/.../fora.csv`).

Ficha técnica do dataset (origem, rótulos, usos indicados, vieses e limites): [`DATASHEET.md`](DATASHEET.md). Critérios de toda revisão humana (fogo × pôr do sol, fumaça × neblina × nuvem, quando usar "incerto"): [`GUIA_ROTULAGEM.md`](GUIA_ROTULAGEM.md). Versões marcadas com tags do git (`v1.0`).

## Uso
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python scripts/01_origem.py
```
