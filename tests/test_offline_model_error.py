"""With the stem lexicon not cached and the Hub out of reach, the plugin raises
ModelUnavailableError naming the lexicon. It does not read the text without it."""
import os
import subprocess
import sys

import pytest

SCRIPT = """
from arbtok import ModelUnavailableError
from arbtok.plugin import ArbtokG2PPlugin
try:
    print("IPA", ArbtokG2PPlugin().transcribe("ذهب الولد إلى المدرسة"))
except ModelUnavailableError as exc:
    print("RAISED", isinstance(exc, ValueError), exc)
"""

HUB_VARIABLES = ("HF_HUB_OFFLINE", "HF_ENDPOINT", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "HF_DATASETS_OFFLINE")


@pytest.mark.timeout(600)
@pytest.mark.parametrize("network", [{"HF_HUB_OFFLINE": "1"}, {"HF_ENDPOINT": "http://127.0.0.1:9"}],
                         ids=["offline", "unreachable"])
def test_a_lexicon_that_cannot_be_fetched_raises(tmp_path, network):
    env = {k: v for k, v in os.environ.items() if k not in HUB_VARIABLES}
    env.update(HF_HOME=str(tmp_path / "hf"), XDG_CACHE_HOME=str(tmp_path / "cache"), **network)
    result = subprocess.run([sys.executable, "-c", SCRIPT], env=env, capture_output=True,
                            text=True, timeout=540)
    assert result.stdout.startswith("RAISED True "), result.stdout + result.stderr
    assert "TigreGotico/arabic-stem-lexicon" in result.stdout
    assert "'ar-stems.tsv'" in result.stdout
    assert "revision 05a7734e5ff20a567820f7134e1414a4b2daaa87" in result.stdout
    assert "revision=" in result.stdout


def test_the_error_names_the_revision_and_how_to_pass_another(monkeypatch):
    import huggingface_hub
    from huggingface_hub.utils import LocalEntryNotFoundError

    from arbtok import ModelUnavailableError
    from arbtok.lexicon import resolve_source

    def refuse(*args, **kwargs):
        raise LocalEntryNotFoundError("offline")

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", refuse)
    with pytest.raises(ModelUnavailableError) as raised:
        resolve_source("hf://org/name/file.tsv", "abc123")
    assert "revision abc123" in str(raised.value)
    assert "StemLexicon(source, revision=...)" in str(raised.value)
    assert "hf://org/name/file.tsv@<commit>" in str(raised.value)


def test_an_id_can_carry_its_revision(monkeypatch):
    import huggingface_hub

    from arbtok.lexicon import resolve_source

    seen = {}
    monkeypatch.setattr(huggingface_hub, "hf_hub_download",
                        lambda repo, filename, **kw: seen.update(repo=repo, filename=filename, **kw) or "/c/f")
    resolve_source("hf://org/name/dir/file.tsv@abc123")
    assert seen == {"repo": "org/name", "filename": "dir/file.tsv", "repo_type": "dataset",
                    "revision": "abc123"}
