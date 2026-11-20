#!/usr/bin/env python3
"""Heuristic Meta ad-policy linter for ad copy (English + Portuguese, incl. BR 2026 rules). Stdlib only.

  policy_lint.py --text "Are you overweight? Guaranteed results!"
  policy_lint.py --file copy.txt          (one ad per blank-line-separated block)
  cat copy.txt | policy_lint.py
  policy_lint.py --selftest

Exit code 1 if any HIGH finding. Heuristic: a clean run is not policy approval.
"""
import argparse
import re
import sys

from _cli import SCHEMA_VERSION, configure_stdout, emit_json

# (severity, rule, regex, fix hint)
RULES = [
    ("HIGH", "personal-attribute",
     r"\b(are|r) you\b[^.?!\n]{0,40}\b(fat|overweight|obese|depress\w*|anxious|anxiety|diabet\w*|in debt|broke|poor|"
     r"single|divorced|gay|lesbian|christian|muslim|jewish|old|bald|sick|pregnant|unemployed|addict\w*|insomnia)\b",
     "Don't assert/imply the viewer's personal attributes; talk about the product or situation."),
    ("HIGH", "personal-attribute",
     r"\bvoc[eê]\s+(est[aá]|t[aá]|[eé]|anda|sofre|tem|vive|se sente)\b[^.?!\n]{0,40}\b(gord\w*|acima do peso|obes\w*|"
     r"deprimid\w*|ansios\w*|ansiedade|diab[eé]t\w*|endividad\w*|d[ií]vidas?|quebrad\w*|pobre|solteir\w*|divorciad\w*|"
     r"careca|calv[ií]cie|calv\w*|doente|gr[aá]vida|desempregad\w*|viciad\w*|ins[oô]nia|nome\s+sujo|negativad[oa]\w*|serasa|spc)\b",
     "Don't assert/imply the viewer's personal attributes; talk about the product or situation."),
    ("HIGH", "personal-attribute",
     r"\b(tired of your|cansad[oa] d[aoe]s? sua?s?|cansad[oa] do)\s+"
     r"(belly|weight|fat|wrinkles|barriga|peso|gordura|rugas|celulite|d[ií]vidas?|ins[oô]nia|calv[ií]cie|nome\s+sujo)\b",
     "Rephrase without targeting the viewer's body/finances."),
    ("HIGH", "personal-attribute",
     r"\b(sofre\s+(?:de|com)\s+(?:ins[oô]nia|calv[ií]cie|ansiedade|depress[aã]o|diabetes)|"
     r"est[aá]\s+com\s+(?:o\s+)?nome\s+sujo|negativad[oa]\s+no\s+(?:serasa|spc))\b",
     "Don't assert/imply the viewer's health or credit condition; focus on the product or service."),
    ("HIGH", "guaranteed-results",
     r"\b(guarantee[ds]?|garantid[oa]s?|100% (effective|eficaz|garantido)|cures?|cura (definitiva|garantida)|"
     r"risk[- ]free returns?|lucro garantido|renda garantida)\b",
     "Remove guaranteed/absolute outcome claims (a money-back guarantee on the product is fine; say it precisely)."),
    ("HIGH", "weight-loss-claim",
     r"\b(lose|perca|perder|emagre\w*|elimin\w*)\b[^.\n]{0,20}\b\d+\s?(kg|lbs?|quilos|pounds)\b",
     "Specific weight-loss claims are restricted; remove numbers/timeframes."),
    ("HIGH", "health-claim-br",
     r"\b(trata\s+(?:e\s+previne|doen[cç]as?|diabetes|hipertens[aã]o|ansiedade|depress[aã]o|artrite|artrose|dor\s+cr[oô]nica)|"
     r"previne\s+doen[cç]as?|seca\s+barriga|queima\s+gordura\s+localizada|derrete\s+gordura|"
     r"emagrecimento\s+milagroso|aprovado\s+pela\s+anvisa)\b",
     "Therapeutic/miracle health or misleading ANVISA claims violate ANVISA RDC 243/2018 and Meta Health & Wellness policy."),
    ("HIGH", "before-after",
     r"\b(before\s*(and|&|/)\s*after|antes\s*(e|&|/)\s*depois)\b",
     "Before/after imagery/claims are banned for weight loss & anti-aging; avoid generally."),
    ("HIGH", "get-rich",
     r"\b(get rich|fique rico|dinheiro f[aá]cil|easy money|passive income guaranteed|turn \$?\d+ into|"
     r"transforme r?\$?\s?\d+ em|"
     r"ganhe\s+r\$\s*[\d.,]+\s+por\s+(?:dia|semana|m[eê]s)|"
     r"fature\s+(?:r\$\s*)?[\d.,]+\s*(?:k|mil)?\s+(?:no\s+autom[aá]tico|por\s+(?:dia|semana|m[eê]s)|sem\s+sair\s+de\s+casa)|"
     r"renda\s+no\s+autom[aá]tico)\b",
     "Unrealistic income/investment promises are prohibited."),
    ("MEDIUM", "fake-urgency",
     r"\b(only \d+ left|últimas? \d+ unidades|s[oó] hoje|today only|last chance|última chance|expires in \d+ ?(min|minutes|minutos))\b",
     "Only use urgency/scarcity if literally true; keep proof."),
    ("MEDIUM", "fake-ui",
     r"(\bclick (the )?play\b|\bclique no play\b|▶️|\byou have \d+ new (messages?|notifications?)\b|"
     r"\bvoc[eê] tem \d+ (novas? )?mensage)",
     "Fake buttons/notifications are deceptive."),
    ("MEDIUM", "platform-brand",
     r"\b(facebook|instagram|meta|whatsapp)\s+(approved|official|recommends|aprovad\w*|oficial|recomenda)\b",
     "Don't imply Meta endorsement."),
    ("MEDIUM", "restricted-category",
     r"\b(loan|empr[eé]stimo|cr[eé]dito|credit card|cart[aã]o de cr[eé]dito|crypto\w*|cripto\w*|bitcoin|"
     r"supplement\w*|suplement\w*|vaga de emprego|job opening|hiring|aluguel|im[oó]vel|mortgage)\b",
     "Possible restricted/special category: check policy + special_ad_categories."),
    ("LOW", "sensational",
     r"(!{2,}|(?:\b[A-ZÀ-Ú]{4,}\b(?:\s+\b[A-ZÀ-Ú]{1,3}\b)*\s+){2,}\b[A-ZÀ-Ú]{4,}\b)",
     "Tone down caps/exclamations."),
    ("LOW", "generic-language",
     r"\b(streamline your workflow|game[- ]changer|revolutionary|revolucion[aá]ri\w*|next[- ]level|best in class|"
     r"o melhor do mercado|solução completa)\b",
     "Generic marketing language; be specific (number, result, demo)."),
]
COMPILED = [(s, n, re.compile(r, re.IGNORECASE if n != "sensational" else 0), h) for s, n, r, h in RULES]

