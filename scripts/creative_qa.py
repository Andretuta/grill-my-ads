#!/usr/bin/env python3
"""Check local ad videos, static images, safe zones, copy length, and policy lint against a creative manifest."""
import argparse
from fractions import Fraction
import json
import math
from pathlib import Path, PureWindowsPath
import re
import shutil
import struct
import subprocess
import sys

from _cli import SCHEMA_VERSION, configure_stdout, emit_json
from policy_lint import lint


# Official Meta safe zones in pixels (reviewed 2026).
SAFE_ZONES = {
    "reels": {
        "x": 65,
        "y": 269,
        "width": 950,
        "height": 979,
        "top_pct": 14,
        "bottom_pct": 35,
        "side_pct": 6,
        "extra_warning": {
            "pt": "Evite colocar ganchos, legendas ou CTA na pilha vertical de botões do canto inferior direito no Reels.",
            "en": "Keep hooks, captions, and CTAs clear of the bottom-right vertical action-button stack in Reels.",
        },
    },
    "stories": {
        "x": 65,
        "y": 269,
        "width": 950,
        "height": 979,
        "top_pct": 14,
        "bottom_pct": 35,
        "side_pct": 6,
        "extra_warning": {
            "pt": "Mantenha textos e elementos-chave dentro da área segura de 950×979 px, longe do topo (perfil) e da base (CTA).",
            "en": "Keep key text inside the 950×979 px safe zone, clear of the top profile header and bottom CTA bar.",
        },
    },
    "feed": {
        "in_feed": "full_frame",
        "profile_grid_safe_box": {"x": 34, "y": 60, "width": 1012, "height": 1230},
    },
    "square_fallback": {
        "in_feed": "full_frame",
    },
}

# Project recommendations, not an exhaustive list of formats accepted by Meta.
PROFILES = {
    "feed": {"ratio": "4:5", "dimensions": (1080, 1350), "duration": (None, 30), "safe_zone": SAFE_ZONES["feed"]},
    "reels": {"ratio": "9:16", "dimensions": (1080, 1920), "duration": (9, 20), "safe_zone": SAFE_ZONES["reels"]},
    "stories": {"ratio": "9:16", "dimensions": (1080, 1920), "duration": (9, 20), "safe_zone": SAFE_ZONES["stories"]},
    "square_fallback": {"ratio": "1:1", "dimensions": (1080, 1080), "duration": (None, 30), "safe_zone": SAFE_ZONES["square_fallback"]},
}

DURATION_PROFILES = {
    "default": None,
    "ugc_long": (20, 60),
    "bumper": (3, 8),
    "feed": (None, 30),
    "reels": (9, 20),
    "stories": (9, 20),
    "square_fallback": (None, 30),
}

IMAGE_RATIOS = frozenset({"4:5", "1:1", "9:16", "16:9"})
COPY_LENGTH_LIMITS = {"primary": 125, "headline": 40, "description": 30}
TEXT_FIELDS = ("copy", "captions", "on_screen_text")
OPTIONAL_TEXT_FIELDS = ("headline", "description")
CONTEXT_FIELDS = (
    "angle", "hook", "promise", "proof", "destination", "asset_origin",
    "persona_or_spokesperson", "awareness_level", "visual_format", "funnel_stage",
)

PLACEMENT_STATUS = {
    "pt": {
        "missing": "variante ausente",
        "unverified": "verificação pendente",
        "review": "revisar exportação",
        "matches_profile": "perfil técnico atendido",
    },
    "en": {
        "missing": "missing variant",
        "unverified": "verification pending",
        "review": "review export",
        "matches_profile": "matches profile",
    },
}

HUMAN_REVIEW_BY_LANG = {
    "pt": [
        "Conferir a prévia de cada posicionamento, incluindo margens da interface, recorte e legibilidade no celular.",
        "Assistir ao anúncio completo com e sem som. Verificar clareza da fala, sincronismo, legendas e CTA.",
        "Conferir demonstração, provas das alegações, oferta, destino e direitos de uso. Verificar divulgações aplicáveis a mídia de IA.",
    ],
    "en": [
        "Inspect the native preview for every placement, including UI overlays, crop, and mobile readability.",
        "Watch the full ad with and without sound. Confirm voice clarity, timing, captions, and CTA visibility.",
        "Verify demos, claim substantiation, offer terms, destination continuity, usage rights, and applicable AI disclosure.",
    ],
}
HUMAN_REVIEW = HUMAN_REVIEW_BY_LANG["pt"]

