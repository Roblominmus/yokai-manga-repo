# parse-harness — the authoritative parse validator

Runs a Tachiyomi/Keiyoushi extension source's **real parse logic against the live
site** on a plain JVM (no Android SDK, no emulator) and asserts the output is
non-empty and well-shaped. This is the trustworthy gate the self-healing pipeline
was missing: the Python canary (`../detector.py`) is a cheap tripwire; *this* is
proof that a source actually parses.

## Why it works without Android

A source's parse path is near-pure: `popularMangaRequest(page)` builds an OkHttp
`Request`; `popularMangaParse(response)` turns a `Response` into models. Neither does
network I/O — the base class does. So the harness supplies a **real JVM
implementation of the `eu.kanade.tachiyomi.*` "extensions-lib" API** (the upstream
lib is a compile-only stub whose methods throw), executes the request with a real
OkHttp client, calls the parse, and asserts.

```
src/main/kotlin/
  eu/kanade/tachiyomi/
    source/            Source, CatalogueSource, ConfigurableSource
    source/online/     HttpSource, ParsedHttpSource   (real bodies; signatures match the stub)
    source/model/      SManga, SChapter, Page, MangasPage, Filter, FilterList
    network/           GET/POST, NetworkHelper, RxJava bridge, parseAs
    util/              asJsoup
  uy/kohesive/injekt/  minimal Injekt DI shim
  harness/
    DemoSource.kt      a REAL ParsedHttpSource (mangapill) + a deliberately-STALE variant
    Runner.kt          instantiate -> live request -> parse -> assert -> exit 0/1
    AndroidShims.kt    tiny stand-ins for android.* types that leak into the API
```

## Proven (actually executed on live data)

Both source families in the repo validate — **unmodified** sources, live sites:

```
$ ./gradlew run --args="mangapill"      # REAL repo source, classic HttpSource
source: MangaPill (en)  id=8448310129093543312
  PASS  popular  10 items    e.g. Berserk | One Piece | Kingdom          # live "Trending"
  PASS  latest   120 items   e.g. Toumei na Yoru ni Kakeru Kimi to...
RESULT: PASS — source parses live data correctly        # exit 0

$ ./gradlew run --args="weebcentral"    # REAL repo source, KeiSource suspend API
source: Weeb Central (en)  id=2131019126180322627
  PASS  popular  32 items    e.g. One Piece | Blue Lock | Hunter x Hunter
  PASS  latest   32 items    e.g. The Youngest Son of the Eunhae Merchant Group | ...
RESULT: PASS — source parses live data correctly        # exit 0

$ ./gradlew run --args="demo-broken"    # built-in source with a deliberately STALE selector
  FAIL  popular  popular.mangas produced 0 non-empty items (parse failed / layout changed)
RESULT: FAIL — 2 check(s) produced no data               # exit 1
```

Green on a working selector, **red on a stale one** — the discrimination that gates
an AI fix. (`--args="demo"` runs a built-in authored source; useful as a smoke test.)

## Running it

```bash
# This machine only has a JRE, so a portable JDK was fetched to ../../jdk21 and
# gradle.properties points org.gradle.java.home at it. On a normal box with a JDK
# (or GitHub Actions), delete that line and just run:
./gradlew run --args="demo"          # PASS, exit 0
./gradlew run --args="demo-broken"   # FAIL, exit 1
```

## Role in the pipeline (authoritative gate)

The self-healing flow is: `detector.py` (canary) → `groq_resolver.py` (candidate) →
`validate.py` (structural) → **this harness (does it actually parse?)** → open PR.
A repaired source is only trustworthy once this returns exit 0.

## Importing a REAL repo source (both families supported)

```bash
bash import_source.sh ../../extensions-source/src/en/<name>   # copies .kt tree, flags android.* imports
# add a runnable subclass in harness/RealSources.kt supplying name/lang/baseUrl
# (these are normally injected by @Source/KSP from the Gradle source{} DSL), then
# register it in Runner.kt's `sources` map and:
./gradlew run --args="<name>"
```

`import_source.sh` refreshes only the specific source, so many can coexist.

The `keiyoushi.*` shim layer needed by real sources is built (`src/main/kotlin/keiyoushi/`):
- `annotation/Source` — SOURCE-retention no-op (KSP marker).
- `network/get` — suspend `OkHttpClient.get(url)` used by KeiSource sources.
- `network/rateLimit` — passthrough builder extension.
- `source/KeiSource` — the newer base; bridges the suspend `getX` API onto
  HttpSource's RxJava `fetch*` so the same runner validates it.
- `model/SMangaUpdate` — the 1.6 update holder.

Both proven with unmodified sources: **MangaPill** (classic `HttpSource`) and
**WeebCentral** (`KeiSource` suspend). Remaining nuance: sources that use
`android.net.Uri`/`android.util.Base64` need those added to `AndroidShims`; sources
needing `Injekt.get<Application>()`/preferences need those registered (both are small,
documented extension points). The built-in `DemoSource` shows the classic
`ParsedHttpSource` shape and the STALE-selector failure case.
