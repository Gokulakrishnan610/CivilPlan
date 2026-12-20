# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Train CivilPlan's plan-reading model: which pixels of a floor plan are wall, door, window or stair.

    python train.py            full training; run it again to continue after a stop
    python train.py --check    3-minute test of the whole pipeline

Result: SEND_BACK.zip, next to this file.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import random
import sys
import time
import zipfile
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
import cv2
import numpy as np
import segmentation_models_pytorch as smp
import torch
import torch.nn.functional as F
from torch import nn
from torch.utils.data import DataLoader, Dataset

HERE = Path(__file__).resolve().parent
CLASSES = ["background", "wall", "door", "window", "stair"]
WEIGHTS = [1.0, 1.5, 3.0, 3.0, 1.5]  # doors and windows are a tiny share of the pixels
VAL_LONG = 1536  # the app reads sheets at this size


# ---------------------------------------------------------------- data

def rand_homography(w, h, out, rng, strength):
    """Random zoom, small turn, sometimes a quarter turn, shift and camera angle → out×out crop."""
    s = rng.uniform(0.75, 1.35) if strength else 1.0
    a = math.radians(rng.choice([0, 0, 90, 180, 270]) + rng.gauss(0, 2.5))
    c, n = math.cos(a) * s, math.sin(a) * s
    cw, ch = abs(c) * w + abs(n) * h, abs(n) * w + abs(c) * h
    tx = rng.uniform(min(0, out - cw), max(0, out - cw)) + cw / 2
    ty = rng.uniform(min(0, out - ch), max(0, out - ch)) + ch / 2
    M = np.array([[c, -n, tx - c * w / 2 + n * h / 2], [n, c, ty - n * w / 2 - c * h / 2], [0, 0, 1.0]])
    if rng.random() < 0.45:
        j = 0.06 * out
        src = np.float32([[0, 0], [out, 0], [out, out], [0, out]])
        dst = src + np.float32([[rng.uniform(-j, j), rng.uniform(-j, j)] for _ in range(4)])
        M = cv2.getPerspectiveTransform(src, dst) @ M
    return M