CROP_REVIEW_BY_LANG = {
    "pt": "O recorte é uma simulação geométrica central. Confira rosto, produto, texto e CTA na prévia.",
    "en": "The crop is a geometric center simulation. Verify face, product, text, and CTA in the native preview.",
}
CROP_REVIEW = CROP_REVIEW_BY_LANG["pt"]

LINT_HINTS_PT = {
    "personal-attribute": "Não afirme nem insinue atributos pessoais do espectador; fale do produto ou da situação.",
    "guaranteed-results": "Remova promessas absolutas ou garantidas de resultado (garantia comercial de reembolso pode ser descrita com precisão).",
    "commercial-guarantee": "Confirme as condições do reembolso anunciado e publique os mesmos termos no destino.",
    "weight-loss-claim": "Alegações específicas de perda de peso são restritas; remova números e prazos.",
    "before-after": "Comparações de antes e depois corporais são proibidas em emagrecimento/estética; evite no anúncio.",
    "get-rich": "Promessas irreais de renda ou retorno financeiro são proibidas.",
    "fake-urgency": "Use urgência ou escassez apenas se forem literalmente reais e comprováveis.",
    "fake-ui": "Botões ou notificações falsas são considerados enganosos.",
    "platform-brand": "Não insinue aprovação, patrocínio ou endosso oficial da Meta.",
    "restricted-category": "Possível categoria restrita ou especial: revise a política aplicável e special_ad_categories.",
    "gambling-br": "Apostas no Brasil exigem outorga SPA/MF (.bet.br), autorização Meta, 18+ e advertência oficial ≥10% (Portaria SPA/MF 1.964/2026).",
    "anvisa-health-br": "Alegações terapêuticas ou de emagrecimento milagroso para suplementos violam ANVISA RDC 243/2018 e política da Meta.",
    "sensational": "Modere caixa alta excessiva e múltiplos pontos de exclamação.",
    "generic-language": "Linguagem genérica de marketing; seja específico com número, prova ou demonstração.",
}

_JPEG_SOF_MARKERS = frozenset({
    0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
    0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
})


def local_media(directory, value, label="videos"):
    """Resolve a manifest-relative local file path and block directory traversal."""
    path = Path(value)
    if path.is_absolute() or PureWindowsPath(value).anchor or re.match(r"^[\w+.-]+:", value):
        raise ValueError(f"{label} deve conter caminhos locais relativos ao manifesto")
    base = Path(directory).resolve()
    resolved = (base / path).resolve()
    if str(resolved).startswith(("\\\\", "//")):
        raise ValueError(f"{label} deve apontar para arquivos locais")
    try:
        resolved.relative_to(base)
    except ValueError:
        raise ValueError(f"{label} não pode sair do diretório do manifesto (path traversal bloqueado)") from None
    return resolved


def local_video(directory, value):
    return local_media(directory, value, label="videos")


def aspect(value):
    try:
        ratio = Fraction(value.replace(":", "/"))
    except (AttributeError, ValueError, ZeroDivisionError):
        return None
    return ratio if ratio > 0 else None


