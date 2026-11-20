# Exemplos locais de diagnósticos

Execute os comandos na raiz do repositório. Todos os dados, identificadores e descrições são fictícios. O MP4 e o PNG (`sample-4x5.png`) são mídias sintéticas criadas para conferir metadados localmente.

```sh
python scripts/creative_qa.py --manifest examples/diagnostics/creative.json
python scripts/creative_matrix.py --manifest examples/diagnostics/creative-matrix.json
python scripts/fatigue_radar.py --input examples/diagnostics/fatigue-series.json
python scripts/weekly_report.py --previous examples/diagnostics/previous-week.json --current examples/diagnostics/current-week.json
python scripts/test_plan.py --plan examples/diagnostics/test-plan.json
python scripts/test_eval.py --input examples/diagnostics/test-eval.json
```

Adicione `--format json` ou `--lang en` a qualquer comando para obter saída estruturada ou em inglês.

- **`creative.json` (`creative_qa.py`)**: possui um vídeo 9:16 de 12 segundos, reporta as safe zones oficiais em pixels (`950×979 px` para Reels/Stories; caixa segura de grid `1012×1230 px` para Feed 4:5), calcula recorte 4:5 em `x=0, y=285` e gera alerta de urgência na legenda. Também suporta imagens estáticas (`images`, como `sample-4x5.png`) sem Pillow.
- **`creative-matrix.json` (`creative_matrix.py`)**: avalia diversidade Andromeda entre 3 conceitos distintos (consciência × motivador × ângulo × formato × persona) e sinal de orçamento (`BRL 840` em 7 dias ÷ 3 conceitos = `4,67×` CPA alvo).
- **`fatigue-series.json` (`fatigue_radar.py`)**: demonstra as 5 classificações por anúncio — `301` saudável, `302` fadiga criativa (frequência + queda de Hook/CTR + flag `Creative Fatigue`), `303` inflação de leilão (CPM +35% com CTR/CVR estáveis), `304` vazamento pós-clique (queda de LPV/CVR com CTR estável) e `305` sinal insuficiente.
- **`previous-week.json` + `current-week.json` (`weekly_report.py`)**: separa site e WhatsApp, valida granularidade, lag no fuso do relatório e janelas de atribuição 2026.
- **`test-plan.json` (`test_plan.py`)**: planeja um A/B de gancho (14 dias + 7 dias de lag → 1ª leitura em 23/11/2026); quando `baseline_rate` e exposição por grupo são informados, calcula MDE e poder estatístico em stdlib.
- **`test-eval.json` (`test_eval.py`)**: lê resultados maduros de 2.500 vs 2.520 expostos, valida ausência de SRM (qui-quadrado), calcula IC 95% (Newcombe-Wilson) e declara a variante B vencedora (`p < 0,05`).

[Referência de campos e interpretação](../../references/creative-testing.md)