COMMERCIAL_GUARANTEE = re.compile(
    r"\b(?:money[- ]back\s+guarantee[ds]?|guarantee[ds]?\s+(?:refund|money[- ]back)|refund\s+guarantee[ds]?|"
    r"satisfaction\s+guaranteed\s+or\s+(?:your\s+)?money[- ]?back|"
    r"satisfa[cç][aã]o\s+garantid[oa]\s+ou\s+(?:o\s+)?(?:seu\s+)?(?:dinheiro\s+de\s+volta|reembolso|estorno)|"
    r"(?:reembolso|estorno)\s+garantid[oa]s?|garantia\s+de\s+(?:reembolso|estorno))\b",
    re.I,
)

GAMBLING_TERM = re.compile(
    r"\b(bets?\b|betting|cassino|casino|tigrinho|fortune\s*tiger|aposta[rs]?\b|"
    r"casa\s+de\s+apostas?|odd[s]?\b|banca\s+(?:de\s+)?apostas?|dobrar\s+a\s+banca|"
    r"green\s+(?:todo\s+dia|garantido|certo|di[aá]rio)|sinal\s+de\s+green)\b",
    re.I,
)
GAMBLING_GAIN_PROMISE = re.compile(
    r"\b(lucro|ganhe|renda\s+extra|dobrar|fature|dinheiro\s+f[aá]cil|garantid[oa]|todo\s+dia|certo|sem\s+perder)\b",
    re.I,
)
SPA_MF_WARNING = re.compile(
    r"minist[eé]rio\s+da\s+fazenda\s+adverte\s*:\s*"
    r"(?:apostar\s+pode\s+causar\s+depend[eê]ncia|"
    r"apostar\s+faz\s+voc[eê]\s+perder\s+dinheiro|"
    r"aposta\s+n[aã]o\s+[eé]\s+investimento)",
    re.I,
)