def positive_seconds(value):
    try:
        seconds = float(value)
    except (ValueError, TypeError):
        return None
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def parse_image_dimensions(path):
    """Parse (width, height, format) from PNG, JPEG, or WebP binary headers using stdlib only."""
    data = Path(path).read_bytes()
    if len(data) < 12:
        raise ValueError("arquivo de imagem truncado ou inválido")

    # PNG: 8-byte signature + IHDR chunk
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        if len(data) < 24 or data[12:16] != b"IHDR":
            raise ValueError("cabeçalho PNG IHDR ausente ou inválido")
        width, height = struct.unpack(">II", data[16:24])
        if width <= 0 or height <= 0:
            raise ValueError("dimensões PNG inválidas")
        return width, height, "png"

    # WebP: RIFF <size> WEBP <chunk>
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        if len(data) < 16:
            raise ValueError("cabeçalho WebP truncado")
        chunk = data[12:16]
        if chunk == b"VP8 ":
            if len(data) < 30 or data[23:26] != b"\x9d\x01\x2a":
                raise ValueError("cabeçalho WebP VP8 inválido")
            raw_w, raw_h = struct.unpack("<HH", data[26:30])
            width, height = raw_w & 0x3FFF, raw_h & 0x3FFF
        elif chunk == b"VP8L":
            if len(data) < 25 or data[20] != 0x2F:
                raise ValueError("cabeçalho WebP VP8L inválido")
            bits = struct.unpack("<I", data[21:25])[0]
            width = (bits & 0x3FFF) + 1
            height = ((bits >> 14) & 0x3FFF) + 1
        elif chunk == b"VP8X":
            if len(data) < 30:
                raise ValueError("cabeçalho WebP VP8X truncado")
            width = int.from_bytes(data[24:27], "little") + 1
            height = int.from_bytes(data[27:30], "little") + 1
        else:
            raise ValueError(f"subformato WebP não suportado: {chunk!r}")
        if width <= 0 or height <= 0:
            raise ValueError("dimensões WebP inválidas")
        return width, height, "webp"

    # JPEG: SOI 0xFFD8 followed by marker segments
    if data[:2] == b"\xff\xd8":
        pos = 2
        length = len(data)
        while pos < length:
            while pos < length and data[pos] != 0xFF:
                pos += 1
            while pos < length and data[pos] == 0xFF:
                pos += 1
            if pos >= length:
                break
            marker = data[pos]
            pos += 1
            if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7) or marker == 0x01:
                continue
            if pos + 2 > length:
                break
            seg_len = struct.unpack(">H", data[pos:pos + 2])[0]
            if seg_len < 2 or pos + seg_len > length:
                raise ValueError("segmento JPEG corrompido")
            if marker in _JPEG_SOF_MARKERS:
                if seg_len < 7:
                    raise ValueError("segmento SOF JPEG truncado")
                height, width = struct.unpack(">HH", data[pos + 3:pos + 7])
                if width <= 0 or height <= 0:
                    raise ValueError("dimensões JPEG inválidas")
                return width, height, "jpeg"
            pos += seg_len
        raise ValueError("marcador SOF com dimensões não encontrado no JPEG")

    raise ValueError("formato de imagem não suportado (use PNG, JPEG ou WebP)")


def inspect_image(path):
    try:
        if not path.is_file():
            return {"status": "missing", "detail": "Arquivo de imagem ausente."}
        width, height, fmt = parse_image_dimensions(path)
        dar = Fraction(width, height)
        return {
            "status": "inspected",
            "metadata": {
                "encoded_dimensions": [width, height],
                "oriented_dimensions": [width, height],
                "display_ratio": f"{dar.numerator}:{dar.denominator}",
                "pixel_ratio": "1:1",
                "image_format": fmt,
                "size_bytes": path.stat().st_size,
            },
        }
    except (OSError, ValueError) as error:
        return {"status": "unverified", "detail": str(error)}


def video_metadata(data, size):
    streams = data.get("streams", [])
    video = [s for s in streams if s.get("codec_type") == "video"
             and not s.get("disposition", {}).get("attached_pic")]
    if len(video) != 1:
        raise ValueError("esperava uma única faixa de vídeo principal")
    stream = video[0]
    info = data.get("format", {})
    w, h = stream.get("width", 0), stream.get("height", 0)
    if w <= 0 or h <= 0:
        raise ValueError("dimensões de vídeo indisponíveis")
    rotation = next((side["rotation"] for side in stream.get("side_data_list", [])
                     if "rotation" in side), stream.get("tags", {}).get("rotate", 0))
    rotation = float(rotation) % 360
    if rotation not in (0, 90, 180, 270):
        raise ValueError("rotação sem orientação de 90° requer revisão visual")
    sar = aspect(stream.get("sample_aspect_ratio"))
    dar = aspect(stream.get("display_aspect_ratio")) or Fraction(w, h) * (sar or 1)
    dw, dh = (h, w) if rotation in (90, 270) else (w, h)
    if rotation in (90, 270):
        dar = 1 / dar
    return {
        "encoded_dimensions": [w, h],
        "oriented_dimensions": [dw, dh],
        "display_ratio": f"{dar.numerator}:{dar.denominator}",
        "pixel_ratio": f"{sar.numerator}:{sar.denominator}" if sar else None,
        "rotation_degrees": rotation,
        "video_codec": stream.get("codec_name"),
        "audio_codecs": [s.get("codec_name") for s in streams if s.get("codec_type") == "audio"],
        "container": info.get("format_name"),
        "duration_seconds": positive_seconds(info.get("duration")) or positive_seconds(stream.get("duration")),
        "size_bytes": size,
    }


