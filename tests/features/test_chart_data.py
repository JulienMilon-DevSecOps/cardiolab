"""Chart data without matplotlib: power_spectrum and poincare_points (#73)."""

from __future__ import annotations

import json
import subprocess
import sys

import numpy as np
import pytest

from cardiolab.datasets import load_sample
from cardiolab.features import (
    FREQUENCY_BANDS,
    SPECTRUM_METHODS,
    PoincarePoints,
    PowerSpectrum,
    frequency_domain,
    poincare_points,
    power_spectrum,
    sd1,
    sd2,
    sd_ratio,
)
from cardiolab.signals.rr import RRSeries

SAMPLES = [("resting", i) for i in range(6)] + [("orthostatic", 0)]


@pytest.fixture(params=SAMPLES, ids=lambda s: f"{s[0]}-{s[1]}")
def sample(request):
    """Every recording shipped with the package."""
    protocol, index = request.param
    return load_sample(protocol, index)


# ======================
# power_spectrum
# ======================


class TestPowerSpectrum:
    """The spectrum frequency_domain() integrates."""

    @pytest.mark.parametrize("method", SPECTRUM_METHODS)
    def test_band_powers_equal_frequency_domain(self, sample, method):
        """VLF, LF and HF from the spectrum equal those of frequency_domain()."""
        spectrum = power_spectrum(sample, method=method)
        metrics = frequency_domain(sample, method=method)
        for band in ("VLF", "LF", "HF"):
            assert spectrum.band_power(band) == metrics[band]
        assert spectrum.band_powers == {b: metrics[b] for b in ("VLF", "LF", "HF")}

    def test_options_are_forwarded(self):
        """Welch segment length and AR order change the spectrum like frequency_domain."""
        rr = load_sample("resting", 1)
        for kwargs in (
            {"method": "welch", "window_sec": 64.0},
            {"method": "ar", "order": 8},
        ):
            assert (
                power_spectrum(rr, **kwargs).band_power("LF")
                == frequency_domain(rr, **kwargs)["LF"]
            )

    def test_default_is_lomb(self):
        """Same default method as frequency_domain()."""
        assert power_spectrum(load_sample("resting")).method == "lomb"

    def test_content(self):
        """Frequencies, PSD of the same length, band limits."""
        spectrum = power_spectrum(load_sample("resting"))
        assert isinstance(spectrum, PowerSpectrum)
        assert spectrum.freqs.shape == spectrum.psd.shape
        assert np.all(np.diff(spectrum.freqs) > 0)
        assert np.all(spectrum.psd >= 0)
        assert spectrum.bands == FREQUENCY_BANDS
        assert spectrum.bands == {
            "VLF": (0.003, 0.04),
            "LF": (0.04, 0.15),
            "HF": (0.15, 0.40),
        }

    def test_bands_are_a_copy(self):
        """Changing a spectrum's bands does not change the package constants."""
        spectrum = power_spectrum(load_sample("resting"))
        spectrum.bands["HF"] = (0.0, 1.0)
        assert FREQUENCY_BANDS["HF"] == (0.15, 0.40)

    def test_unknown_method(self):
        """An unknown method raises ValueError."""
        with pytest.raises(ValueError, match="Unknown method"):
            power_spectrum(load_sample("resting"), method="fft")

    def test_unknown_band(self):
        """An unknown band raises ValueError."""
        with pytest.raises(ValueError, match="Unknown band"):
            power_spectrum(load_sample("resting")).band_power("ULF")

    def test_to_dict_is_json(self):
        """The dict goes through json.dumps; fmax trims the frequencies only."""
        spectrum = power_spectrum(load_sample("resting"))
        data = spectrum.to_dict(fmax=0.4)
        json.dumps(data)
        assert max(data["freqs"]) <= 0.4
        assert len(data["freqs"]) == len(data["psd"]) < len(spectrum.freqs)
        assert data["bands"]["LF"] == [0.04, 0.15]
        assert data["band_powers"] == spectrum.band_powers
        assert len(spectrum.to_dict()["freqs"]) == len(spectrum.freqs)


# ======================
# poincare_points
# ======================


class TestPoincarePoints:
    """The Poincaré cloud with SD1, SD2 and its centre."""

    def test_sd1_sd2_equal_features(self, sample):
        """SD1 and SD2 equal sd1() and sd2(); the ratio equals sd_ratio()."""
        points = poincare_points(sample)
        assert points.sd1 == sd1(sample)
        assert points.sd2 == sd2(sample)
        assert points.ratio == pytest.approx(sd_ratio(sample))

    def test_points_and_center(self):
        """Pairs of consecutive intervals; centre = their means."""
        rr = RRSeries([800.0, 820.0, 790.0, 810.0])
        points = poincare_points(rr)
        assert isinstance(points, PoincarePoints)
        assert list(points.rr_n) == [800.0, 820.0, 790.0]
        assert list(points.rr_n1) == [820.0, 790.0, 810.0]
        assert points.center == pytest.approx((803.333, 806.667), abs=1e-3)

    def test_flat_series(self):
        """No variability: SD1 = SD2 = 0, the ratio is NaN, None in JSON."""
        points = poincare_points(RRSeries([800.0] * 10))
        assert points.sd1 == points.sd2 == 0.0
        assert np.isnan(points.ratio)
        assert points.to_dict()["ratio"] is None

    def test_to_dict_is_json(self):
        """The dict goes through json.dumps, one pair per interval but the last."""
        rr = load_sample("resting")
        data = poincare_points(rr).to_dict()
        json.dumps(data)
        assert len(data["rr_n"]) == len(data["rr_n1"]) == len(rr.intervals) - 1
        assert data["sd1"] == sd1(rr)
        assert len(data["center"]) == 2


def test_no_matplotlib_import():
    """The chart data come without loading matplotlib."""
    code = (
        "import sys\n"
        "from cardiolab.features import power_spectrum, poincare_points\n"
        "from cardiolab.datasets import load_sample\n"
        "rr = load_sample('resting')\n"
        "power_spectrum(rr).to_dict(); poincare_points(rr).to_dict()\n"
        "assert 'matplotlib' not in sys.modules, 'matplotlib imported'\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)  # noqa: S603 — fixed code