LENGTH_LIMITS = {
    "primary": 125,
    "headline": 40,
    "description": 30,
}
LABELED_FIELD_RE = re.compile(
    r"^\s*(primary|texto\s+principal|headline|t[ií]tulo|description|descri[cç][aã]o)\s*:\s*(.+)$",
    re.I,
)


def check_lengths(text):
    """Check Meta recommended above-the-fold copy lengths (primary 125 / headline 40 / description 30)."""
    findings = []
    labeled = False
    for line in text.splitlines():
        match = LABELED_FIELD_RE.match(line)
        if not match:
            continue
        labeled = True
        raw_label = match.group(1).strip().lower()
        value = match.group(2).strip()
        if raw_label in ("primary", "texto principal"):
            field = "primary"
        elif raw_label in ("headline", "título", "titulo"):
            field = "headline"
        else:
            field = "description"
        limit = LENGTH_LIMITS[field]
        if len(value) > limit:
            findings.append({
                "severity": "LOW",
                "rule": f"length-{field}",
                "match": f"{field} ({len(value)} chars > {limit})",
                "hint": f"Keep {field} <= {limit} characters to avoid truncation above the fold.",
            })
    if not labeled:
        compact = " ".join(text.split())
        if len(compact) > LENGTH_LIMITS["primary"]:
            findings.append({
                "severity": "LOW",
                "rule": "length-primary",
                "match": f"primary ({len(compact)} chars > {LENGTH_LIMITS['primary']})",
                "hint": "Keep primary copy <= 125 characters above the fold (or label Primary:/Headline:/Description:).",
            })
    return findings


def lint(text, *, check_length=False):
    found = []
    return_terms = list(COMMERCIAL_GUARANTEE.finditer(text))
    for sev, name, rx, hint in COMPILED:
        for m in rx.finditer(text):
            if name == "guaranteed-results" and any(term.start() <= m.start() and m.end() <= term.end()
                                                    for term in return_terms):
                continue
            found.append({"severity": sev, "rule": name, "match": m.group(0).strip(), "hint": hint})

    gambling_matches = list(GAMBLING_TERM.finditer(text))
    if gambling_matches:
        has_gain = bool(GAMBLING_GAIN_PROMISE.search(text))
        has_warning = bool(SPA_MF_WARNING.search(text))
        sample_match = gambling_matches[0].group(0).strip()
        if has_gain:
            found.append({
                "severity": "HIGH",
                "rule": "gambling-br",
                "match": sample_match,
                "hint": "Betting/iGaming gain or income promises violate CONAR Anexo X, Portaria SPA/MF 1.964/2026 and Meta policy.",
            })
        elif not has_warning:
            found.append({
                "severity": "HIGH",
                "rule": "gambling-br",
                "match": sample_match,
                "hint": (
                    "Brazilian betting ads require active SPA/MF authorization (.bet.br), Meta written permission, "
                    "18+ targeting, and a mandatory SPA/MF 1.964/2026 warning (>=10% horizontal area)."
                ),
            })
        else:
            found.append({
                "severity": "MEDIUM",
                "rule": "restricted-category",
                "match": sample_match,
                "hint": "Verify active SPA/MF license, Meta Online Gambling permission, 18+ targeting and >=10% horizontal warning layout.",
            })

    for term in return_terms:
        found.append({"severity": "MEDIUM", "rule": "commercial-guarantee", "match": term.group(0),
                      "hint": "Verify the advertised refund terms and publish the same conditions on the destination."})
    if check_length:
        found.extend(check_lengths(text))
    return found