def inspect_video(path, ffprobe):
    try:
        if not path.is_file():
            return {"status": "missing", "detail": "Arquivo de vídeo ausente."}
        if not ffprobe:
            return {"status": "unverified", "detail": "ffprobe não encontrado no PATH."}
        result = subprocess.run(
            [ffprobe, "-v", "error", "-protocol_whitelist", "file",
             "-format_whitelist", "mov,matroska,webm,avi,mpegts,flv",
             "-show_streams", "-show_format", "-of", "json", "-i", str(path)],
            capture_output=True, encoding="utf-8", errors="replace", timeout=30, check=True,
        )
        return {"status": "inspected", "metadata": video_metadata(json.loads(result.stdout), path.stat().st_size)}
    except subprocess.TimeoutExpired:
        return {"status": "unverified", "detail": "ffprobe excedeu 30 segundos."}
    except (OSError, subprocess.CalledProcessError):
        return {"status": "unverified", "detail": "ffprobe não conseguiu inspecionar o arquivo local."}
    except ValueError as error:
        return {"status": "unverified", "detail": str(error)}


def center_crop(dimensions, ratio):
    """Largest centered, whole-pixel rectangle with the requested ratio."""
    width, height = dimensions
    factor = min(width // ratio.numerator, height // ratio.denominator)
    if factor == 0:
        return None
    w, h = ratio.numerator * factor, ratio.denominator * factor
    return {"x": (width - w) // 2, "y": (height - h) // 2, "width": w, "height": h}


def format_safe_zone(placement_name, lang="pt"):
    raw = SAFE_ZONES.get(placement_name)
    if not raw:
        return None
    out = {}
    for key, value in raw.items():
        if key == "extra_warning" and isinstance(value, dict):
            out[key] = value.get(lang, value["en"])
        else:
            out[key] = value
    return out


def resolve_duration_range(profile, duration_override):
    if duration_override is None:
        return profile["duration"]
    if isinstance(duration_override, str):
        custom = DURATION_PROFILES[duration_override]
        return profile["duration"] if custom is None else custom
    return (duration_override.get("min"), duration_override.get("max"))


def check_placement(profile, video, max_size_bytes=None, *, duration_override=None, lang="pt"):
    if video["status"] != "inspected":
        return {"status": video["status"], "issues": [video["detail"]]}
    m = video["metadata"]
    target = aspect(profile["ratio"])
    issues = []
    crop = None
    ratio_ok = aspect(m["display_ratio"]) == target
    if not ratio_ok:
        msg = (
            f"Proporção exibida {m['display_ratio']}, esperada {profile['ratio']}."
            if lang == "pt" else
            f"Displayed ratio {m['display_ratio']}, expected {profile['ratio']}."
        )
        issues.append(msg)
        if m["pixel_ratio"] == "1:1":
            crop = center_crop(m["oriented_dimensions"], target)
    if m.get("rotation_degrees"):
        issues.append(
            "A orientação depende de metadados de rotação. Confira a interpretação no upload."
            if lang == "pt" else
            "Orientation relies on rotation metadata. Confirm interpretation after upload."
        )
    if m["pixel_ratio"] != "1:1":
        issues.append(
            "Pixels quadrados não confirmados. Confira a geometria ao exportar."
            if lang == "pt" else
            "Square pixels not confirmed. Check export pixel aspect ratio."
        )
    if any(actual < recommended for actual, recommended in zip(m["oriented_dimensions"], profile["dimensions"])):
        w, h = profile["dimensions"]
        issues.append(
            f"Dimensões abaixo da referência de exportação de {w}×{h} px."
            if lang == "pt" else
            f"Dimensions below the {w}×{h} px export reference."
        )
    if m["video_codec"] != "h264" or "mp4" not in (m["container"] or "").split(","):
        issues.append(
            "A referência de exportação é MP4 com vídeo H.264."
            if lang == "pt" else
            "Recommended export is MP4 with H.264 video."
        )
    if not m["audio_codecs"]:
        issues.append(
            "Sem faixa de áudio. Confirme se o anúncio foi planejado para reprodução silenciosa."
            if lang == "pt" else
            "No audio track detected. Confirm if the ad is intended for silent playback."
        )
    elif any(codec != "aac" for codec in m["audio_codecs"]):
        issues.append(
            "Quando há áudio, a referência de exportação é AAC."
            if lang == "pt" else
            "When audio is present, AAC is the recommended codec."
        )
    if max_size_bytes is not None and m["size_bytes"] > max_size_bytes:
        issues.append(
            f"Arquivo supera o limite local de {max_size_bytes} bytes."
            if lang == "pt" else
            f"File exceeds local limit of {max_size_bytes} bytes."
        )
    min_sec, max_sec = resolve_duration_range(profile, duration_override)
    seconds = m["duration_seconds"]
    if seconds is None:
        issues.append("Duração indisponível." if lang == "pt" else "Duration unavailable.")
    elif (max_sec is not None and seconds > max_sec) or (min_sec is not None and seconds < min_sec):
        if min_sec is not None and max_sec is not None:
            recommendation = f"{min_sec}–{max_sec} s"
        elif max_sec is not None:
            recommendation = f"até {max_sec} s" if lang == "pt" else f"up to {max_sec} s"
        else:
            recommendation = f"mínimo de {min_sec} s" if lang == "pt" else f"at least {min_sec} s"
        issues.append(
            f"Duração fora da recomendação local de {recommendation}."
            if lang == "pt" else
            f"Duration outside the local recommendation of {recommendation}."
        )
    result = {"status": "review" if issues else "matches_profile", "issues": issues}
    if crop:
        result["center_crop"] = {**crop, "review": CROP_REVIEW_BY_LANG[lang]}
    return result


def check_image_placement(profile, image, max_size_bytes=None, *, lang="pt"):
    if image["status"] != "inspected":
        return {"status": image["status"], "issues": [image["detail"]]}
    m = image["metadata"]
    target = aspect(profile["ratio"])
    issues = []
    crop = None
    if aspect(m["display_ratio"]) != target:
        issues.append(
            f"Proporção exibida {m['display_ratio']}, esperada {profile['ratio']}."
            if lang == "pt" else
            f"Displayed ratio {m['display_ratio']}, expected {profile['ratio']}."
        )
        crop = center_crop(m["oriented_dimensions"], target)
    if any(actual < recommended for actual, recommended in zip(m["oriented_dimensions"], profile["dimensions"])):
        w, h = profile["dimensions"]
        issues.append(
            f"Dimensões abaixo da referência de exportação de {w}×{h} px."
            if lang == "pt" else
            f"Dimensions below the {w}×{h} px export reference."
        )
    if max_size_bytes is not None and m["size_bytes"] > max_size_bytes:
        issues.append(
            f"Arquivo supera o limite local de {max_size_bytes} bytes."
            if lang == "pt" else
            f"File exceeds local limit of {max_size_bytes} bytes."
        )
    result = {"status": "review" if issues else "matches_profile", "issues": issues}
    if crop:
        result["center_crop"] = {**crop, "review": CROP_REVIEW_BY_LANG[lang]}
    return result


def localize_lint(findings, lang="pt"):
    if lang != "pt":
        return findings
    localized = []
    for item in findings:
        translated = dict(item)
        if item["rule"] in LINT_HINTS_PT:
            translated["hint"] = LINT_HINTS_PT[item["rule"]]
        localized.append(translated)
    return localized


def check_copy_lengths(concept, lang="pt"):
    """Return advisory warnings when primary text, headline, or description exceed Meta above-the-fold guidance."""
    warnings = []
    copy_val = concept.get("copy")
    fields = {}
    if isinstance(copy_val, dict):
        for key in ("primary", "headline", "description"):
            val = copy_val.get(key)
            if isinstance(val, str) and val.strip():
                fields[key] = val.strip()
    elif isinstance(copy_val, str) and copy_val.strip():
        fields["primary"] = copy_val.strip()
    for key in OPTIONAL_TEXT_FIELDS:
        val = concept.get(key)
        if isinstance(val, str) and val.strip() and key not in fields:
            fields[key] = val.strip()

    for key, limit in COPY_LENGTH_LIMITS.items():
        text = fields.get(key)
        if text is not None and len(text) > limit:
            msg = (
                f"Campo {key} tem {len(text)} caracteres (acima da referência de {limit} antes do corte '…mais')."
                if lang == "pt" else
                f"Field {key} has {len(text)} characters (exceeds above-the-fold reference of {limit})."
            )
            warnings.append({"field": key, "length": len(text), "limit": limit, "message": msg})
    return warnings


def detect_cosmetic_iterations(concepts, lang="pt"):
    """Flag pairs of concepts sharing angle + format + persona/spokesperson as possible cosmetic iterations."""
    warnings = []
    if len(concepts) < 2:
        return warnings

    def norm(value):
        return re.sub(r"\s+", " ", value.strip().casefold()) if isinstance(value, str) and value.strip() else None

    signatures = []
    for concept in concepts:
        angle = norm(concept.get("angle"))
        spokesperson = norm(concept.get("persona_or_spokesperson") or concept.get("persona"))
        fmt = norm(concept.get("visual_format") or concept.get("format"))
        if fmt is None:
            fmt = ",".join(sorted(concept["placements"]))
        signatures.append((concept["name"], angle, fmt, spokesperson, norm(concept.get("awareness_level"))))

    for i in range(len(signatures)):
        name_a, angle_a, fmt_a, person_a, aware_a = signatures[i]
        if not angle_a or not person_a:
            continue
        for j in range(i + 1, len(signatures)):
            name_b, angle_b, fmt_b, person_b, aware_b = signatures[j]
            if not angle_b or not person_b:
                continue
            if angle_a == angle_b and fmt_a == fmt_b and person_a == person_b:
                msg = (
                    f"Possível iteração cosmética entre '{name_a}' e '{name_b}': "
                    "mesmo ângulo, formato e porta-voz/persona (pode gerar falsa diversificação no Andromeda)."
                    if lang == "pt" else
                    f"Possible cosmetic iteration between '{name_a}' and '{name_b}': "
                    "same angle, format, and spokesperson/persona (risk of false diversification under Andromeda)."
                )
                warnings.append({
                    "code": "possible_cosmetic_iteration",
                    "concepts": [name_a, name_b],
                    "shared": {
                        "angle": angle_a,
                        "format": fmt_a,
                        "persona_or_spokesperson": person_a,
                        "same_awareness_level": aware_a == aware_b if (aware_a and aware_b) else None,
                    },
                    "message": msg,
                })
    return warnings


def validate(manifest):
    if not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int or manifest["schema_version"] != SCHEMA_VERSION:
        raise ValueError("schema_version deve ser 1")
    concepts = manifest.get("concepts")
    if not isinstance(concepts, list) or not concepts:
        raise ValueError("concepts deve ser uma lista não vazia")
    max_size_bytes = manifest.get("max_size_bytes")
    if max_size_bytes is not None and (type(max_size_bytes) is not int or max_size_bytes <= 0):
        raise ValueError("max_size_bytes deve ser um inteiro positivo")
    seen = set()
    video_ratios = {profile["ratio"] for profile in PROFILES.values()}
    for concept in concepts:
        if not isinstance(concept, dict):
            raise ValueError("cada conceito deve ser um objeto")
        name = concept.get("name")
        if not isinstance(name, str) or not name.strip() or name in seen:
            raise ValueError("cada conceito deve ter name único e não vazio")
        seen.add(name)
        placements = concept.get("placements")
        if not isinstance(placements, list) or not placements or any(
            not isinstance(key, str) or key not in PROFILES for key in placements
        ) or len(set(placements)) != len(placements):
            raise ValueError(f"{name}: placements deve listar perfis conhecidos e únicos")
        videos = concept.get("videos", {})
        if not isinstance(videos, dict) or any(
            key not in video_ratios or not isinstance(path, str) or not path.strip()
            for key, path in videos.items()
        ):
            raise ValueError(f"{name}: videos deve mapear proporções conhecidas para caminhos locais")
        images = concept.get("images", {})
        if not isinstance(images, dict) or any(
            key not in IMAGE_RATIOS or not isinstance(path, str) or not path.strip()
            for key, path in images.items()
        ):
            raise ValueError(f"{name}: images deve mapear proporções conhecidas (4:5, 1:1, 9:16, 16:9) para caminhos locais")
        dur = concept.get("duration_profile")
        if dur is not None:
            if isinstance(dur, str):
                if dur not in DURATION_PROFILES:
                    raise ValueError(f"{name}: duration_profile desconhecido ({dur})")
            elif isinstance(dur, dict):
                lo, hi = dur.get("min"), dur.get("max")
                if (lo is not None and (isinstance(lo, bool) or not isinstance(lo, (int, float)) or lo <= 0)) or (
                    hi is not None and (isinstance(hi, bool) or not isinstance(hi, (int, float)) or hi <= 0)
                ) or (lo is not None and hi is not None and hi < lo):
                    raise ValueError(f"{name}: duration_profile deve ter min/max positivos com max >= min")
            else:
                raise ValueError(f"{name}: duration_profile deve ser nome de perfil ou objeto min/max")
        if "copy" in concept:
            copy_val = concept["copy"]
            if isinstance(copy_val, dict):
                if any(k not in ("primary", "headline", "description") or not isinstance(v, str)
                       for k, v in copy_val.items()):
                    raise ValueError(f"{name}: copy estruturado aceita apenas primary, headline e description como texto")
            elif not isinstance(copy_val, str):
                raise ValueError(f"{name}: copy deve ser texto ou objeto estruturado")
        for field in ("captions", "on_screen_text", *OPTIONAL_TEXT_FIELDS, *CONTEXT_FIELDS, "persona", "format"):
            if field in concept and not isinstance(concept[field], str):
                raise ValueError(f"{name}: {field} deve ser texto")


def build(manifest, directory, ffprobe=None, *, lang="pt"):
    validate(manifest)
    report = {
        "schema_version": SCHEMA_VERSION,
        "version": SCHEMA_VERSION,
        "language": lang,
        "profiles_basis": (
            "Recomendações locais de produção e safe zones oficiais Meta (2026)"
            if lang == "pt" else
            "Local production guidelines and official Meta safe zones (2026)"
        ),
        "ffprobe_available": ffprobe is not None,
        "human_review": HUMAN_REVIEW_BY_LANG[lang],
        "diversity_warnings": detect_cosmetic_iterations(manifest["concepts"], lang=lang),
        "concepts": [],
    }
    video_cache = {}
    image_cache = {}
    for concept in manifest["concepts"]:
        media = {}
        for ratio, file in concept.get("videos", {}).items():
            path = local_media(directory, file, label="videos")
            if path not in video_cache:
                video_cache[path] = inspect_video(path, ffprobe)
            media[ratio] = {"file": file, **video_cache[path]}

        images = {}
        for ratio, file in concept.get("images", {}).items():
            path = local_media(directory, file, label="images")
            if path not in image_cache:
                image_cache[path] = inspect_image(path)
            images[ratio] = {"file": file, **image_cache[path]}

        dur_override = concept.get("duration_profile")
        entries = {}
        for name in concept["placements"]:
            profile = PROFILES[name]
            ratio = profile["ratio"]
            safe_zone = format_safe_zone(name, lang=lang)
            if ratio in media:
                checked = check_placement(
                    profile, media[ratio], manifest.get("max_size_bytes"),
                    duration_override=dur_override, lang=lang,
                )
                asset_kind = "video"
            elif ratio in images:
                checked = check_image_placement(
                    profile, images[ratio], manifest.get("max_size_bytes"), lang=lang,
                )
                asset_kind = "image"
            else:
                missing_detail = "Nenhuma variante fornecida." if lang == "pt" else "No variant provided."
                checked = {"status": "missing", "issues": [missing_detail]}
                asset_kind = None
            entry = {"expected_ratio": ratio, **checked, "safe_zone": safe_zone}
            if asset_kind is not None:
                entry["asset_kind"] = asset_kind
            if ratio not in media and ratio not in images and "9:16" in media and ratio == "4:5":
                source = media["9:16"].get("metadata", {})
                if source.get("pixel_ratio") == "1:1" and source["display_ratio"] == "9:16":
                    crop = center_crop(source["oriented_dimensions"], aspect(ratio))
                    if crop:
                        entry["center_crop"] = {**crop, "from": "9:16", "review": CROP_REVIEW_BY_LANG[lang]}
            entries[name] = entry

        text_checks = {}
        copy_val = concept.get("copy", "")
        if isinstance(copy_val, dict):
            copy_text = "\n".join(v.strip() for v in copy_val.values() if isinstance(v, str) and v.strip())
        else:
            copy_text = copy_val.strip()
        extra_bits = [concept.get(k, "").strip() for k in OPTIONAL_TEXT_FIELDS if concept.get(k, "").strip()]
        if extra_bits and not isinstance(copy_val, dict):
            copy_text = "\n".join([bit for bit in (copy_text, *extra_bits) if bit])

        for field in TEXT_FIELDS:
            submitted = copy_text if field == "copy" else concept.get(field, "").strip()
            text_checks[field] = {
                "status": "checked" if submitted else "not_provided",
                "findings": localize_lint(lint(submitted), lang=lang) if submitted else [],
            }

        length_warnings = check_copy_lengths(concept, lang=lang)
        context = {key: concept[key] for key in CONTEXT_FIELDS if key in concept}
        concept_out = {
            "name": concept["name"],
            "context": context,
            "media": media,
            "images": images,
            "placements": entries,
            "text": text_checks,
            "length_warnings": length_warnings,
        }
        if dur_override is not None:
            concept_out["duration_profile"] = dur_override
        report["concepts"].append(concept_out)
    return report


def markdown(report):
    lang = report.get("language", "pt")
    status_labels = PLACEMENT_STATUS.get(lang, PLACEMENT_STATUS["pt"])
    title = "# Diagnóstico de criativos" if lang == "pt" else "# Creative QA Report"
    lines = [title, "", report["profiles_basis"] + "."]
    if report.get("diversity_warnings"):
        lines.extend(["", "## Diversidade entre conceitos" if lang == "pt" else "## Cross-concept diversity", ""])
        for warning in report["diversity_warnings"]:
            lines.append(f"- [{warning['code']}] {warning['message']}")
    for concept in report["concepts"]:
        lines.extend(["", f"## {concept['name']}"])
        lines.extend(f"- {field} — {value}" for field, value in concept["context"].items())
        for ratio, asset in concept["media"].items():
            if asset["status"] == "inspected":
                m = asset["metadata"]
                w, h = m["oriented_dimensions"]
                no_audio = "sem faixa de áudio" if lang == "pt" else "no audio track"
                unavail = "indisponível" if lang == "pt" else "unavailable"
                audio = ", ".join(codec or unavail for codec in m["audio_codecs"]) or no_audio
                duration = f"{m['duration_seconds']:g} s" if m["duration_seconds"] else ("duração indisponível" if lang == "pt" else "duration unavailable")
                lines.append(f"- [video] {ratio} · {asset['file']} · {w}×{h} px · {duration} · "
                             f"{m['size_bytes']} bytes · {m['video_codec'] or unavail} · {audio}")
            else:
                lines.append(f"- [video] {ratio} · {asset['file']} · {asset['detail']}")
        for ratio, asset in concept.get("images", {}).items():
            if asset["status"] == "inspected":
                m = asset["metadata"]
                w, h = m["oriented_dimensions"]
                lines.append(f"- [image] {ratio} · {asset['file']} · {w}×{h} px · "
                             f"{m['image_format'].upper()} · {m['size_bytes']} bytes")
            else:
                lines.append(f"- [image] {ratio} · {asset['file']} · {asset['detail']}")
        for name, placement in concept["placements"].items():
            lines.append(f"- **{name}** ({placement['expected_ratio']}) · {status_labels[placement['status']]}")
            lines.extend(f"  - {issue}" for issue in placement["issues"])
            sz = placement.get("safe_zone")
            if sz:
                if "width" in sz and "height" in sz:
                    if lang == "pt":
                        lines.append(
                            f"  - Zona segura: {sz['width']}×{sz['height']} px em x={sz['x']}, y={sz['y']} "
                            f"(topo {sz['top_pct']}%, base {sz['bottom_pct']}%, laterais {sz['side_pct']}%)."
                        )
                    else:
                        lines.append(
                            f"  - Safe zone: {sz['width']}×{sz['height']} px at x={sz['x']}, y={sz['y']} "
                            f"(top {sz['top_pct']}%, bottom {sz['bottom_pct']}%, sides {sz['side_pct']}%)."
                        )
                    if sz.get("extra_warning"):
                        lines.append(f"  - {sz['extra_warning']}")
                elif "profile_grid_safe_box" in sz:
                    box = sz["profile_grid_safe_box"]
                    if lang == "pt":
                        lines.append(
                            f"  - Zona segura: quadro completo no feed; caixa segura de grid do perfil "
                            f"{box['width']}×{box['height']} px em x={box['x']}, y={box['y']}."
                        )
                    else:
                        lines.append(
                            f"  - Safe zone: full frame in feed; profile grid safe box "
                            f"{box['width']}×{box['height']} px at x={box['x']}, y={box['y']}."
                        )
            if "center_crop" in placement:
                c = placement["center_crop"]
                if lang == "pt":
                    lines.append(f"  - Recorte de {c['width']}×{c['height']} em x={c['x']}, y={c['y']}. {c['review']}")
                else:
                    lines.append(f"  - Center crop {c['width']}×{c['height']} at x={c['x']}, y={c['y']}. {c['review']}")
        for field, check in concept["text"].items():
            count = len(check["findings"])
            if lang == "pt":
                status = f"{count} {'alerta' if count == 1 else 'alertas'}" if check["status"] == "checked" else "texto ausente"
                lines.append(f"- Texto em **{field}** · {status}")
            else:
                status = f"{count} {'finding' if count == 1 else 'findings'}" if check["status"] == "checked" else "not provided"
                lines.append(f"- Text in **{field}** · {status}")
            lines.extend(f"  - [{f['severity']}] {f['rule']} · {f['match']} · {f['hint']}"
                         for f in check["findings"])
        for lw in concept.get("length_warnings", []):
            lines.append(f"- [length] {lw['message']}")
    lines.extend(["", "## Revisão humana" if lang == "pt" else "## Human review", ""])
    lines.extend(f"- {item}" for item in report["human_review"])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--format", choices=("md", "json"), default="md")
    parser.add_argument("--lang", choices=("pt", "en"), default="pt")
    args = parser.parse_args()
    configure_stdout()
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
        report = build(manifest, args.manifest.resolve().parent, shutil.which("ffprobe"), lang=args.lang)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(emit_json(report) if args.format == "json" else markdown(report))


if __name__ == "__main__":
    main()
