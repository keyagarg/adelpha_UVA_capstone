"""Runs the group's denoising methods (denoise_common.py) on an RF spin-echo scan."""

import json
from pathlib import Path

import numpy as np

from common.constants import mri4all_taskdata
import external.seq.adjustments_acq.config as cfg
from sequences.common.denoise_common import smooth, wiener

# Settings per method: best.json / the defaults in denoise_common.run(), except "wiener",
# which uses wiener()'s own defaults (17 taps, alpha 0.3) so it differs from "wiener_best".
METHODS = {
    "wiener": dict(refs=True, taps=17, alpha=0.3),               # 01 regularized multichannel Wiener
    "gaussian": dict(refs=False, sigma=0.75),                     # 02 Gaussian smoothing
    "direct": dict(refs=True, gains=[1, 1, 1]),                   # 03 direct noise subtraction
    "hybrid": dict(refs=True, taps=1, alpha=3, sigma=0.75),       # 04 Wiener + Gaussian smoothing
    "wiener_best": dict(refs=True, taps=1, alpha=1),              # 05 best Wiener FIR (grid search)
}


def echo_start(n):
    """First echo sample, the same default as denoise_common.run(). Wiener calibrates before it."""
    return 180 if n == 512 else round(0.342 * n)


def check_emi_recording(method):
    """Stop the scan before it runs if this method needs EMI data and none will be recorded."""
    if not METHODS[method]["refs"]:
        return  # Gaussian smoothing works without EMI channels
    boards = cfg.scan_boards("rf_se") or {}
    found = sum(len(board.get("emi_channels", ())) for board in boards.values())
    if found != 3:
        raise RuntimeError(
            "This denoise method needs EMI data: turn on Settings > Record EMI during scans "
            f"and mark 3 receivers as EMI (found {found})"
        )


def load_emi_refs(working_folder):
    """The 3 EMI receivers run_pulseq saved, as columns in z, xy1, xy2 order
    (board 0 RX1, board 1 RX0, board 1 RX1, as in benchmark.py)."""
    rawdata = Path(working_folder) / mri4all_taskdata.RAWDATA
    manifest = rawdata / "raw_channels.json"
    if not manifest.exists():
        raise RuntimeError("This denoise method needs EMI data: turn on Settings > Record EMI during scans")
    emi = [c for c in json.loads(manifest.read_text())["channels"] if c["role"] == "emi"]
    if len(emi) != 3:
        raise RuntimeError(f"This denoise method needs 3 EMI receivers, found {len(emi)}")
    emi.sort(key=lambda c: (int(c["board"]), c["channel"]))
    return np.column_stack([np.load(rawdata / c["file"]) for c in emi]).astype(np.complex128)


def denoise(method, rxd_rs, working_folder):
    """Denoise each average separately. rxd_rs is samples x NSA (as in rf_se); returns the same shape."""
    settings = METHODS[method]
    n, nsa = rxd_rs.shape
    refs = None
    if settings["refs"]:
        refs = load_emi_refs(working_folder)
        if refs.shape[0] != n * nsa:
            raise RuntimeError(f"EMI receivers hold {refs.shape[0]} samples, the MRI receiver {n * nsa}")
        refs = refs.reshape(n, nsa, 3, order="F")  # same split into averages as rxd_rs

    out = np.empty((n, nsa), np.complex128)
    for k in range(nsa):
        y = rxd_rs[:, k].astype(np.complex128)
        if method == "gaussian":
            clean = smooth(y, settings["sigma"])
        elif method == "direct":
            clean = y - refs[:, k] @ np.asarray(settings["gains"])
        else:  # wiener, wiener_best, hybrid
            clean, _ = wiener(y, refs[:, k], echo_start(n), settings["taps"], settings["alpha"])
            if method == "hybrid":
                clean = smooth(clean, settings["sigma"])
        out[:, k] = clean
    return out
