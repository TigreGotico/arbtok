import subprocess
import sys


def test_supported_lects_emits_no_deprecation_warning():
    code = "import arbtok; assert len(arbtok.supported_lects()) > 30"
    subprocess.run([sys.executable, "-W", "error::DeprecationWarning", "-c", code], check=True)
