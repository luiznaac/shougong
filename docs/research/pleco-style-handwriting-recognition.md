---
title: Pleco-style free-form handwriting recognition — library options for the SPA
source: Primary sources — HanziLookup / HanziLookupJS repos and LICENSE files, KanjiCanvas repo, MyScript and Google ML Kit developer docs/terms/pricing, Pleco legal notices and founder statements; community corroboration cited inline
date: 2026-12-11
status: research
---

# Pleco-style free-form handwriting recognition — library options for the SPA

## Question

The current handwriting step (`frontend/src/components/HandwritingQuiz.tsx`) uses `hanzi-writer`'s **quiz** mode: the learner is told which character to draw and must draw each stroke in order, the library validating against that one known character. We want the **Pleco handwriting experience instead** — the learner draws a character any way they like and the app returns ranked candidate characters, without the app telling the recognizer the expected answer. This is a recognition problem, not a stroke-order-checking problem, so it is a different class of library. Question: which library can deliver free-form Simplified + Traditional Chinese recognition inside a React/Vite browser SPA?

## Summary

- **The best free, in-browser path is `HanziLookup` (`gugray/hanzi_lookup`, Rust + WASM, LGPL-3.0).** Its reference data (`mmah.json`) is derived from Make Me a Hanzi's `graphics.txt` — the **same 9,507-character stroke corpus this app already fetches**. It is a substroke **template matcher** (not a trained classifier): arbitrary strokes in, ranked candidates out, no expected answer, runs on-device/offline.
- **The best-accuracy path is MyScript (commercial, cloud or self-hosted through a FastAPI proxy).** ICDAR-2013 top-1 96.87% / top-10 99.67% on online Chinese characters; Simplified + Traditional in one model. Costs money and requires server-side HMAC signing; user ink leaves the device.
- **Google ML Kit Digital Ink is not usable from a web SPA** — it is an Android/iOS mobile SDK with no Web/JS recognizer.
- **Pleco itself does not own its recognizer.** Its handwriting input has always been a licensed third-party engine (Motorola on Palm, then **Hanwang Technology**), neither sublicensable through Pleco nor practical to licence directly (founder-cited floor around $8k/yr).
- **Build-your-own is possible but heavier**: `zinnia` (BSD, dormant, ships no models), `zinnia-tomoe` models (LGPL), `cnn_chinese_hw` (LGPL, active, but you must train it), `ochwpro` (MIT code + ONNX INT8, but CASIA-derived non-commercial weights). Make Me a Hanzi is one canonical trajectory per character, so it is a ready **template bank** but not a training corpus.

**Recommendation:** prototype the client-side `HanziLookup` WASM matcher over the app's existing Make Me a Hanzi medians first (no cost, no server round-trip, no key). Escalate to a MyScript cloud spike through FastAPI only if the matcher proves too weak on messy cursive, and resolve licence questions before either ships (LGPL-3.0 for HanziLookup; a commercial service contract + DPA for MyScript).

## What Pleco actually uses

Pleco's handwriting recognizer is licensed, not built in-house. Pleco's own legal-notice pages credit it directly:

> `Core Modules:`
> `- Hanwang Handwriting Recognizer Copyright © 2003-13 Hanwang Technology Co, Ltd.`

Cited at https://www.pleco.com/manual/android/legal/ (current Android) and https://iphone.pleco.com/manual/30200/legal.html (iOS). The original Palm app (2001) instead used a **Motorola** engine, later replaced — founder Mike Love in a 2014 Tech in Asia interview: it was licensed from Motorola, and "we countered with double their per-unit price but no up-front commitment" (https://www.techinasia.com/mike-love-pleco-interview-chinese-language-learning-iphone-dictionary-app). Stratechery's 2014 profile repeats that the signature Palm feature was "handwriting recognition (licensed from Motorola)" (https://stratechery.com/2014/pleco-building-business-just-app/).

Practical consequence: Hanwang's engine is a B2B licence obtainable only from Hanwang Technology, Pleco cannot sublicense it, and the founder has put the cheapest comparable licence near **$8k/year**, describing the class as "best-in-class, but it's quite expensive" (Chinese-Forums, mikelove, 2011-07-05, https://www.chinese-forums.com/forums/topic/33442-implementing-pleco-like-handwriting-recognition/). That is out of scope for this app. **Matching Pleco's engine exactly is not an option; matching its experience with an open/served recognizer is.**

## Option comparison

