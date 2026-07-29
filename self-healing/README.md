# Yokai self-healing extension pipeline

A working prototype of the **detect → classify → repair → validate → publish** loop
for manga-source extensions, plus an honest map of what it can and can't fix.

This was built and tested against the real repos:
- App: [`null2264/yokai`](https://github.com/null2264/yokai) (Kotlin, Apache-2.0, Mihon/Tachiyomi fork)
- Extensions: [`keiyoushi/extensions-source`](https://github.com/keiyoushi/extensions-source) (Kotlin + Gradle, 545 sources)

## The correction that reshapes the plan

The original plan assumed *"HTTP 500 = the site changed its HTML = AI rewrites the CSS
selector."* That conflates failures that are actually distinct. Verified live during
this build:

| # | Class | Live example we hit | AI selector-repair fixes it? |
|---|-------|---------------------|------------------------------|
| 1 | `SERVER` | HTTP 5xx from the site | ❌ retry only |
| 2 | `CLOUDFLARE` | 403/503 + `server: cloudflare` + challenge | ❌ app-side (WebView/TLS) |
| 3 | `AUTH_TOKEN` | MangaFire → `403 {"message":"Missing token"}` (see its `VrfSigner.kt`) | ⚠️ reverse-engineer JS |
| 4 | `PARSE_LAYOUT` (HTML) | JSoup `select()` returns nothing on HTTP 200 | ✅ **yes** |
| 5 | `PARSE_LAYOUT` (JSON) | DTO field renamed, 200 but empty | ⚠️ partial (DTO/endpoint) |

Consequences baked into this code:
- **Detection is output-shape based, not status-code based.** A layout change returns
  `200 OK`; a status check would call it healthy. The detector asserts the *response
  shape* and only then reports OK.
- **The resolver refuses classes 1–3.** No selector edit fixes a down server, a
  Cloudflare wall, or a token scheme — the resolver says so instead of hallucinating a fix.
- **Nothing is committed on the model's say-so.** Candidates pass a structural gate and
  (in CI) a real Gradle build before a *draft PR* is opened for human review.

## Files

| File | Role | Runs without Android SDK? |
|------|------|---------------------------|
| `detector.py` | Fetch each source's endpoints, classify OK / failure-class | ✅ (JSON); HTML needs `lxml` |
| `sources.json` | Per-source health checks + `kt_file` path | — |
| `capture_evidence.py` | Grab the live response body as LLM evidence | ✅ |
| `groq_resolver.py` | Source-type-aware Groq call → writes `<file>.candidate` (never commits) | ✅ |
| `validate.py` | Structural safety gate on the candidate (anti-truncation, package/class/braces) | ✅ |
| `parse-harness/` | **Authoritative** validator: runs the source's real parse against the live site on a plain JVM, asserts non-empty (exit 0/1) | ✅ (JDK, no Android) |
| `heal.py` | **End-to-end orchestrator**: detect → window evidence → Groq repair (with feedback) → validate → gate → retry, or revert. Never ships a fix that fails the gate | ✅ |
| `.github/workflows/self-healing.yml` | Cron → detect → repair matrix → build → **harness gate** → draft PR | — |

## Proven so far (actually executed)

```
$ python3 detector.py --config sources.json
mangadex   popular  200  OK           json shape present
mangafire  popular  403  AUTH_TOKEN   Missing token.        <- manual (correctly NOT sent to AI)
```
- `capture_evidence.py` pulled 74 KB of live JSON from MangaDex's API.
- `validate.py` accepts a legit edit (exit 0) and rejects a truncated candidate (exit 1).
- `groq_resolver.py` refuses `AUTH_TOKEN`/`CLOUDFLARE`/`SERVER` and builds a correct
  source-type-aware prompt for `PARSE_LAYOUT` (verified with `--dry-run`).

### Full loop closed end-to-end (real Groq inference, live site)

Broke MangaPill's popular selector (`.grid` → `.grid-STALE`), then ran the loop:
1. Harness **detected** it: `popular FAIL (0 items)`, exit 1.
2. Groq **attempt 1** — over-reached (also changed the shared title helper). Gate
   **REJECTED**: popular `NullPointerException`, and `latest` titles became `#1/#49`
   (garbage). A status-code/"did it commit" check would have shipped this; the harness
   didn't.
3. Groq **attempt 2** (with failure feedback) — surgical but wrong selector. Gate
   **REJECTED** (NPE).
4. Groq **attempt 3** (with NPE + structural feedback) — `div:has(h4:contains(Trending))
   > div.grid > div:not([class])`. Gate **PASSED**: popular 10, latest 120, exit 0.

The AI needed three tries; the gate caught two bad fixes before accepting the good one.
`heal.py` automates exactly this (retry-with-feedback; reverts if it can't heal) — and
with the tightened "minimal-change" prompt from that round, the automated run converged
on **attempt 1**:
```
$ python3 heal.py --source mangapill --file .../MangaPill.kt --type html \
      --url https://mangapill.com/ --keyword Trending
[detect] BROKEN: popular FAIL (0 items)
[evidence] 11800 bytes windowed around 'Trending'
[validate] structural PASS
[gate] PASS — healed on attempt 1. Keeping fix.      # exit 0
```

## Still TODO (the honest remaining work)

1. ~~**Authoritative parse validation**~~ ✅ **DONE** — see `parse-harness/`. It runs a
   source's real parse against the live site on a plain JVM and asserts non-empty
   (exit 0/1). Proven on **unmodified repo sources of both families**: MangaPill
   (classic `HttpSource`) and WeebCentral (`KeiSource` suspend) both PASS on live data;
   `demo-broken` (stale selector) FAILS with exit 1. The `KeiSource` base + `keiyoushi.*`
   shims are reusable across the KeiSource family (most of the repo). Remaining breadth:
   a few sources need extra `android.*` shims or `Injekt` registrations (documented).
2. **Canary/Kotlin selector coupling**: for HTML sources the canary selectors live in
   `sources.json`, separate from the `.kt`. The harness removes the need for this to be
   authoritative (it runs the real `.kt`), but the cheap canary still duplicates selectors.
3. **versionCode bump** in each source's `build.gradle` on promotion.

## Setup

```bash
# 1. Detect (local, no key needed)
cd self-healing
python3 detector.py --config sources.json

# 2. Get a candidate fix for a broken HTML source (needs a key)
export GROQ_API_KEY=...
python3 capture_evidence.py --source <id> --repo-root ../extensions-source \
    --out evidence.txt --kt-out kt.txt --type-out ty.txt
python3 groq_resolver.py --file "$(cat kt.txt)" --type "$(cat ty.txt)" \
    --evidence evidence.txt --verdict PARSE_LAYOUT
python3 validate.py --original "$(cat kt.txt)" --candidate "$(cat kt.txt).candidate"

# 3. CI: add GROQ_API_KEY as a repo secret; the workflow runs every 6h.
```

## How this maps to the two-app plan

- **Use your own extensions with stock Yokai — no app fork needed.** `ExtensionApi`
  loads repos from an in-app database (`getExtensionRepo.getAll()`) and fetches
  `$repoBaseUrl/index.min.json`. Add your repo URL in *Settings → Extension repos*.
- **Fork Yokai only for network hardening.** The Cloudflare logic lives in
  `core/main/src/androidMain/kotlin/eu/kanade/tachiyomi/network/interceptor/CloudflareInterceptor.kt`
  (hidden-WebView challenge solve + `cf_clearance` harvest). This is class #2 above and
  will need occasional manual attention no matter what — AI does not fix it.
- **Prune Keiyoushi to your sources.** 545 dirs under `src/`; delete all but yours,
  keep any shared bases in `lib-multisrc`, build per-source APKs, publish `index.min.json`.
- **APK builds belong in CI** (`android-actions/setup-android`). No Android SDK is
  required for the detection/repair loop above.
```
