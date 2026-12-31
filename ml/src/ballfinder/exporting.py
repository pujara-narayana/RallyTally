"""Turns a trained model into Core ML files an iPhone can run, and checks they still give the same answers."""

import json
import logging
import os
import time
import warnings
from pathlib import Path

import numpy as np
import torch

from .court import FAR_SIZE, WHOLE_SIZE
from .model import FRAMES
from .training import load

LICENSES = {
    "open": "Free to use, like the rest of the app",
    "noncommercial": "Non-commercial use only, because of the footage it learned from",
    "private": "Not for sharing",
}


class _Heatmaps(torch.nn.Module):
    def __init__(self, model: torch.nn.Module):
        super().__init__()
        self.model = model

    def forward(self, frames: torch.Tensor) -> torch.Tensor:
        return self.model(frames).sigmoid()


def export(path: Path, experiment: bool = False) -> list[dict]:
    warnings.filterwarnings("ignore")
    os.environ.setdefault("TQDM_DISABLE", "1")  # no progress bars between the results
    import coremltools as ct

    logging.getLogger("coremltools").setLevel(logging.ERROR)
    model, about = load(path, torch.device("cpu"))
    terms = about.get("terms", "open")
    if terms == "private" and not experiment:
        raise SystemExit(
            "This model learned from footage whose owner did not agree, and an open-source app shares its model with\n"
            "everyone. So it is not exported for the app. Use --experiment to try it on your own phone."
        )
    results = []
    for name, (width, height) in (("far", FAR_SIZE), ("whole", WHOLE_SIZE)):
        example = torch.rand(1, 3 * FRAMES, height, width)
        wrapped = _Heatmaps(model).eval()
        with torch.no_grad():
            expected = wrapped(example).numpy()
            traced = torch.jit.trace(wrapped, example)
        converted = ct.convert(
            traced,
            inputs=[ct.TensorType("frames", example.shape, dtype=np.float16)],
            outputs=[ct.TensorType("heatmaps", dtype=np.float16)],
            minimum_deployment_target=ct.target.iOS18,
            compute_units=ct.ComputeUnit.CPU_AND_NE,
        )
        converted.short_description = f"Finds a tennis ball. View: {name}."
        converted.user_defined_metadata["about"] = json.dumps(about)
        converted.user_defined_metadata["stride"] = str(model.stride)
        converted.license = LICENSES[terms]
        suffix = "-experiment" if terms == "private" else ""
        target = path.parent / f"BallFinder-{name}{suffix}.mlpackage"
        converted.save(str(target))

        given = {"frames": example.numpy().astype(np.float16)}
        for _ in range(5):
            answer = converted.predict(given)["heatmaps"]
        times = []
        for _ in range(30):
            began = time.perf_counter()
            converted.predict(given)
            times.append(time.perf_counter() - began)
        results.append(
            {
                "file": str(target),
                "license": LICENSES[terms],
                "largest_difference": round(float(np.abs(answer - expected).max()), 4),
                "ms_per_3_frames_on_this_mac": round(float(np.median(times)) * 1000, 1),
            }
        )
    return results