| Option | Chinese coverage | Runs in browser SPA? | License | Cost | Maturity | Free-form (no expected answer)? |
| --- | --- | --- | --- | --- | --- | --- |
| **HanziLookup** (Rust→WASM) `gugray/hanzi_lookup` | Simplified + Traditional, 9,507 chars (`mmah.json`) | Yes, built for WASM | LGPL-3.0 | Free | Stable but low activity (last push 2019-05-15) | Yes — template matcher, ranked candidates |
| **HanziLookupJS** (JS) `gugray/HanziLookupJS` | S+T via `mmah.json` 9,507; `orig.json` 10,657 | Yes (plain JS) | **GPL-3.0** (`mmah.json` Arphic-PL) | Free | Dormant (last commit 2019-08-07) | Yes, but sequence-alignment DP tolerates small order/count deviations only |
| **KanjiCanvas** `asdfjkl/kanjicanvas` | Japanese kanji (jōyō ~2,136) + kana, **not** a Chinese set | Yes (plain JS) | MIT **+ required backlink** | Free | Active-ish (2024-07) | Yes — explicitly stroke-order and stroke-number tolerant |
| **tecack** (npm) | Japanese data (KanjiCanvas-based) | Yes (TypeScript) | ISC | Free | New (v0.0.14, 2026-08) | Yes |
| **MyScript iink / iink-ts** | Simplified + Traditional + `zh_Hans`/`zh_Hant`, GB18030 | Yes (recognition is server-side) | Client Apache-2.0; service commercial | Paid (free 2,000-request trial) | Mature, best public Chinese accuracy | Yes |
| **Google ML Kit Digital Ink** | `zh-Hani`, `zh-Hani-CN`, `-HK`, `-TW` | **No — Android/iOS native only** | Free (ML Kit Terms) | Free | Mature (mobile) | Yes |
| **zinnia + zinnia-tomoe** | Chinese models via zinnia-tomoe | Only via abandoned WASM port | BSD (code) + LGPL (Tomoe models) | Free | Dormant (2022) | Yes (SVM, ranked) |
| **cnn_chinese_hw** | Chinese, ONNX export | Yes via ONNX Runtime Web | LGPL-2.1 | Free | Active (2026-11) | Yes, but **you must train it** |
| **ochwpro** | ~7,365 classes, ONNX INT8 | Yes (ORT-Web / WASM demo) | MIT code; **CASIA weights non-commercial** | Free | New (2026-06) | Yes |

## Option detail

### HanziLookup — the recommended free path

