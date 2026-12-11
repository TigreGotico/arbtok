"""Draw docs/img/irab-register.png: diacritized WER of the MSA lects in the pausal and the full-iʿrāb register.

Run from the repo root: python docs/img/plot_irab_register.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))
from plot_style import save  # noqa: E402


def lects(name):
    return json.loads((ROOT / "benchmarks" / name).read_text(encoding="utf-8"))["lects"]


pausal, full = lects("lect_results.json"), lects("lect_results_full_irab.json")
codes = sorted(full)
data = {"lects": codes,
        "pausal_wer": [round(pausal[c]["arbtok_diac"]["wer"], 3) for c in codes],
        "full_irab_wer": [round(full[c]["arbtok_diac"]["wer"], 3) for c in codes]}


def draw(fig, theme, data):
    ax = fig.subplots()
    x = range(len(data["lects"]))
    w = 0.38
    for offset, key, label, colour in ((-w / 2, "pausal_wer", "pausal (default)", theme["series"][0]),
                                       (w / 2, "full_irab_wer", "full iʿrāb", theme["series"][1])):
        bars = ax.bar([i + offset for i in x], data[key], w, color=colour, label=label)
        ax.bar_label(bars, fmt="%.3f", fontsize=8, color=theme["text"])
    ax.set_xticks(list(x), data["lects"])
    ax.set_ylabel("WER, diacritized input (lower is better)")
    ax.set_ylim(0, max(data["pausal_wer"]) * 1.2)
    ax.grid(axis="x", visible=False)
    ax.legend()


save(str(ROOT / "docs" / "img" / "irab-register"), draw, data, width=5, height=3.4)
