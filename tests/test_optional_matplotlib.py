"""matplotlib is optional: only cardiolab.visualization needs it (#82)."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

_PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"

# A None entry in sys.modules makes `import matplotlib` fail as if not installed.
_BLOCK = "import sys; sys.modules['matplotlib'] = None\n"


def _run(code: str) -> subprocess.CompletedProcess:
    """Run ``code`` in a new interpreter where matplotlib cannot be imported."""
    return subprocess.run(  # noqa: S603 — fixed code
        [sys.executable, "-c", _BLOCK + code], capture_output=True, text=True
    )


def test_core_works_without_matplotlib():
    """The package and the modules used by an API need no matplotlib."""
    result = _run(
        "import cardiolab, cardiolab.analytics, cardiolab.database\n"
        "import cardiolab.sensors_tools, cardiolab.io, cardiolab.labels\n"
        "import cardiolab.reporting\n"
        "from cardiolab.datasets import load_sample\n"
        "features = cardiolab.resting_hrv(load_sample('resting'))\n"
        "cardiolab.readiness_components(features, cardiolab.Baseline())\n"
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "module", ["cardiolab.visualization", "cardiolab.visualization.resting_plots"]
)
def test_visualization_says_what_to_install(module: str):
    """The error gives the command to run, for the package and its modules."""
    result = _run(f"import {module}\n")
    assert result.returncode != 0
    assert 'pip install "cardiolab[plots]"' in result.stderr.splitlines()[-1]


def test_declared_dependencies():
    """Matplotlib comes with the plots and analysis extras only."""
    with _PYPROJECT.open("rb") as f:
        project = tomllib.load(f)["project"]
    assert not any("matplotlib" in d for d in project["dependencies"])
    with_matplotlib = {
        extra
        for extra, dependencies in project["optional-dependencies"].items()
        if any("matplotlib" in d for d in dependencies)
    }
    assert with_matplotlib == {"plots", "analysis"}
