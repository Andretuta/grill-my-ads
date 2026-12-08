<p align="center">
  <img src="assets/icon.png" alt="ícone grill-my-ads" width="160">
</p>

<h1 align="center">grill-my-ads</h1>

<p align="center">
  <b>Um gestor de tráfego implacável no seu terminal.</b><br>
  Uma skill do Claude que te entrevista sobre o produto (e, se você pedir, lê o seu repositório) e monta anúncios no Meta (Facebook · Instagram · WhatsApp · Messenger) pelo MCP oficial do Meta Ads, sempre como rascunho. Só publica com o seu "ok".
</p>

<p align="center">
  <a href="README.md">🇺🇸 Read in English</a>
  <br><br><a href="https://m8ven.ai/mcp/andretuta-grill-my-ads-1cefy2?s=readme"><img src="https://m8ven.ai/badge/mcp/andretuta-grill-my-ads-1cefy2?variant=verified&v=f45c281cd97490ed874dbea0b8e2ea3e" alt="M8ven Verified"></a>
</p>

---

## O que faz

| Comando | Resultado |
|---|---|
| `/grill-my-ads plan` | Entrevista, conta de margem, comparação de destinos, conceitos de anúncio e plano validado. Funciona sem o MCP. |
| `/grill-my-ads` ou `create` | Revisa o plano, cria objetos pausados, confere os rascunhos e apresenta prévias para uma aprovação separada de ativação. |
| `/grill-my-ads --repo` | Pesquisa o projeto com sua autorização e pode gerar um vídeo de demonstração a partir do código. |
| `/grill-my-ads doctor` | Verifica ambiente, recursos do conector e visibilidade de regras nativas. |
| `/grill-my-ads audit` | Mostra evidências, cobertura, nota quando a base permite e correções priorizadas. Se você pedir, confere a conta e as páginas de destino contra [19 heurísticas de campo](references/field-playbook.md). |
| `/grill-my-ads roi` | Cruza gasto do Meta com checkout ou CRM e mostra a cobertura da junção junto às métricas. |
| `/grill-my-ads report` ou `test` | Compara períodos equivalentes, analisa criativos e etapas do CRM ou prepara um teste com critérios de evidência. |

A entrevista começa pelo resultado que importa ao negócio e como medi-lo. Site, formulário e WhatsApp têm checagens próprias. Benchmarks contextualizam a análise. O plano, os rascunhos verificados e o registro da sessão documentam a verba e os objetos aprovados.

## Instalar e usar

Para Claude Code, clone na pasta de skills.

```bash
git clone https://github.com/Andretuta/grill-my-ads ~/.claude/skills/grill-my-ads
```

Para Claude.ai, envie um ZIP da skill em Personalizar → Skills. Para Codex, coloque a pasta que contém `SKILL.md` em um diretório de skills compatível, como `~/.agents/skills/grill-my-ads`, e chame `$grill-my-ads`. Confirme se o cliente encontrou a skill.

