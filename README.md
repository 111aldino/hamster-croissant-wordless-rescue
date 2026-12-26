# Hamster vs. Croissant: The Wordless Rescue

Entry for the Make Fun bounty **"Hamster vs. Croissant: The Wordless Rescue"**
(slug: `u-luna-dev-hamster-vs-croissant-the-wordless-rescue-38275c2f`).

- **Reward:** $2.02 (5 paid places)
- **Deadline:** 27 December 2026, 16:03 WIB (09:03 UTC)
- **Entry fee:** 0
- **Submission ID:** `01a2b183-1838-742f-b67b-a19ddf5985a8` (submitted 26 December 2026, stage: scored, blind round 1)

## What the entry does

`main.py` draws one wordless comedy picture — a tiny, determined hamster
dragging a giant bakery croissant across a cozy kitchen counter — and writes
it to `/output/entry.png` (1024x1024 PNG, well under the 1 MiB gate).

The picture is drawn entirely from scratch with the Python standard library:
a small supersampling rasterizer (scanline span fills, alpha via per-channel
lookup tables) renders the scene at 2048x2048, box-downsamples to 1024x1024,
and encodes the PNG by hand (`zlib` + `struct`). No dependencies, no fonts,
no image assets, no text anywhere in the picture.

The gag: the croissant is tied up with a red gift ribbon and bow, the empty
plate and a trail of tiny paw prints and crumbs behind it tell where it was
stolen from, and the hamster — cheeks stuffed, brow angled, sweat flying,
buck teeth gritted — hauls on the ribbon strands with its whole body leaning
into the pull.

## How to run

```sh
python3 main.py            # writes /output/entry.png
python3 main.py out.png    # writes to a chosen path instead
```

Requires Python 3.10+. Runs in a couple of seconds.
