"""The ball model: three video frames in, three heatmaps out, one per frame.

The design follows WASB (Tarashima et al., BMVC 2023, https://github.com/nttcom/WASB-SBDT, MIT), a small HRNet
(Sun et al., 2019). It keeps a full-detail branch from start to end, so a ball only a few pixels wide is not lost.
"""

import torch
from torch import Tensor, nn

FRAMES = 3
CHANNELS = (16, 32, 64, 128)
# Height and width must be multiples of this, because the coarsest branch is this many times smaller.
SIZE_STEP = 8


def _conv(inputs: int, outputs: int, kernel: int = 3, stride: int = 1, relu: bool = True) -> nn.Sequential:
    layers: list[nn.Module] = [
        nn.Conv2d(inputs, outputs, kernel, stride, kernel // 2, bias=False),
        nn.BatchNorm2d(outputs),
    ]
    return nn.Sequential(*layers, nn.ReLU()) if relu else nn.Sequential(*layers)


class _Block(nn.Module):
    def __init__(self, channels: int):
        super().__init__()
        self.body = nn.Sequential(_conv(channels, channels), _conv(channels, channels, relu=False))

    def forward(self, x: Tensor) -> Tensor:
        return torch.relu(x + self.body(x))


class _Bottleneck(nn.Module):
    def __init__(self, inputs: int, middle: int):
        super().__init__()
        self.body = nn.Sequential(
            _conv(inputs, middle, 1), _conv(middle, middle), _conv(middle, middle * 4, 1, relu=False)
        )
        self.skip = _conv(inputs, middle * 4, 1, relu=False)

    def forward(self, x: Tensor) -> Tensor:
        return torch.relu(self.skip(x) + self.body(x))


def _resize(from_branch: int, to_branch: int) -> nn.Module:
    """Changes one branch's detail level so it can be added to another."""
    source, target = CHANNELS[from_branch], CHANNELS[to_branch]
    if from_branch == to_branch:
        return nn.Identity()
    if from_branch > to_branch:
        return nn.Sequential(
            _conv(source, target, 1, relu=False), nn.Upsample(scale_factor=2 ** (from_branch - to_branch))
        )
    steps = to_branch - from_branch
    return nn.Sequential(
        *(_conv(source, source, stride=2) for _ in range(steps - 1)), _conv(source, target, 3, 2, False)
    )


class _Stage(nn.Module):
    """Works on every detail level separately, then lets the levels share what they found."""

    def __init__(self, branches: int):
        super().__init__()
        self.branches = nn.ModuleList(nn.Sequential(_Block(c), _Block(c)) for c in CHANNELS[:branches])
        self.fuse = nn.ModuleList(nn.ModuleList(_resize(j, i) for j in range(branches)) for i in range(branches))

    def forward(self, levels: list[Tensor]) -> list[Tensor]:
        levels = [branch(x) for branch, x in zip(self.branches, levels, strict=True)]
        merged = []
        for row in self.fuse:
            total = row[0](levels[0])
            for resize, x in zip(list(row)[1:], levels[1:], strict=True):
                total = total + resize(x)
            merged.append(torch.relu(total))
        return merged


class BallNet(nn.Module):
    """Returns raw scores. Apply a sigmoid to get heatmaps between 0 and 1.

    WASB itself uses stem_stride 1. With 2 the first layer halves the detail, which makes it about 4 times faster.
    """

    def __init__(self, stem: int = 64, stem_stride: int = 2):
        super().__init__()
        self.settings = {"stem": stem, "stem_stride": stem_stride}
        self.stride = stem_stride
        self.stem = nn.Sequential(
            _conv(3 * FRAMES, stem, stride=stem_stride), _conv(stem, stem), _Bottleneck(stem, stem // 2)
        )
        self.start = nn.ModuleList([_conv(stem * 2, CHANNELS[0]), _conv(stem * 2, CHANNELS[1], stride=2)])
        self.add_level = nn.ModuleList(_conv(CHANNELS[i], CHANNELS[i + 1], stride=2) for i in (1, 2))
        self.stages = nn.ModuleList(_Stage(n) for n in (2, 3, 4))
        self.head = nn.Conv2d(CHANNELS[0], FRAMES, 1)
        for module in self.modules():
            if isinstance(module, nn.Conv2d):
                nn.init.kaiming_normal_(module.weight, mode="fan_out", nonlinearity="relu")
        # Almost every pixel is "no ball", so start there instead of wasting steps learning it.
        nn.init.normal_(self.head.weight, std=0.001)
        nn.init.constant_(self.head.bias, -4.6)

    def forward(self, frames: Tensor) -> Tensor:
        x = self.stem(frames)
        levels = self.stages[0]([start(x) for start in self.start])
        for add, stage in zip(self.add_level, list(self.stages)[1:], strict=True):
            levels = stage([*levels, add(levels[-1])])
        return self.head(levels[0])
