"""Draw docs/img/lect-benchmark.png: WER (the headline) and PER of each lect for the two arbtok arms and espeak-ng.

Run from the repo root: python docs/img/plot_lect_benchmark.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))
from plot_style import save  # noqa: E402

lects = json.loads((ROOT / "benchmarks" / "lect_results.json").read_text(encoding="utf-8"))["lects"]
codes = sorted(lects, key=lambda c: (lects[c]["arbtok_diac"]["wer"], lects[c]["arbtok_diac"]["per"]))
ARMS = (("arbtok_diac", "arbtok, diacritized"), ("arbtok_undiac", "arbtok, bare"),
        ("espeak", "espeak-ng (MSA voice)"))


data = {"lects": codes,
        "metrics": {m: {key: [lects[c][key][m] if lects[c][key] else None for c in codes] for key, _ in ARMS}
                    for m in ("wer", "per")}}


def draw(fig, theme, data):
    axes = fig.subplots(1, 2, sharey=True)
    y = range(len(data["lects"]))
    for ax, (m, name) in zip(axes, (("wer", "WER"), ("per", "PER"))):
        for colour, (key, label) in zip(theme["series"], ARMS):
            points = [(v, i) for i, v in zip(y, data["metrics"][m][key]) if v is not None]
            ax.scatter([v for v, _ in points], [i for _, i in points], s=22, color=colour, label=label, zorder=3)
        ax.set_xlim(0, None)
        ax.set_xlabel(f"{name} against the o2i Arabic TTS gold (lower is better)", fontsize=8)
        ax.set_title(f"{name} by lect", fontsize=9)
        ax.grid(axis="y", visible=False)
    axes[0].set_yticks(list(y), data["lects"], fontsize=7)
    axes[0].invert_yaxis()
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside lower center", ncol=3, fontsize=8, frameon=False)


save(str(ROOT / "docs" / "img" / "lect-benchmark"), draw, data, width=10, height=7.5)