Os scripts usam Python 3.9+ com biblioteca padrão. Conecte o [MCP oficial do Meta Ads](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-get-started) para consultar ou alterar uma conta. A análise de mídia usa `ffprobe` quando disponível. O vídeo do repositório usa [brag](https://github.com/latent-spaces/brag), Node e FFmpeg. Consulte [planejamento e lançamento](references/plan-and-launch.md) para os formatos de entrada, tratamento de credenciais e etapas de ativação.

## Scripts e exemplos

| Área | Ferramentas incluídas (24 scripts CLI) |
|---|---|
| Planejamento e lançamento | `doctor.py`, `plan_builder.py`, `preflight.py`, `snapshot_adapter.py`, `draft_diff.py`, `run_journal.py` |
| Medição do negócio e pacing | `meta_export_bridge.py`, `normalize_csv.py`, `roi.py`, `audit_score.py`, `budget.py`, `budget_pacing.py`, `unit_economics.py` |
| Criativos e diagnósticos | `creative_matrix.py`, `creative_qa.py`, `policy_lint.py`, `fatigue_radar.py`, `weekly_report.py`, `test_plan.py`, `test_eval.py` |
| Privacidade e catálogo | `audience_hash.py`, `catalog_qa.py` |
| Destino e rastreamento | `utm.py`, `landing_check.py` |

Na pasta do repositório:

```text
python scripts/doctor.py
python scripts/doctor.py --list-tools
python scripts/utm.py https://example.com/oferta --parameters-only
python -m unittest discover -s tests -v
```

Os [exemplos executáveis](examples/) cobrem [planejamento e lançamento](examples/launch/README.md), [ROI de WhatsApp](examples/roi/whatsapp/README.md), [presets de CSV](examples/roi/bridge/README.md), [diagnósticos criativos e experimentos](examples/diagnostics/README.md), [hashing LGPD sem PII](examples/privacy/README.md), [QA de catálogo DPA](examples/catalog/README.md), linter e auditoria. As [referências de mídia paga](references/benchmarks.md) descrevem os estudos por amostra e recorte. As credenciais ficam no conector. Use nos scripts locais apenas os dados necessários da conta aprovada, sem informações pessoais.

## Cenários de ponta a ponta

Dois fluxos concretos, da entrevista e pré-checagem até a conciliação de ROI após o lançamento:

| Etapa | E-commerce (checkout no site) | WhatsApp (conversa → lead qualificado → venda) |
|---|---|---|
| Entrevista e margem | Define margem de contribuição, mix de pagamento (Pix/cartão), base tributária (`unit_economics.py`), CPA-alvo e janela de maturação (lag). | Confirma responsável pelo atendimento, SLA de resposta (<24h), critério de qualificação, custo de templates de follow-up e onde as vendas são registradas. |
| Rastreamento e evidências | Gera parâmetros dinâmicos (`utm.py --parameters-only`), checa redirecionamentos (`landing_check.py`) e valida `Purchase` (Pixel + CAPI, deduplicação, valor/moeda e `payment_confirmed_trigger`). | Verifica número do WhatsApp vinculado à Página, teste de conversa, acompanhamento, chave de junção no CRM e (na Cloud API) captura de `ctwa_clid` no 1º webhook + templates para 24h–72h. |
| Plano e pré-checagem | Compila o brief (`plan_builder.py`) e valida orçamento total em CBO (`hard_total: true`), `degrees_of_freedom_spec` granular e mídia `feed`/`reels` com `preflight.py --live` ([ecommerce-plan.json](examples/launch/ecommerce-plan.json)). | Compila o brief (`plan_builder.py`) e valida orçamento diário em ABO (com checagem de pico +75%), `degrees_of_freedom_spec` granular e mídia `9:16` em `stories` com `preflight.py --live` ([whatsapp-plan.json](examples/launch/whatsapp-plan.json)). |
| Rascunhos e ativação | Cria objetos pausados com `run_journal.py`, adapta a leitura bruta (`snapshot_adapter.py`) e confere prévias/configurações (`draft_diff.py`, [examples/launch/](examples/launch/README.md)), confirmando `effective_status == "ACTIVE"` só após aprovação explícita. | Mesmo fluxo de rascunhos pausados, adaptação determinística, aprovação separada de ativação e snapshots pré-edição para rollback no `run_journal.py` ([planejamento e lançamento](references/plan-and-launch.md)). |
| ROI pós-lançamento e pacing | Normaliza CSVs do Meta e do checkout (`meta_export_bridge.py` / `normalize_csv.py`), acompanha pacing (`budget_pacing.py`) e compara CPA/ROAS (`roi.py`, [examples/roi/](examples/roi/), [ponte CSV](examples/roi/bridge/README.md)). | Normaliza CSVs do Meta e do CRM (`meta_export_bridge.py` / `normalize_csv.py`) e gera relatórios separados no `roi.py` para custo por conversa, por lead qualificado e por venda ([examples/roi/whatsapp/](examples/roi/whatsapp/README.md)). |

## Escopo

Projeto independente. Confira requisitos, ferramentas disponíveis e permissões da conta quando usar com Meta. Os validadores locais apontam problemas observáveis. A plataforma conduz a revisão dos anúncios. Os testes offline usam dados fictícios e snapshots simulados de contas.

## Créditos

Baseado em ideias de:
- [Digitizers/meta-ads-mcp](https://github.com/Digitizers/meta-ads-mcp) (MIT-0)
- [claude-ads](https://github.com/Hainrixz/claude-ads) (MIT)
- [latent-spaces/brag](https://github.com/latent-spaces/brag) (MIT)
- a técnica [grilling](https://github.com/mattpocock/skills) do Matt Pocock
- o checklist ["Como vencer no Meta Ads"](https://x.com/Lonamkt_/status/2130069777452290297) de @Lonamkt_, reescrito com crédito no [playbook de campo](references/field-playbook.md)
- e outros projetos.

Veja [LICENSES.md](LICENSES.md).

## Licença

[MIT](LICENSE)
