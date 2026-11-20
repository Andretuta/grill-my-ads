#!/usr/bin/env python3
"""Preset bridge and CSV inspector wrapping normalize_csv.py for Meta Ads and BR checkouts/CRMs."""

import argparse
from collections import defaultdict
import csv
from decimal import Decimal, DecimalException
import json
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import parse_qsl, urlsplit

from _cli import (
    SCHEMA_VERSION,
    check_attribution_window,
    configure_stdout,
    emit_json,
    local_date_with_warning,
    parse_iso_date,
    parse_iso_datetime,
)
from budget import currency_code, integer
import normalize_csv

PRESETS = {
    "meta-ads-ptbr": {
        "kind": "meta",
        "source_label": "Meta Ads PT-BR export",
        "default_currency": "BRL",
        "default_timezone": "America/Sao_Paulo",
        "aliases": {
            "account_id": ["ID da conta", "Identificação da conta", "ID da conta de anúncios", "Conta"],
            "ad_id": ["ID do anúncio", "Identificação do anúncio", "ID do anuncio"],
            "ad_name": ["Nome do anúncio", "Nome do anuncio", "Anúncio"],
            "spend": ["Valor usado (BRL)", "Valor usado", "Quantia gasta (BRL)", "Quantia gasta", "Gasto"],
            "meta_results": [
                "Resultados", "Compras", "Compras no site", "Conversas por mensagem iniciadas",
                "Conversas iniciadas", "Cadastros", "Leads",
            ],
            "currency": ["Moeda"],
            "row_start": ["Início dos relatórios", "Dia"],
            "row_end": ["Término dos relatórios", "Dia"],
        },
    },
    "meta-ads-en": {
        "kind": "meta",
        "source_label": "Meta Ads EN export",
        "default_currency": "USD",
        "default_timezone": "UTC",
        "aliases": {
            "account_id": ["Account ID", "Ad Account ID", "Account id"],
            "ad_id": ["Ad ID", "Ad id"],
            "ad_name": ["Ad name", "Ad Name"],
            "spend": ["Amount spent (USD)", "Amount spent (BRL)", "Amount spent"],
            "meta_results": [
                "Results", "Purchases", "Website purchases", "Messaging conversations started", "Leads",
            ],
            "currency": ["Currency"],
            "row_start": ["Reporting starts", "Day"],
            "row_end": ["Reporting ends", "Day"],
        },
    },
    "hotmart": {
        "kind": "biz",
        "source_label": "Hotmart export",
        "default_currency": "BRL",
        "default_timezone": "America/Sao_Paulo",
        "default_event": "purchase",
        "paid_statuses": {"aprovado", "aprovada", "completo", "completa", "approved", "complete", "completed"},
        "aliases": {
            "account_id": ["account_id", "ID da conta"],
            "ad_id": [
                "meta_ad_id", "Código SRC", "Origem de Checkout (SRC)", "SRC", "src",
                "Código SCK", "Origem (SCK)", "SCK", "sck", "Parâmetro XCOD", "xcod", "XCOD",
            ],
            "status": ["Status da Transação", "Status da transação", "Status"],
            "revenue": [
                "Valor de Compra", "Valor de compra", "Preço do Produto", "Preço Total",
                "Valor Líquido", "Faturamento", "Valor",
            ],
            "results": ["Quantidade", "Vendas", "results"],
        },
    },
    "kiwify": {
        "kind": "biz",
        "source_label": "Kiwify export",
        "default_currency": "BRL",
        "default_timezone": "America/Sao_Paulo",
        "default_event": "purchase",
        "paid_statuses": {"paid", "pago", "paga", "aprovado", "aprovada", "approved"},
        "aliases": {
            "account_id": ["account_id", "ID da conta"],
            "ad_id": ["meta_ad_id", "Tracking src", "src", "sck", "xcod", "UTM Content", "utm_content"],
            "status": ["Status", "Status do pagamento"],
            "revenue": ["Valor total", "Valor líquido", "Valor da venda", "Valor", "Total"],
            "results": ["Vendas", "results"],
        },
    },
    "eduzz": {
        "kind": "biz",
        "source_label": "Eduzz export",
        "default_currency": "BRL",
        "default_timezone": "America/Sao_Paulo",
        "default_event": "purchase",
        "paid_statuses": {"paga", "pago", "finalizada", "paid", "aprovada"},
        "aliases": {
            "account_id": ["account_id", "ID da conta"],
            "ad_id": ["meta_ad_id", "UTM Content", "utm_content", "Tracker", "src", "sck", "xcod"],
            "status": ["Status", "Status da Fatura"],
            "revenue": ["Valor da Venda", "Valor de Venda", "Valor Líquido", "Valor"],
            "results": ["Vendas", "results"],
        },
    },
    "shopify": {
        "kind": "biz",
        "source_label": "Shopify export",
        "default_currency": "BRL",
        "default_timezone": "America/Sao_Paulo",
        "default_event": "purchase",
        "paid_statuses": {"paid", "partially_refunded", "pago"},
        "aliases": {
            "account_id": ["account_id", "Account ID"],
            "ad_id": ["meta_ad_id", "Landing site", "Referring site", "UTM content", "utm_content", "Note Attributes"],
            "status": ["Financial Status", "Payment status", "Status"],
            "revenue": ["Total", "Subtotal", "Net sales", "Total sales"],
            "results": ["Orders", "results"],
        },
    },
    "nuvemshop": {
        "kind": "biz",
        "source_label": "Nuvemshop export",
        "default_currency": "BRL",
        "default_timezone": "America/Sao_Paulo",
        "default_event": "purchase",
        "paid_statuses": {"confirmado", "pago", "paga", "paid"},
        "aliases": {
            "account_id": ["account_id", "ID da conta"],
            "ad_id": ["meta_ad_id", "URL de entrada", "Origem", "utm_content", "UTM Content"],
            "status": ["Status do pagamento", "Estado do pagamento", "Status"],
            "revenue": ["Total", "Subtotal", "Valor total"],
            "results": ["Pedidos", "results"],
        },
    },
    "rdstation": {
        "kind": "biz",
        "source_label": "RD Station export",
        "default_currency": "BRL",
        "default_timezone": "America/Sao_Paulo",
        "default_event": "lead",
        "paid_statuses": None,
        "aliases": {
            "account_id": ["account_id", "ID da conta"],
            "ad_id": ["cf_meta_ad_id", "meta_ad_id", "utm_content", "UTM Content", "Origem", "Última conversão"],
            "status": ["Estágio", "Etapa", "Status", "Estágio no funil"],
            "revenue": ["Valor", "Valor do negócio", "Receita"],
            "results": ["Leads", "Conversões", "results"],
        },
    },
    "kommo": {
        "kind": "biz",
        "source_label": "Kommo CRM export",
        "default_currency": "BRL",
        "default_timezone": "America/Sao_Paulo",
        "default_event": "whatsapp_sale",
        "paid_statuses": None,
        "aliases": {
            "account_id": ["account_id", "ID da conta"],
            "ad_id": ["meta_ad_id", "ID do anúncio", "ctwa_ad_id", "UTM Content", "utm_content", "Fonte", "src"],
            "status": ["Etapa do funil", "Etapa do lead", "Status", "Pipeline Stage"],
            "revenue": ["Venda", "Valor", "Orçamento", "Sale", "Price"],
            "results": ["Vendas", "Leads", "results"],
        },
    },
}