def degrade(img, rng, nrng):
    """Phone camera, scanner, photocopy and old paper."""
    h, w = img.shape[:2]
    x = img.astype(np.float32)
    if rng.random() < 0.12:
        x = 255 - x
    if rng.random() < 0.35:
        x = cv2.cvtColor(cv2.cvtColor(x, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    if rng.random() < 0.5:  # uneven light and soft shadows
        g = nrng.uniform(0.45, 1.1, (rng.randint(2, 4), rng.randint(2, 4))).astype(np.float32)
        x *= cv2.resize(g, (w, h), interpolation=cv2.INTER_CUBIC)[..., None]
    if rng.random() < 0.15:  # hard shadow edge
        p = np.array([[rng.uniform(0, w), 0], [w, 0], [w, h], [rng.uniform(0, w), h]], np.int32)
        sh = np.ones((h, w), np.float32)
        cv2.fillPoly(sh, [p], rng.uniform(0.5, 0.85))
        x *= cv2.GaussianBlur(sh, (0, 0), rng.uniform(1, 12))[..., None]
    if rng.random() < 0.5:  # colour cast, contrast, brightness
        x = x * nrng.uniform(0.82, 1.1, 3).astype(np.float32)
        x = (x - 128) * rng.uniform(0.55, 1.2) + 128 + rng.uniform(-30, 25)
    if rng.random() < 0.3:  # paper grain and stains
        g = nrng.normal(0, rng.uniform(3, 14), (h // 8 + 1, w // 8 + 1)).astype(np.float32)
        x += cv2.resize(g, (w, h))[..., None]
    if rng.random() < 0.12:  # fold lines
        for _ in range(rng.randint(1, 2)):
            q = rng.randint(0, w - 1)
            cv2.line(x, (q, 0), (q + rng.randint(-30, 30), h), [rng.uniform(150, 255)] * 3, rng.randint(1, 3))
    r = rng.random()
    if r < 0.3:
        x = cv2.GaussianBlur(x, (0, 0), rng.uniform(0.4, 1.6))
    elif r < 0.42:  # low-resolution scan
        s = rng.uniform(0.4, 0.75)
        x = cv2.resize(cv2.resize(x, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), (w, h))
    elif r < 0.5:  # thin or thick lines
        k = np.ones((2, 2), np.uint8)
        x = cv2.dilate(x, k) if rng.random() < 0.4 else cv2.erode(x, k)
    if rng.random() < 0.4:
        x += nrng.normal(0, rng.uniform(2, 12), (h, w, 1 if rng.random() < 0.5 else 3)).astype(np.float32)
    x = np.clip(x, 0, 255).astype(np.uint8)
    if rng.random() < 0.06:  # photocopy
        g = cv2.cvtColor(x, cv2.COLOR_BGR2GRAY)
        x = cv2.cvtColor(cv2.threshold(g, 0, 255, cv2.THRESH_OTSU)[1], cv2.COLOR_GRAY2BGR)
    if rng.random() < 0.5:
        x = cv2.imdecode(cv2.imencode(".jpg", x, [cv2.IMWRITE_JPEG_QUALITY, rng.randint(35, 90)])[1], cv2.IMREAD_COLOR)
    return x


class Plans(Dataset):
    def __init__(self, split, crop=0, limit=0):
        self.files = sorted((HERE / "data" / split / "images").glob("*.webp"))
        if limit:
            self.files = self.files[:: max(1, len(self.files) // limit)][:limit]
        if not self.files:
            sys.exit(f"No images in {HERE / 'data' / split}. Extract the whole zip and try again.")
        self.split, self.crop = split, crop
        self.epoch = 0

    def __len__(self):
        return len(self.files)

    def __getitem__(self, i):
        f = self.files[i]
        img = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR)  # fromfile: any folder name works
        mask = cv2.imdecode(np.fromfile(f.parent.parent / "masks" / (f.stem + ".png"), np.uint8), cv2.IMREAD_GRAYSCALE)
        if self.crop:
            seed = torch.randint(0, 2**31 - 1, (1,)).item()
            rng, nrng = random.Random(seed), np.random.default_rng(seed)
            k = rng.uniform(1100, 1800) / max(img.shape[:2])
            S = np.diag([k, k, 1.0])
            h, w = img.shape[:2]
            M = rand_homography(w * k, h * k, self.crop, rng, True) @ S
            size = (self.crop, self.crop)
            edge = [int(v) for v in img[2, 2]] if rng.random() < 0.5 else [rng.randint(0, 255) for _ in range(3)]
            img = cv2.warpPerspective(img, M, size, flags=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR, borderValue=edge)
            mask = cv2.warpPerspective(mask, M, size, flags=cv2.INTER_NEAREST)
            img = degrade(img, rng, nrng)
        else:
            k = VAL_LONG / max(img.shape[:2])
            w, h = round(img.shape[1] * k), round(img.shape[0] * k)
            img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
            mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
            if i % 2:  # every second validation sheet is a bad photo, the same one each time
                img = degrade(img, random.Random(i), np.random.default_rng(i))
            img = cv2.copyMakeBorder(img, 0, -h % 32, 0, -w % 32, cv2.BORDER_REPLICATE)
            mask = cv2.copyMakeBorder(mask, 0, -h % 32, 0, -w % 32, cv2.BORDER_CONSTANT, value=0)
        x = torch.from_numpy(img[..., ::-1].copy()).permute(2, 0, 1)
        return x, torch.from_numpy(mask.astype(np.int64))


def worker_init(_):
    cv2.setNumThreads(1)


# ---------------------------------------------------------------- model

class PlanNet(nn.Module):
    """RGB 0–255 in; normalising is part of the model so the app can't get it wrong."""

    def __init__(self, pretrained=True):
        super().__init__()
        self.net = smp.Unet("resnet34", encoder_weights="imagenet" if pretrained else None,
                            decoder_attention_type="scse", classes=len(CLASSES))
        self.register_buffer("mean", torch.tensor([123.675, 116.28, 103.53]).view(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor([58.395, 57.12, 57.375]).view(1, 3, 1, 1))

    def forward(self, x):
        return self.net((x - self.mean) / self.std)


class Export(nn.Module):
    def __init__(self, m):
        super().__init__()
        self.m = m

    def forward(self, x):
        return self.m(x).softmax(1)


def loss_fn(out, y, weights):
    out = out.float()
    ce = F.cross_entropy(out, y, weight=weights, label_smoothing=0.02)
    p = out.softmax(1)
    t = F.one_hot(y, len(CLASSES)).permute(0, 3, 1, 2).float()
    inter, total = (p * t).sum((0, 2, 3)), (p + t).sum((0, 2, 3))
    dice = 1 - (2 * inter + 100) / (total + 100)
    return ce + dice[1:].mean()


# ---------------------------------------------------------------- helpers

def keep_awake():
    if os.name == "nt":  # Windows must not sleep while training runs
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)


def autocast(dev):
    return torch.autocast(dev.type, dtype=torch.bfloat16, enabled=dev.type == "cuda")


def pick_batch(dev, crop):
    """Largest batch that really fits. Windows spills into slow system memory instead of failing,
    so the memory used is measured as well."""
    total = torch.cuda.get_device_properties(dev).total_memory
    for b in (16, 12, 10, 8, 6, 4, 2):
        model = opt = None
        try:
            torch.cuda.empty_cache()
            torch.cuda.reset_peak_memory_stats()
            model = PlanNet(False).to(dev, memory_format=torch.channels_last)
            opt = torch.optim.AdamW(model.parameters())
            w = torch.tensor(WEIGHTS, device=dev)
            for _ in range(2):
                x = torch.rand(b, 3, crop, crop, device=dev) * 255
                y = torch.zeros(b, crop, crop, dtype=torch.long, device=dev)
                with autocast(dev):
                    out = model(x)
                loss_fn(out, y, w).backward()
                opt.step()
                opt.zero_grad()
            if torch.cuda.max_memory_reserved() < 0.8 * total:
                return b
        except torch.cuda.OutOfMemoryError:
            pass
        finally:
            x = y = out = None
            del model, opt
            torch.cuda.empty_cache()
    sys.exit("Not enough free GPU memory. Close games and other apps, then run this again.")


@torch.no_grad()
def validate(model, loader, dev):
    model.eval()
    n = len(CLASSES)
    cm = torch.zeros(n, n, dtype=torch.long)
    for x, y in loader:
        with autocast(dev):
            p = model(x.to(dev).float()).argmax(1).cpu()
        cm += torch.bincount((y * n + p).flatten(), minlength=n * n).view(n, n)
    cm = cm.float()
    iou = cm.diag() / (cm.sum(0) + cm.sum(1) - cm.diag()).clamp(min=1)
    return {c: round(iou[i].item(), 4) for i, c in enumerate(CLASSES) if i}


@torch.no_grad()
def preview(model, ds, dev, path):
    colours = np.array([[0, 0, 0], [0, 0, 255], [0, 180, 0], [255, 120, 0], [200, 0, 200]])
    tiles = []
    for i in range(0, len(ds), max(1, len(ds) // 6)):
        x, _ = ds[i | 1 if (i | 1) < len(ds) else i]
        with autocast(dev):
            p = model(x[None].to(dev).float()).argmax(1)[0].cpu().numpy()
        img = x.permute(1, 2, 0).numpy()[..., ::-1].astype(np.float32)
        o = np.where((p > 0)[..., None], img * 0.4 + colours[p] * 0.6, img).astype(np.uint8)
        k = 700 / max(o.shape)
        o = cv2.resize(o, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        tiles.append(cv2.copyMakeBorder(o, 0, 700 - o.shape[0], 0, 700 - o.shape[1], cv2.BORDER_CONSTANT, value=(255,) * 3))
    tiles = tiles[:6] + [np.full_like(tiles[0], 255)] * (6 - len(tiles[:6]))
    sheet = np.vstack([np.hstack(tiles[:3]), np.hstack(tiles[3:])])
    path.write_bytes(cv2.imencode(".jpg", sheet)[1].tobytes())


def save(obj, path):
    tmp = path.with_suffix(".tmp")  # a power cut while saving can't destroy the last good file
    torch.save(obj, tmp)
    os.replace(tmp, path)


def finish(run, name, info, dev, val):
    import onnxruntime as ort

    model = PlanNet(False)
    model.load_state_dict(torch.load(run / "best.pt", map_location="cpu")["model"])
    model.eval()
    out = run / "plan-seg.onnx"
    net = Export(model).eval()
    torch.onnx.export(net, torch.rand(1, 3, 512, 512) * 255, str(out), opset_version=17, dynamo=False,
                      input_names=["image"], output_names=["probs"],
                      dynamic_axes={"image": {2: "h", 3: "w"}, "probs": {2: "h", 3: "w"}})
    x, _ = val[0]
    x = x[None].float()
    with torch.no_grad():
        a = net(x).numpy()
    b = ort.InferenceSession(str(out), providers=["CPUExecutionProvider"]).run(None, {"image": x.numpy()})[0]
    same = float((a.argmax(1) == b.argmax(1)).mean())
    if same < 0.999:
        sys.exit(f"The exported model differs from the trained one ({same:.4f}). Send this message back.")
    info.update(classes=CLASSES, input="float32 RGB 0-255, 1x3xHxW, H and W multiples of 32", long_side=VAL_LONG,
                output="probabilities 1x5xHxW")
    (run / "plan-seg.json").write_text(json.dumps(info, indent=2))
    preview(model.to(dev), val, dev, run / "preview.jpg")
    z = HERE / f"{name}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        for n in ("plan-seg.onnx", "plan-seg.json", "preview.jpg", "log.csv", "best.pt"):
            f.write(run / n, n)
    return z


# ---------------------------------------------------------------- training

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--batch", type=int, default=0, help="0 = automatic")
    ap.add_argument("--workers", type=int, default=min(8, max(2, (os.cpu_count() or 4) // 2)))
    ap.add_argument("--device", default="cuda")
    a = ap.parse_args()
    if a.device == "cuda" and not torch.cuda.is_available():
        sys.exit("PyTorch can't see the NVIDIA GPU. Update the NVIDIA driver and run the PyTorch install command again.")
    dev = torch.device(a.device)
    torch.backends.cudnn.benchmark = True
    torch.set_float32_matmul_precision("high")
    keep_awake()

    layout = torch.channels_last if dev.type == "cuda" else torch.contiguous_format
    crop = 1024 if dev.type == "cuda" else 384
    epochs = 2 if a.check else a.epochs
    run = HERE / "runs" / ("check" if a.check else "full")
    run.mkdir(parents=True, exist_ok=True)
    last = run / "last.pt"
    if a.check:
        last.unlink(missing_ok=True)
    ck = torch.load(last, map_location="cpu") if last.exists() else None

    train = Plans("train", crop, 160 if a.check else 0)
    val = Plans("val", 0, 12 if a.check else 0)
    batch = a.batch or (ck["batch"] if ck else pick_batch(dev, crop) if dev.type == "cuda" else 4)
    opts = dict(num_workers=a.workers, pin_memory=dev.type == "cuda", worker_init_fn=worker_init)
    tl = DataLoader(train, batch, shuffle=True, drop_last=True, persistent_workers=a.workers > 0, **opts)
    # validation sheets have different shapes, so one at a time
    vl = DataLoader(val, 1, **{**opts, "num_workers": min(2, a.workers)}, persistent_workers=a.workers > 0)
    steps = epochs * len(tl)

    model = PlanNet(ck is None).to(dev, memory_format=layout)
    ema = torch.optim.swa_utils.AveragedModel(model, use_buffers=True, multi_avg_fn=torch.optim.swa_utils.get_ema_multi_avg_fn(0.998))
    enc = list(model.net.encoder.parameters())
    ids = {id(p) for p in enc}
    rest = [p for p in model.parameters() if id(p) not in ids]
    lr = 6e-4 * math.sqrt(batch / 8)
    opt = torch.optim.AdamW([{"params": enc, "lr": lr / 4}, {"params": rest, "lr": lr}], weight_decay=0.01)
    warm = min(500, steps // 10 + 1)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min((s + 1) / warm, 0.01 + 0.99 * 0.5 * (1 + math.cos(math.pi * min(1, s / max(1, steps))))))
    weights = torch.tensor(WEIGHTS, device=dev)
    start, best = 0, -1.0
    if ck:
        model.load_state_dict(ck["model"])
        ema.load_state_dict(ck["ema"])
        opt.load_state_dict(ck["opt"])
        sched.load_state_dict(ck["sched"])
        start, best = ck["epoch"], ck["best"]
        print(f"Continuing after epoch {start}")
    gpu = torch.cuda.get_device_name(0) if dev.type == "cuda" else dev.type
    print(f"{gpu} | {len(train)} training sheets | {len(val)} validation sheets | batch {batch} | {epochs} epochs", flush=True)

    log = run / "log.csv"
    if start == 0:
        log.write_text("epoch,loss,mean_iou,wall,door,window,stair,minutes\n")
    for ep in range(start, epochs):
        model.train()
        t0, seen, shown = time.time(), torch.zeros((), device=dev), time.time()
        for i, (x, y) in enumerate(tl, 1):
            x = x.to(dev, non_blocking=True).float().contiguous(memory_format=layout)
            y = y.to(dev, non_blocking=True)
            with autocast(dev):
                out = model(x)
            loss = loss_fn(out, y, weights)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            if ep == 0 and i <= 100:  # the average starts from a model that has learnt something
                ema.module.load_state_dict(model.state_dict())
            else:
                ema.update_parameters(model)
            seen += loss.detach()
            if time.time() - shown > 10:
                shown = time.time()
                left = (shown - t0) / i * ((len(tl) - i) + (epochs - ep - 1) * len(tl)) / 3600
                print(f"\repoch {ep + 1}/{epochs}  {i}/{len(tl)}  loss {seen.item() / i:.3f}  about {left:.1f} h left   ", end="", flush=True)
        loss = seen.item() / len(tl)
        if not math.isfinite(loss):
            sys.exit("\nTraining became unstable. Run the same command again: it continues from the last good epoch.")
        iou = validate(ema.module, vl, dev)
        mean = sum(iou.values()) / len(iou)
        mins = (time.time() - t0) / 60
        new = mean > best
        print(f"\repoch {ep + 1}/{epochs}  loss {loss:.3f}  score {mean:.3f}  " + "  ".join(f"{k} {v:.3f}" for k, v in iou.items())
              + f"  ({mins:.1f} min)" + ("  best" if new else "") + " " * 12, flush=True)
        with log.open("a") as f:
            f.write(f"{ep + 1},{loss:.4f},{mean:.4f}," + ",".join(str(v) for v in iou.values()) + f",{mins:.1f}\n")
        if new:
            best = mean
            save({"model": {k: v.cpu() for k, v in ema.module.state_dict().items()}, "iou": iou, "epoch": ep + 1}, run / "best.pt")
        save({"model": model.state_dict(), "ema": ema.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(),
              "epoch": ep + 1, "best": best, "batch": batch}, last)

    b = torch.load(run / "best.pt", map_location="cpu")
    z = finish(run, "CHECK_ONLY" if a.check else "SEND_BACK", {"iou": b["iou"], "epoch": b["epoch"], "gpu": gpu}, dev, val)
    if a.check:
        z.unlink()
        print("\nCHECK OK. Now run the full training.")
    else:
        print(f"\nDONE. Score {best:.3f}. Send back this file:\n{z}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again to continue.")
