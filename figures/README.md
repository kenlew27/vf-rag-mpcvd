# Figures

Publication-quality figures for *Verification-first retrieval-augmented generation
for trustworthy decision support in MPCVD diamond growth* (Digital Discovery, RSC).

All figures are 600 DPI TIFF, B&W/greyscale.

## Figure Inventory

| File | Description | Section |
|:-----|:------------|:--------|
| `figure_1.tiff` | Six-stage verification-first pipeline architecture | §2.1 |
| `figure_2.tiff` | Verification and retry loop flowchart | §2.3 |
| `figure_3.tiff` | Stage-decomposed evaluation (primary metric per stage) | §4.1 |
| `figure_4.tiff` | System ablation: verifier + retry contributions | §4.2 |
| `figure_5.tiff` | Atomic-claim action accuracy by gold-label status | §4.2 |
| `figure_6.tiff` | Score distribution across three evaluation dimensions | §4.4 |
| `figure_7.tiff` | Worked end-to-end MPCVD example (verification & retry) | §4.4 |

## SHA-256 Integrity Hashes

Generated: 2026-09-25 (Figs. 1–3, 5) and 2026-12-20 (Figs. 4, 6, 7), TIFF 600 DPI versions

| File | SHA-256 |
|:-----|:--------|
| `figure_1.tiff` | `9388190977f50c8757f139198afb8494d7ef3b0f385f2133ae4f05abe887999a` |
| `figure_2.tiff` | `b0b03d4639844009a2f43d06eaeb55d9c2df0e2f78666921d167adcf1bf12910` |
| `figure_3.tiff` | `bfec98d80331e5aff0a95ce47cc613d8fa81462150e477f2606b3272dbde1cdc` |
| `figure_4.tiff` | `9b66aa71a6387754607df8bfd8a6803c4d8090f717fbf2faed72ffa5e01c1a9c` |
| `figure_5.tiff` | `ccbe50c4bfcaf63c24c831f8e52daf1ceb5ce81fe149c374b53c4473494a471e` |
| `figure_6.tiff` | `8b29bd7a93792f3dbdb8039a0b8da6f75c6813b9f3b7a8369d5e3f4db7a22552` |
| `figure_7.tiff` | `390fb9174b39c42e7d0411a5d9c1043fc36783cd5df5938f3b3e2e533ed72831` |

Verify integrity with:

```bash
python -c "import hashlib,pathlib;[print(f.name,hashlib.sha256(f.read_bytes()).hexdigest()) for f in sorted(pathlib.Path('figures').glob('*.tiff'))]"
```