KEYED_AD_ID_RE = re.compile(r"(?:meta_ad_id|ad_id|adid|ad)\s*[:=_-]\s*([0-9]{3,40})(?:\b|[^0-9]|$)", re.IGNORECASE)
DIGIT_TOKEN_RE = re.compile(r"^[0-9]{3,40}$")
NUMERIC_COMMA_DEC_RE = re.compile(r"(?:^|\D)[0-9]{1,3}(?:\.[0-9]{3})*,[0-9]{1,2}$|^[0-9]+,[0-9]{1,2}$")
NUMERIC_DOT_DEC_RE = re.compile(r"(?:^|\D)[0-9]{1,3}(?:,[0-9]{3})*\.[0-9]{1,2}$|^[0-9]+\.[0-9]{1,2}$")
CURRENCY_DETECT_RE = re.compile(r"(?:R\$|US\$|\$|€|£|\bBRL\b|\bUSD\b|\bEUR\b)", re.IGNORECASE)


def _match_header(headers, candidates):
    exact = {h: h for h in headers}
    lowered = {h.strip().lower(): h for h in headers}
    for alias in candidates:
        if alias in exact:
            return exact[alias]
        low = alias.strip().lower()
        if low in lowered:
            return lowered[low]
    return None


def detect_delimiter(text_lines):
    """Detect the cleanest delimiter among ',', ';', and '\\t'."""
    sample = "\n".join(text_lines[:25])
    best = None
    best_score = (-1, -1)
    for delim in (",", ";", "\t"):
        try:
            rows = list(csv.reader(sample.splitlines(), delimiter=delim))
        except csv.Error:
            continue
        nonempty = [row for row in rows if any(cell.strip() for cell in row)]
        if not nonempty:
            continue
        header_len = len(nonempty[0])
        if header_len < 2:
            continue
        consistent = sum(1 for row in nonempty[1:] if len(row) == header_len)
        score = (consistent, header_len)
        if score > best_score:
            best_score = score
            best = delim
    if best is None:
        raise ValueError("Could not detect delimiter (expected ',', ';', or tab)")
    return best