def selftest():
    bad = [
        ("Are you overweight? Try this.", "personal-attribute"),
        ("Você está endividado? Fale com a gente", "personal-attribute"),
        ("Cansado da sua barriga?", "personal-attribute"),
        ("Você tem insônia? Conheça o método.", "personal-attribute"),
        ("Está com o nome sujo no Serasa?", "personal-attribute"),
        ("Resultado garantido em 7 dias", "guaranteed-results"),
        ("Perca 10kg em um mês", "weight-loss-claim"),
        ("Suplemento que seca barriga e trata diabetes", "health-claim-br"),
        ("Veja o antes e depois", "before-after"),
        ("Ganhe R$ 5.000 por mês no automático", "get-rich"),
        ("Dobre sua banca nas apostas esportivas todo dia", "gambling-br"),
        ("Aposte na melhor casa de apostas com odds altas", "gambling-br"),
        ("Últimas 3 unidades!", "fake-urgency"),
        ("Empréstimo rápido", "restricted-category"),
        ("O MELHOR PRODUTO DO BRASIL", "sensational"),
        ("This is a game-changer", "generic-language"),
    ]
    for text, rule in bad:
        rules = {f["rule"] for f in lint(text)}
        assert rule in rules, (text, rules)
    clean = "Cupom de 20% no app hoje. Veja como funciona em 15 segundos."
    assert not [f for f in lint(clean) if f["severity"] == "HIGH"], lint(clean)
    assert {f["rule"] for f in lint("Reembolso garantido em 7 dias.")} == {"commercial-guarantee"}
    sat = lint("Satisfação garantida ou seu dinheiro de volta em 7 dias.")
    assert not [f for f in sat if f["severity"] == "HIGH"], sat
    assert {f["rule"] for f in sat} == {"commercial-guarantee"}
    assert any(f["severity"] == "HIGH" for f in lint("Reembolso garantido. Resultado garantido em 7 dias."))
    bet_warned = lint("Apostas esportivas 18+. Ministério da Fazenda adverte: Aposta não é investimento.")
    assert not [f for f in bet_warned if f["severity"] == "HIGH"], bet_warned
    print("policy_lint.py selftest OK")


def main(argv=None):
    configure_stdout()
    if argv is None and "--selftest" in sys.argv:
        return selftest()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--text")
    p.add_argument("--file")
    p.add_argument("--check-lengths", action="store_true",
                   help="Check recommended above-the-fold copy lengths (primary 125 / headline 40 / description 30)")
    p.add_argument("--format", choices=("text", "json"), default="text")
    a = p.parse_args(argv)
    if a.selftest:
        return selftest()
    if a.text is not None:
        raw = a.text
    elif a.file:
        with open(a.file, encoding="utf-8-sig") as handle:
            raw = handle.read()
    else:
        raw = sys.stdin.read()
    blocks = [b.strip() for b in re.split(r"\r?\n\s*\r?\n", raw) if b.strip()]
    worst = False
    ads_report = []
    for i, block in enumerate(blocks, 1):
        found = lint(block, check_length=a.check_lengths)
        has_high = any(f["severity"] == "HIGH" for f in found)
        worst |= has_high
        ads_report.append({"ad": i, "high_severity": has_high, "findings": found})

    if a.format == "json":
        print(emit_json({
            "schema_version": SCHEMA_VERSION,
            "has_high_findings": worst,
            "ads": ads_report,
            "note": "Heuristic only; final check is Meta review / Advertising Standards.",
        }))
    else:
        for item in ads_report:
            found = item["findings"]
            print(f"## Ad {item['ad']}: {'OK' if not found else str(len(found)) + ' finding(s)'}")
            for f in found:
                print(f"- [{f['severity']}] {f['rule']}: \"{f['match']}\" -> {f['hint']}")
        print("\nHeuristic only; final check is Meta review / Advertising Standards.")
    sys.exit(1 if worst else 0)


if __name__ == "__main__":
    main()
