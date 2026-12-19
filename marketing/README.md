# Operationalyst marketing toolkit

Shared by the content agents (LinkedIn, Instagram, Facebook, YouTube). Agents prepare;
the founder posts until each platform's API access is approved and connected.

| File | What it is |
| --- | --- |
| `brand.json` | Palette, fonts, formats (square, portrait, story, landscape) and IST posting windows |
| `guardrails.md` | The only facts agents may use, and what they must never claim. Read it first |
| `render.py` | `python -m marketing.render spec.json --out <dir>`: PNG cards, carousel PNGs + PDF (LinkedIn document post), silent 1080x1920 MP4 (Reels, Shorts) |
| `check_claims.py` | `python -m marketing.check_claims caption.txt`: flags invented results, rankings, savings claims, missing "synthetic" or "check with your CA" |

Daily flow for each agent:
1. Read `guardrails.md` and `brand.json`; pick today's posts from the content calendar and the platform's slots.
2. Write captions to text files; run `check_claims.py` on each and fix every flag.
3. Write a render spec and run `render.py`; look at every PNG before sending.
4. Send the founder one email per platform: "<Platform> posts ready for <date>", with each post's time slot, caption, hashtags and the rendered files attached.

Rendered files are client-free marketing material, but keep them out of git (`marketing_out/` is ignored).