def detect_decimal(rows, delimiter):
    comma_hits = dot_hits = 0
    for row in rows[:100]:
        for value in row.values():
            cleaned = normalize_csv.strip_currency_symbols(value or "")
            if not cleaned or cleaned in normalize_csv.DASH_PLACEHOLDERS:
                continue
            if NUMERIC_COMMA_DEC_RE.search(cleaned):
                comma_hits += 1
            elif NUMERIC_DOT_DEC_RE.search(cleaned):
                dot_hits += 1
    if comma_hits > dot_hits:
        return ","
    if dot_hits > comma_hits:
        return "."
    return "," if delimiter == ";" else "."


def extract_ad_id(raw_value, *, ad_id_regex=None, ad_id_delimiter=None, ad_id_index=None):
    """Extract a digit ad_id from raw ID, URL query, or Hotmart/Kiwify src/sck/xcod strings."""
    text = str(raw_value or "").strip()
    if not text:
        return None
    if normalize_csv.is_scientific_id(text):
        raise ValueError(
            f"ad_id value {text!r} appears corrupted by Excel scientific notation; "
            "re-export without saving in Excel or format the column as Text."
        )
    if re.fullmatch(r"[0-9]+", text):
        return text
    if ad_id_regex:
        match = re.search(ad_id_regex, text)
        if not match:
            return None
        candidate = match.group(1) if match.lastindex else match.group(0)
        candidate = candidate.strip()
        if normalize_csv.is_scientific_id(candidate):
            raise ValueError(
                f"ad_id value {candidate!r} appears corrupted by Excel scientific notation; "
                "re-export without saving in Excel or format the column as Text."
            )
        return candidate if re.fullmatch(r"[0-9]+", candidate) else None
    if ad_id_delimiter is not None:
        parts = [part.strip() for part in text.split(ad_id_delimiter)]
        idx = -1 if ad_id_index is None else ad_id_index
        if -len(parts) <= idx < len(parts):
            token = parts[idx]
            if normalize_csv.is_scientific_id(token):
                raise ValueError(
                    f"ad_id value {token!r} appears corrupted by Excel scientific notation; "
                    "re-export without saving in Excel or format the column as Text."
                )
            if re.fullmatch(r"[0-9]+", token):
                return token
            keyed = KEYED_AD_ID_RE.search(token)
            if keyed:
                return keyed.group(1)
        return None

    # URL query extraction (e.g. Shopify Landing site / Nuvemshop URL de entrada)
    if "://" in text or "?" in text or "meta_ad_id=" in text.lower():
        query_str = urlsplit(text).query if ("://" in text or "?" in text) else text
        for key, val in parse_qsl(query_str, keep_blank_values=True):
            if key.strip().lower() in ("meta_ad_id", "ad_id", "ctwa_ad_id"):
                val_clean = val.strip()
                if normalize_csv.is_scientific_id(val_clean):
                    raise ValueError(
                        f"ad_id value {val_clean!r} appears corrupted by Excel scientific notation; "
                        "re-export without saving in Excel or format the column as Text."
                    )
                if re.fullmatch(r"[0-9]+", val_clean):
                    return val_clean

    # Keyed token inside src / sck / xcod (e.g. meta|camp1|ad_00101 or fb_meta_ad_id=00101)
    keyed = KEYED_AD_ID_RE.search(text)
    if keyed:
        return keyed.group(1)

    # Delimited src/sck/xcod fallback (e.g. fb|camp1|00101 or meta/adset/120215000111)
    for sep in ("|", "/", ":", ";"):
        if sep in text:
            tokens = [part.strip() for part in text.split(sep) if part.strip()]
            for token in reversed(tokens):
                if normalize_csv.is_scientific_id(token):
                    raise ValueError(
                        f"ad_id value {token!r} appears corrupted by Excel scientific notation; "
                        "re-export without saving in Excel or format the column as Text."
                    )
                if DIGIT_TOKEN_RE.fullmatch(token):
                    return token
    return None