`gugray/hanzi_lookup` (https://github.com/gugray/hanzi_lookup) is a Rust + WASM component whose own description is "Free, open-source, browser-based Chinese handwriting recognition". It is LGPL-3.0 and exposes `lookup(strokes, limit)` returning a best-first JSON array of `{hanzi, score}`. Its data is `mmah.json`, derived from Make Me a Hanzi's `graphics.txt` and encoding **9,507 characters**.

The model is a **substroke template matcher**, not a trained classifier: it scores direction, length and normalised centre-position with a skip-penalty sequence alignment (the JS original exposes `DEFAULT_LOOSENESS = 0.15` and a `limit` for ranked results). A substroke in the wrong place counts for less, which gives forgiving free-form matching. It runs entirely on-device with no server round-trip and no API key.

**Why it fits this repo specifically:** the app already fetches per-character stroke data through `useCharacterStrokes` (Make Me a Hanzi-derived, hanzi-writer format). HanziLookup's `mmah.json` is the *same corpus*, so the recognition model and the data the app already ships/loads are the same lineage — no new domain concept, and recognition can run client-side alongside the existing stroke-order feature.

Caveats: it is a sequence-alignment matcher, so it tolerates small stroke-count/order deviations but not arbitrary reordering; it is bounded to its 9,507-character set; and the JVM-era sibling `gugray/HanziLookupJS` is **GPL-3.0** (descended from Jordan Kiang's GPL original) — prefer the Rust/WASM repo under its real LGPL-3.0 and confirm the WASM linking model against this app's distribution before shipping a closed-source product.

### HanziLookupJS — same data, stricter licence

`gugray/HanziLookupJS` (https://github.com/gugray/HanziLookupJS) bundles two data sets: `mmah.json` (9,507 chars, Arphic Public License) and `orig.json` (Kiang's original 10,657 characters / 15,652 entries, variant forms). The library is plain JS (no WASM, no build step for consumers): `dist/hanzilookup.min.js` is ~12 KB; `mmah.json` is ~827 KB and `orig.json` ~1.3 MB. It is a global `HanziLookup` object with an async init (`HanziLookup.init(name, url, cb)`) and a callback `match(analyzedChar, limit, ready)`; there is no npm/ESM entry and no TypeScript types, and its bundled `DrawingBoard` helper pulls in jQuery (skip it and feed your own canvas points). The project is dormant (last commit 2019-08-07) and — importantly — **GPL-3.0**, which is a copyleft blocker for a closed-source SPA. A third-party npm repackage `hanzilookup-js` advertises ISC while rewriting this GPL/LGPL code; treat that licence claim as dubious.

### KanjiCanvas / tecack — MIT, but Japanese data

`asdfjkl/kanjicanvas` (https://github.com/asdfjkl/kanjicanvas) is the strongest **licence** of the free set: MIT plus a required backlink to the repo. It implements stroke-order- and stroke-number-tolerant recognition (reference-pattern matching per Wakahara 1996 + Klein, arXiv 1909.11995) and returns the top 10 candidates. But its `ref-patterns.js` is ~6.7 MB of **Japanese** reference patterns (jōyō ~2,136 kanji + kana), not a Simplified + Traditional Chinese set; an open unmerged PR (#14) offers ~6,000 KanjiVG-derived characters, but you would still have to build a Chinese pattern bank yourself. Pure JS, IIFE global, canvas-id API, no TS types and no destroy/cleanup. The `tecack` npm package is a TypeScript fork that eases React/TS integration, but it still ships Japanese data. Verdict: good engine, wrong data for a Chinese app unless you invest in building the corpus.

### MyScript — best accuracy, commercial

`iink-ts` (https://github.com/MyScript/iinkTS) is an Apache-2.0 TypeScript client usable from any JS framework; recognition itself runs **server-side** (REST or WebSocket to MyScript Cloud, or on-prem MyScript Server). Chinese support is strong: `zh` covers Simplified + Traditional in one model, with `zh_Hans` / `zh_Hant` variants, over "all the Chinese characters (Hanzi) defined in the GB18030 standard" (https://developer.myscript.com/docs/concepts/fundamentals/ink-interpretation/content-types/). Public accuracy evidence is the best of the options: in ICDAR 2013 Vision Objects/MyScript's VO-3 scored **96.87% top-1 / 99.67% top-10** on online Chinese character recognition and 95.03% on online text (https://nlpr.ia.ac.cn/2013papers/gjhy/gh66.pdf).

Cost and privacy are the trade-offs. The free trial is 2,000 requests (dev/test only) and native on-device offers 25 free licences; production and self-host are "contact us" (https://developer.myscript.com/pricing/). In cloud mode MyScript processes user ink to improve its engine (anonymised, retained ≤12 months), temporarily on AWS Oregon then stored in Nantes, France, and the customer must inform users and obtain prior consent (terms: https://github.com/MyScript/interactive-ink-packages-ios/blob/master/LICENSE.txt). Attribution is required ("Powered by MyScript®"). Integration: `iink-ts@5.0.0` is ~605 KB raw / ~150 KB gzip; the **application key may ship but the HMAC key must never reach the browser** — sign server-side (FastAPI) or proxy all recognition. This is the path if accuracy must match Pleco and the budget/privacy cost is acceptable.

### Google ML Kit Digital Ink — not a web option

ML Kit's docs are explicit: "Digital ink recognition works fully offline and is supported on **Android and iOS**", and ML Kit is "a **mobile SDK** ... for Android and iOS apps" (https://developers.google.com/ml-kit/vision/digital-ink-recognition). There is no Web/JS recognizer; an unofficial Capacitor wrapper is also Android/iOS-only with no web implementation. Chinese is supported on-device via the `zh-Hani`, `zh-Hani-CN`, `zh-Hani-HK`, `zh-Hani-TW` model tags (~20 MB per language, downloaded on demand), free under the ML Kit Terms, with ink staying on-device (though performance metrics go to Google). **Conclusion: cannot be used from this React/Vite SPA without shipping a native Android/iOS shell — exclude it.**

### Build-your-own / self-hosted

- **zinnia** (`taku910/zinnia`, https://taku910.github.io/zinnia/): BSD online SVM recognizer taking stroke coordinates and returning n-best ranked characters, but "No recognition models are included", last push 2022 and effectively dormant. Chinese models come from **zinnia-tomoe** (LGPL). An Emscripten WASM port (`yxl/emscripten-zinnia`, BSD-2) proves the browser path but is abandoned since 2018 with a partial charset.
- **Tomoe**: LGPL, C + GLib, 2007-era; not browser-ready directly; today mostly training-data provenance.
- **cnn_chinese_hw** (`mcyph/cnn_chinese_hw`, LGPL-2.1, active): PyTorch CNN over stroke input, ONNX export included, tolerates out-of-order strokes — but "no pre-trained checkpoint ships in the repository ... You must train a model" (it trains on Tomoe + Make Me a Hanzi and excludes CASIA for licence reasons).
- **ochwpro** (`ximeiorg/ochwpro`): ships trained ONNX (FP32/FP16/INT8, ~7,365 classes, ~90.46% top-1, ~1.7M params) with a WASM demo, MIT *code* — but the **weights derive from CASIA-OLHWDB (research/non-commercial)**, so a licence review is mandatory before shipping.
- **PP-OCR** (image OCR via `ibus-qikai`): good, 18k+ chars, but it recognizes a *picture* of the character and loses stroke-order/online-ink information, so it is a worse fit than an online recognizer.

There is no maintained TensorFlow.js **Chinese online** model on npm/Hugging Face; the real models are PyTorch → ONNX (cnn_chinese_hw, ochwpro) or image OCR. TF.js is a runtime, not a model source.

## Why Make Me a Hanzi can serve matching but not training

The app's stroke data (`hanzi-writer-data` / Makemeahanzi `graphics.txt`) gives **one canonical stroke median per character** for ~9,500 characters under the Arphic Public License. That is exactly what HanziLookup encodes into `mmah.json` and matches at runtime — a ready **template bank** for nearest-neighbour recognition. It is *not* a training corpus: one synthetic sample per class with no human variation cannot train a discriminative CNN/Transformer. That is why `cnn_chinese_hw` mixes MMAH with Tomoe's real ink, and why serious classifiers use human stroke corpora (CASIA-OLHWDB/HWDB). So "reuse the data we already have" is feasible **only** for the template-matching route, not for a learned model.

## Architecture notes for this repo

- **Client-side, no backend change (recommended first):** load the HanziLookup WASM module + `mmah.json` in the SPA and call `lookup(strokes, limit)` on the canvas' captured points. No secret, no per-request cost, works offline, and the reference data is the same corpus the app already knows. Watch React StrictMode double-init and the two ~MB data fetches (lazy-load on first handwriting use, cache).
- **Server-side via FastAPI:** either run a learned model (onnxruntime/PyTorch) behind a `/handwriting/recognize` endpoint, or proxy MyScript. For MyScript, the browser posts strokes to FastAPI, which holds the app key + HMAC key, signs the request and calls `https://cloud.myscript.com/api/v4.0/iink/recognize/` with `contentType: "Text"`, `lang: "zh"` (or `zh_Hans`/`zh_Hant`). Never put the HMAC key in the bundle. This also keeps the model out of the JS payload.
- **Interaction shape:** a recognizer returns ranked candidates, so the handwriting step becomes an input/drill ("draw it, pick the match") rather than a pass/fail stroke quiz. Keep the existing `hanzi-writer` stroke-order mode if you want a separate "correct form" drill; the two are complementary, not replacements.

## Recommendation and next step

1. **Spike HanziLookup (WASM) client-side** over the app's existing Make Me a Hanzi medians: capture pointer strokes on the existing 米字格 canvas, call `lookup(strokes, 8)`, render the ranked candidates. Use it to judge whether template matching is good enough for this app's learners before committing.
2. If accuracy on messy handwriting is insufficient, **spike MyScript Cloud through a FastAPI proxy** (server-held keys), using the free 2,000 requests to test messy Simplified + Traditional input, then get production pricing and a DPA.
3. **Skip ML Kit** for the web SPA (native-only), and treat build-your-own (ochwpro / cnn_chinese_hw / zinnia) as a later option gated on a licence review of the CASIA-derived weights and a real training corpus.
4. Resolve licence before shipping: **LGPL-3.0** (HanziLookup) linking model for a closed-source product, or a **commercial MyScript contract** with the required "Powered by MyScript®" attribution.

## Community sources

- `author`: mikelove (Pleco founder)
  `venue`: discourse (plecoforums.com)
  `date`: 2004-10-30
  `permalink`: https://www.plecoforums.com/threads/how-about-this.109/
  Claim summary: Pleco licensed its recognizer from another company and is contractually constrained from competing with it; cannot sublicense.

- `author`: mikelove (Pleco founder)
  `venue`: discourse (chinese-forums.com)
  `date`: 2011-07-05
  `permalink`: https://www.chinese-forums.com/forums/topic/33442-implementing-pleco-like-handwriting-recognition/
  Claim summary: Pleco licenses from Hanwang; "best-in-class, but it's quite expensive"; cheapest comparable licence around $8k/year.

- `author`: mikelove (Pleco founder)
  `venue`: discourse (chinese-forums.com)
  `date`: 2016-07-25
  `permalink`: https://www.chinese-forums.com/forums/topic/52060-good-recommendations-for-chinese-writing-tablet/page/2/
  Claim summary: The free pad uses an older engine (2004, Palm-era); the paid add-on is a decade newer and covers ~twice the characters.

- `author`: Xime author (blog)
  `venue`: medium (blog.ximei.me)
  `date`: 2026-06-28
  `permalink`: https://blog.ximei.me/blog/en/2026/0627-storke-in-xime/
  Claim summary: StrokeTransformer ONNX weights ~6 MB, ~90% val accuracy, "usable but far from great", with a Rust/candle WASM demo.
