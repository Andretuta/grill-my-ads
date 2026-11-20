# Example: repo mode (`--repo`) + generated video

Fictional repo: `snapinvoice/`, a Next.js app that turns a photo of a receipt into an invoice.

> **Opt-in & explicit save paths:** `--repo` runs only when the user passes `--repo` or explicitly asks to read project files (never automatically). Extracted context files and briefs are saved only to a user-provided or explicitly agreed path.

**User:** /grill-my-ads --repo

**Assistant:** Reading `snapinvoice` (Next.js) — skipping `.env`, keys, secrets and build output (per [read-repo.md](../references/read-repo.md)).

**Assistant (after inspecting public-facing copy and product flow):** Here's what I inferred from the code:

| Field | Inferred | Source |
|---|---|---|
| One-liner | "Photo of a receipt → ready-to-send invoice in 10 seconds" | `app/page.tsx` hero |
| Offer | Free 14-day trial, then US$9/month | `app/pricing/page.tsx` |
| Flow | upload photo → fields auto-filled → "Send invoice" | `components/Uploader.tsx`, `app/invoice/[id]` |
| Conversion | `/signup` → `fbq('track','CompleteRegistration')` | `app/signup/page.tsx` |
| Brand | `#0F172A` / `#22C55E`, Inter | `tailwind.config.ts` |
| Proof | "12,000 invoices sent" | `app/page.tsx` |

**Round 1 (confirm inferences + gaps)**

❓ **Q1** - **Inferences & save path**: is everything above correct? Is "12,000 invoices" current and provable? And if you want me to save the product-context summary (from [product-context.template.md](../assets/product-context.template.md)) and brief, which folder/path should I use?

➡️ Keep the 12k claim only if you can show proof on request; otherwise use "thousands". Tell me your preferred path (for example `./marketing/snapinvoice-launch/`) or say "don't save files".

---

❓ **Q2** - **Result**: trial signups (`CompleteRegistration`) or paid subscriptions?

➡️ Trial signups if you monitor trial-to-paid conversion and store `meta_ad_id` on the signup record; we'll reconcile paid conversions with `/grill-my-ads roi` using that attribution key.

---

❓ **Q3** - **Creative**: do you have video? If not, I can render a 15s 9:16 product video from the repo (brag pipeline: Node + ffmpeg) or write a UGC script if rendering dependencies aren't available.

➡️ Generate it. A real-UI demo with the hook "Receipt photo → invoice in 10s" fits the product.

**…grill continues (user confirms inferences and agrees on `./marketing/snapinvoice-launch/` for saving context/brief); then Phase 4 runs [video-brag.md](../references/video-brag.md):**
```
/brag --format vertical --duration 15 --tone app-store
Direction for a Meta ad: hook = "Receipt photo → invoice in 10s" in first 2s, show upload → auto-filled
fields → Send, end card = "Free 14 days" + "Start free". Big captions, text in central 4:5 safe area.
No real customer names, secrets, or internal URLs on screen.
```

Then prepare the proportional 4:5 feed cut, run local creative QA + policy lint, review the crop and safe zones visually, confirm `self_ai_disclosure` with the advertiser, and upload as `placement_videos`:
```bash
ffmpeg -i brag-output/brag.mp4 -vf "scale=1080:1350:force_original_aspect_ratio=increase,crop=1080:1350,setsar=1" brag-output/brag-4x5.mp4
python scripts/creative_qa.py --manifest ./marketing/snapinvoice-launch/creative.json
python scripts/policy_lint.py --file ./marketing/snapinvoice-launch/copy.txt
```
→ Upload 9:16 + 4:5 → `placement_videos` → save confirmed product context and brief to the user-agreed path `./marketing/snapinvoice-launch/`.