def inspect_csv(path):
    """Inspect a raw CSV/TSV export and generate a reviewable mapping skeleton."""
    file_path = Path(path)
    raw_bytes = file_path.read_bytes()
    has_bom = raw_bytes.startswith(b"\xef\xbb\xbf")
    encoding = "utf-8-sig" if has_bom else "utf-8"
    text = raw_bytes.decode(encoding)
    lines = text.splitlines()
    if not lines:
        raise ValueError("CSV file is empty")

    delimiter = detect_delimiter(lines)
    reader = csv.DictReader(lines, delimiter=delimiter)
    headers = reader.fieldnames or []
    rows = []
    for row in reader:
        rows.append((reader.line_num, row))
    dict_rows = [row for _, row in rows]
    decimal = detect_decimal(dict_rows, delimiter)

    currency_symbols = set()
    dash_lines = []
    scientific_id_lines = []
    rollup_lines = []

    best_preset = None
    best_preset_hits = 0
    for preset_name, spec in PRESETS.items():
        hits = sum(1 for aliases in spec["aliases"].values() if _match_header(headers, aliases))
        if hits > best_preset_hits:
            best_preset_hits = hits
            best_preset = preset_name if hits >= 2 else None

    id_headers = [
        h for h in headers
        if any(tok in h.lower() for tok in ("id", "src", "sck", "xcod", "conta", "account", "anúncio", "anuncio"))
    ]

    for line_num, row in rows:
        row_has_dash = False
        for header_name, cell in row.items():
            val = (cell or "").strip()
            if not val:
                continue
            if val in normalize_csv.DASH_PLACEHOLDERS:
                row_has_dash = True
            for sym in CURRENCY_DETECT_RE.findall(val):
                currency_symbols.add(sym)
            if header_name in id_headers and normalize_csv.is_scientific_id(val):
                scientific_id_lines.append({"line": line_num, "column": header_name, "value": val})
        if row_has_dash:
            dash_lines.append(line_num)

        # Rollup detection for Meta-style exports
        ad_id_col = _match_header(headers, ["ID do anúncio", "Ad ID", "Identificação do anúncio", "ad_id"])
        ad_name_col = _match_header(headers, ["Nome do anúncio", "Ad name", "Ad Name", "ad_name"])
        if ad_id_col and not (row.get(ad_id_col) or "").strip():
            name_val = (row.get(ad_name_col) or "").strip().lower() if ad_name_col else ""
            if not name_val or name_val in normalize_csv.ROLLUP_LABELS:
                rollup_lines.append(line_num)

    # Build reviewable map.json skeleton
    suggested_kind = PRESETS[best_preset]["kind"] if best_preset else "meta"
    suggested_columns = {}
    if best_preset:
        spec = PRESETS[best_preset]
        for field_name, aliases in spec["aliases"].items():
            if field_name in normalize_csv.FIELDS[suggested_kind]:
                matched = _match_header(headers, aliases)
                if matched and matched not in suggested_columns.values():
                    suggested_columns[field_name] = matched

    suggested_map = {
        "delimiter": delimiter,
        "decimal": decimal,
        "columns": suggested_columns,
        "constants": {
            "source": PRESETS[best_preset]["source_label"] if best_preset else "CSV export",
            "currency": PRESETS[best_preset]["default_currency"] if best_preset else "BRL",
            "period_start": "YYYY-MM-DD",
            "period_end": "YYYY-MM-DD",
            "timezone": PRESETS[best_preset]["default_timezone"] if best_preset else "America/Sao_Paulo",
            "event": PRESETS[best_preset].get("default_event", "purchase") if best_preset else "purchase",
            "attribution_window": "7d_click",
            "extracted_at": "YYYY-MM-DDTHH:MM:SS-03:00",
            "granularity": "summary",
            **({"spend_basis": "media_exclusive"} if suggested_kind == "meta" else {}),
        },
    }

    warnings = []
    if scientific_id_lines:
        warnings.append(
            f"Detected {len(scientific_id_lines)} Excel scientific-notation ID(s) "
            f"(lines {[item['line'] for item in scientific_id_lines]}). "
            "Re-export directly without opening/saving in Excel or format ID columns as Text."
        )
    if rollup_lines:
        warnings.append(
            f"Detected {len(rollup_lines)} potential Meta summary/rollup row(s) (lines {rollup_lines}); "
            "pass --skip-rollup-rows to skip and log them in diagnostics."
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "file": str(file_path),
        "encoding": encoding,
        "has_bom": has_bom,
        "delimiter": delimiter,
        "decimal": decimal,
        "row_count": len(rows),
        "headers": headers,
        "detected_currency_symbols": sorted(currency_symbols),
        "dash_placeholder_lines": dash_lines,
        "rollup_lines": rollup_lines,
        "scientific_id_lines": scientific_id_lines,
        "suggested_preset": best_preset,
        "suggested_kind": suggested_kind,
        "suggested_map": suggested_map,
        "warnings": warnings,
    }


def _resolve_constants(spec, args, headers):
    constants = {
        "source": args.source or spec["source_label"],
        "currency": args.currency or spec["default_currency"],
        "period_start": args.period_start,
        "period_end": args.period_end,
        "timezone": args.timezone or spec["default_timezone"],
        "event": args.event or spec.get("default_event", "purchase"),
        "attribution_window": args.attribution_window or "7d_click",
        "extracted_at": args.extracted_at,
        "granularity": args.granularity or "summary",
    }
    if spec["kind"] == "meta":
        constants["spend_basis"] = args.spend_basis or "media_exclusive"
    # Validate required date/timestamp constants early with clear errors
    missing = [k for k in ("period_start", "period_end", "extracted_at") if not constants.get(k)]
    if missing:
        raise ValueError(f"Missing required report metadata flag(s): {', '.join('--' + m.replace('_', '-') for m in missing)}")
    currency_code(constants["currency"])
    parse_iso_date(constants["period_start"], "period_start")
    parse_iso_date(constants["period_end"], "period_end")
    parse_iso_datetime(constants["extracted_at"])
    return constants


def normalize_with_preset(input_path, preset_name, args):
    """Normalize a raw CSV/TSV export using a built-in preset, returning (rows, diagnostics, kind)."""
    spec = PRESETS[preset_name]
    kind = spec["kind"]
    raw_path = Path(input_path)
    raw_text = raw_path.read_text(encoding="utf-8-sig")
    lines = raw_text.splitlines()
    if not lines:
        raise ValueError("CSV file is empty")

    delimiter = args.delimiter or detect_delimiter(lines)
    reader = csv.DictReader(lines, delimiter=delimiter)
    headers = reader.fieldnames or []
    sample_rows = list(reader)
    decimal = args.decimal or detect_decimal(sample_rows, delimiter)
    constants = _resolve_constants(spec, args, headers)

    if kind == "meta":
        columns = {}
        for field_name in ("account_id", "ad_id", "ad_name", "spend", "meta_results", "currency"):
            matched = _match_header(headers, spec["aliases"].get(field_name, []))
            if matched and matched not in columns.values():
                columns[field_name] = matched
        if "account_id" not in columns:
            if not args.account_id:
                raise ValueError("Source CSV has no Account ID column; provide --account-id")
            constants["account_id"] = str(args.account_id).strip()
        if "currency" in columns:
            constants.pop("currency", None)
        if constants["granularity"] == "daily":
            for f in ("row_start", "row_end"):
                matched = _match_header(headers, spec["aliases"].get(f, []))
                if matched and matched not in columns.values():
                    columns[f] = matched
        config = {
            "delimiter": delimiter,
            "decimal": decimal,
            "columns": columns,
            "constants": constants,
        }
        rows, diag = normalize_csv.normalize(
            raw_path, "meta", config, skip_rollup_rows=bool(args.skip_rollup_rows)
        )
        diag["preset"] = preset_name
        return rows, diag, "meta"

    # Business presets (Hotmart, Kiwify, Eduzz, Shopify, Nuvemshop, RD Station, Kommo)
    diagnostics = []
    tz_warnings = []

    def add_diag(line, message, *, severity="error", reason=None):
        entry = {"file": str(raw_path), "line": line, "severity": severity, "message": message}
        if reason is not None:
            entry["reason"] = reason
        diagnostics.append(entry)

    account_col = _match_header(headers, spec["aliases"].get("account_id", []))
    ad_id_cols = [h for alias in spec["aliases"].get("ad_id", [])
                  for h in ([_match_header(headers, [alias])] if _match_header(headers, [alias]) else [])]
    ad_id_cols = list(dict.fromkeys(ad_id_cols))
    status_col = _match_header(headers, spec["aliases"].get("status", []))
    revenue_col = _match_header(headers, spec["aliases"].get("revenue", []))
    results_col = _match_header(headers, spec["aliases"].get("results", []))

    default_account = (args.account_id or "").strip().removeprefix("act_")
    if default_account and not re.fullmatch(r"[0-9]+", default_account):
        raise ValueError("--account-id must be a digit string (optional act_ prefix)")

    stage_filter = args.stage.strip().lower() if args.stage else None
    paid_statuses = spec.get("paid_statuses")

    # Validate report metadata once
    _local_date, tz_warn = local_date_with_warning(constants["extracted_at"], constants["timezone"])
    if tz_warn:
        tz_warnings.append(tz_warn)
    start_d = parse_iso_date(constants["period_start"], "period_start")
    end_d = parse_iso_date(constants["period_end"], "period_end")
    if start_d > end_d:
        raise ValueError("period_start is later than period_end")
    if _local_date < start_d:
        raise ValueError("extracted_at predates period_start")

    aggregated = defaultdict(lambda: {"results": 0, "revenue": Decimal("0"), "has_revenue": False})
    unattributed = {"results": 0, "revenue": Decimal("0"), "has_revenue": False}
    rejected_lines = set()

    with raw_path.open(encoding="utf-8-sig", newline="") as handle:
        dict_reader = csv.DictReader(handle, delimiter=delimiter, strict=True)
        for raw in dict_reader:
            line = dict_reader.line_num
            if None in raw or any(v is None for v in raw.values()):
                add_diag(line, "wrong number of columns", severity="error")
                rejected_lines.add(line)
                continue

            if status_col:
                status_val = (raw.get(status_col) or "").strip()
                status_low = status_val.lower()
                if stage_filter is not None:
                    if status_low != stage_filter:
                        add_diag(line, f"skipped row outside stage {args.stage!r} (got {status_val!r})",
                                 severity="info", reason="filtered_stage")
                        continue
                elif paid_statuses is not None and status_low and status_low not in paid_statuses:
                    add_diag(line, f"skipped non-paid/non-approved row (status={status_val!r})",
                             severity="info", reason="filtered_status")
                    continue

            # Extract account_id
            acct_raw = (raw.get(account_col) or "").strip() if account_col else default_account
            if acct_raw and normalize_csv.is_scientific_id(acct_raw):
                add_diag(line, "account_id appears corrupted by Excel scientific notation; re-export as Text.",
                         severity="error", reason="excel_scientific_id")
                rejected_lines.add(line)
                continue
            acct = acct_raw.removeprefix("act_") if acct_raw else ""

            # Extract ad_id across priority ad_id/src/sck/xcod columns
            ad_id = None
            try:
                for col in ad_id_cols:
                    candidate = extract_ad_id(
                        raw.get(col),
                        ad_id_regex=args.ad_id_regex,
                        ad_id_delimiter=args.ad_id_delimiter,
                        ad_id_index=args.ad_id_index,
                    )
                    if candidate:
                        ad_id = candidate
                        break
            except ValueError as exc:
                add_diag(line, str(exc), severity="error", reason="excel_scientific_id")
                rejected_lines.add(line)
                continue

            # Parse results count (default 1 per transaction row if no count column)
            try:
                if results_col and (raw.get(results_col) or "").strip() not in ("", *normalize_csv.DASH_PLACEHOLDERS):
                    res_dec = normalize_csv.localized_number(raw[results_col], decimal, "results")
                    res_count = integer(res_dec, "results")
                else:
                    res_count = 1
            except (ValueError, DecimalException) as exc:
                add_diag(line, str(exc), severity="error")
                rejected_lines.add(line)
                continue

            # Parse optional revenue
            rev_val = None
            if revenue_col:
                raw_rev = (raw.get(revenue_col) or "").strip()
                if raw_rev and raw_rev not in normalize_csv.DASH_PLACEHOLDERS:
                    try:
                        rev_val = normalize_csv.localized_number(raw_rev, decimal, "revenue", allow_currency=True)
                    except (ValueError, DecimalException) as exc:
                        add_diag(line, str(exc), severity="error")
                        rejected_lines.add(line)
                        continue

            if ad_id and acct:
                bucket = aggregated[(acct, ad_id)]
                bucket["results"] += res_count
                if rev_val is not None:
                    bucket["revenue"] += rev_val
                    bucket["has_revenue"] = True
            else:
                reason_msg = (
                    "business row has no extractable ad_id (counted as unattributed)"
                    if not ad_id else "business row has ad_id but no --account-id (counted as unattributed)"
                )
                add_diag(line, reason_msg, severity="warning", reason="unattributed_source_row")
                unattributed["results"] += res_count
                if rev_val is not None:
                    unattributed["revenue"] += rev_val
                    unattributed["has_revenue"] = True

    for attr_warn in check_attribution_window(
        constants["attribution_window"], constants["period_start"], constants["period_end"]
    ):
        add_diag(1, attr_warn, severity="warning", reason="attribution_window")

    if rejected_lines:
        report = {
            "schema_version": SCHEMA_VERSION,
            "preset": preset_name,
            "accepted_rows": 0,
            "rejected_lines": sorted(rejected_lines),
            "diagnostics": diagnostics,
        }
        if tz_warnings:
            report["timezone_warnings"] = tz_warnings
        return [], report, "biz"

    # Build canonical normalized business rows via normalize_csv.normalize_row
    canonical_rows = []
    for (acct, ad_id), bucket in sorted(aggregated.items()):
        staged = {
            **constants,
            "account_id": acct,
            "ad_id": ad_id,
            "results": str(bucket["results"]),
            "revenue": format(bucket["revenue"], "f") if bucket["has_revenue"] else "",
            "retained": "",
            "attribution_status": "attributed",
            "row_start": "",
            "row_end": "",
            "breakdown_dimension": "",
            "breakdown_value": "",
        }
        row, _, _, _ = normalize_csv.normalize_row(staged, "biz", ".")
        canonical_rows.append(row)

    if unattributed["results"] > 0:
        staged_unattr = {
            **constants,
            "account_id": "",
            "ad_id": "",
            "results": str(unattributed["results"]),
            "revenue": format(unattributed["revenue"], "f") if unattributed["has_revenue"] else "",
            "retained": "",
            "attribution_status": "unattributed",
            "row_start": "",
            "row_end": "",
            "breakdown_dimension": "",
            "breakdown_value": "",
        }
        row, _, _, _ = normalize_csv.normalize_row(staged_unattr, "biz", ".")
        canonical_rows.append(row)

    report = {
        "schema_version": SCHEMA_VERSION,
        "preset": preset_name,
        "accepted_rows": len(canonical_rows),
        "rejected_lines": [],
        "diagnostics": diagnostics,
    }
    if tz_warnings:
        report["timezone_warnings"] = tz_warnings
    return canonical_rows, report, "biz"


def _render_inspect_md(info):
    delim_label = "\\t (tab)" if info["delimiter"] == "\t" else repr(info["delimiter"])
    lines = [
        f"# CSV Inspection: {info['file']}",
        "",
        f"- Encoding: `{info['encoding']}` (BOM: `{info['has_bom']}`) · Delimiter: {delim_label} · Decimal: `{info['decimal']}`",
        f"- Rows: {info['row_count']} · Headers ({len(info['headers'])}): {', '.join(info['headers'])}",
        f"- Suggested preset: `{info['suggested_preset'] or 'none'}` (kind: `{info['suggested_kind']}`)",
        f"- Currency symbols found: {', '.join(info['detected_currency_symbols']) or 'none'}",
        f"- Dash placeholder lines: {info['dash_placeholder_lines'] or 'none'}",
        f"- Potential rollup lines: {info['rollup_lines'] or 'none'}",
        f"- Corrupted scientific-notation IDs: {len(info['scientific_id_lines'])}",
    ]
    if info["warnings"]:
        lines.extend(["", "## Warnings"])
        for w in info["warnings"]:
            lines.append(f"- {w}")
    lines.extend(["", "## Suggested `map.json`", "```json", emit_json(info["suggested_map"]), "```"])
    return "\n".join(lines)


def main(argv=None):
    configure_stdout()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect-csv", type=Path, help="Auto-inspect a raw CSV/TSV and suggest a map.json")
    parser.add_argument("--emit-map", type=Path, help="Optional output path to save the suggested map.json during --inspect-csv")
    parser.add_argument("--preset", choices=sorted(PRESETS), help="Built-in source preset")
    parser.add_argument("--input", type=Path, help="Raw input CSV/TSV")
    parser.add_argument("--output", type=Path, help="Normalized canonical CSV output")
    parser.add_argument("--diagnostics", type=Path, help="Diagnostics JSON output")
    parser.add_argument("--account-id", help="Meta ad account ID (digits, optional act_ prefix) for sources omitting it")
    parser.add_argument("--source", help="Override report source label")
    parser.add_argument("--currency", help="Override 3-letter ISO currency (e.g. BRL, USD)")
    parser.add_argument("--period-start", help="Report start date YYYY-MM-DD")
    parser.add_argument("--period-end", help="Report end date YYYY-MM-DD")
    parser.add_argument("--timezone", help="Report timezone (e.g. America/Sao_Paulo, UTC)")
    parser.add_argument("--event", help="Business/Meta event name (e.g. purchase, whatsapp_sale)")
    parser.add_argument("--attribution-window", default="7d_click")
    parser.add_argument("--extracted-at", help="Extraction ISO timestamp with offset (e.g. 2026-11-16T12:00:00-03:00)")
    parser.add_argument("--spend-basis", choices=("media_exclusive", "inclusive"))
    parser.add_argument("--granularity", choices=("summary", "daily"), default="summary")
    parser.add_argument("--delimiter", choices=(",", ";", "\t"))
    parser.add_argument("--decimal", choices=(".", ","))
    parser.add_argument("--skip-rollup-rows", action="store_true",
                        help="Skip Meta Ads Manager summary/rollup rows and log them in diagnostics")
    parser.add_argument("--ad-id-regex", help="Regex with capture group 1 extracting ad_id from src/sck/xcod")
    parser.add_argument("--ad-id-delimiter", help="Delimiter for extracting ad_id segment from src/sck/xcod")
    parser.add_argument("--ad-id-index", type=int, help="0-based (or negative) segment index when --ad-id-delimiter is used")
    parser.add_argument("--stage", help="Optional exact CRM stage filter (e.g. 'Venda ganha' for Kommo/RD Station)")
    parser.add_argument("--format", choices=("md", "json"), default="json")
    args = parser.parse_args(argv)

    try:
        if args.inspect_csv:
            info = inspect_csv(args.inspect_csv)
            if args.emit_map:
                args.emit_map.write_text(emit_json(info["suggested_map"]) + "\n", encoding="utf-8", newline="\n")
            print(emit_json(info) if args.format == "json" else _render_inspect_md(info))
            return 0

        if not args.preset:
            parser.error("provide --inspect-csv FILE or --preset PRESET")
        for flag in ("input", "output", "diagnostics"):
            if getattr(args, flag) is None:
                parser.error(f"--{flag} is required with --preset")
        if len({p.resolve() for p in (args.input, args.output, args.diagnostics)}) != 3:
            parser.error("input, output and diagnostics must refer to distinct paths")

        rows, diagnostic, kind = normalize_with_preset(args.input, args.preset, args)
        with args.diagnostics.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(emit_json(diagnostic))
            handle.write("\n")
        if diagnostic["rejected_lines"]:
            print(f"Bridge normalization rejected lines; see {args.diagnostics}", file=sys.stderr)
            return 2
        with args.output.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=normalize_csv.FIELDS[kind], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        return 0
    except (OSError, ValueError, DecimalException) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
