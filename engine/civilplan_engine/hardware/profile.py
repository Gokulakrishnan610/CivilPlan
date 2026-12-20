# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Hardware detection and quality profiles (blueprint §9).

detect()     → what this machine has
benchmark()  → a ~1 s CPU + geometry micro-benchmark
choose()     → Lite / Standard / Pro / Ultra, with the reasons
settings_for → the knobs every feature reads (viewer, assets, video, AI, jobs)
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import psutil

TIERS = ["lite", "standard", "pro", "ultra"]


def _run(cmd: list[str], timeout: float = 8) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except Exception:
        return ""


def _find_blender() -> dict | None:
    candidates = ["/Applications/Blender.app/Contents/MacOS/Blender", shutil.which("blender") or ""]
    for c in candidates:
        if c and Path(c).exists():
            first = _run([c, "--version"], timeout=20).splitlines()[:1]
            return {"path": c, "version": first[0].strip() if first else "unknown"}
    return None


def detect(data_dir: Path | None = None) -> dict:
    vm = psutil.virtual_memory()
    info: dict = {
        "os": platform.system(),
        "os_version": platform.mac_ver()[0] if platform.system() == "Darwin" else platform.release(),
        "arch": platform.machine(),
        "cpu": platform.processor() or platform.machine(),
        "cpu_cores_physical": psutil.cpu_count(logical=False) or 0,
        "cpu_cores_logical": psutil.cpu_count(logical=True) or 0,
        "ram_gb": round(vm.total / 2**30, 1),
        "ram_available_gb": round(vm.available / 2**30, 1),
        "gpu": {"vendor": "unknown", "model": "unknown", "vram_gb": None, "cores": None, "api": None},
        "unified_memory": False,
    }
    if info["os"] == "Darwin":
        brand = _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip()
        if brand:
            info["cpu"] = brand
        if info["arch"] == "arm64":
            info["unified_memory"] = True
        try:
            disp = json.loads(_run(["system_profiler", "SPDisplaysDataType", "-json"], timeout=15) or "{}")
            g = (disp.get("SPDisplaysDataType") or [{}])[0]
            info["gpu"] = {
                "vendor": "apple" if "Apple" in g.get("sppci_model", "") else g.get("spdisplays_vendor", "unknown"),
                "model": g.get("sppci_model", "unknown"),
                "vram_gb": None,  # unified memory: shares system RAM
                "cores": int(g["sppci_cores"]) if str(g.get("sppci_cores", "")).isdigit() else None,
                "api": "Metal",
            }
        except Exception:
            pass
    else:
        out = _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
        if out.strip():
            name, mem = out.splitlines()[0].split(",")[:2]
            info["gpu"] = {"vendor": "nvidia", "model": name.strip(), "vram_gb": round(float(mem) / 1024, 1),
                           "cores": None, "api": "CUDA"}
    disk_path = data_dir if data_dir and data_dir.exists() else Path.home()
    du = shutil.disk_usage(disk_path)
    info["disk_free_gb"] = round(du.free / 2**30, 1)
    bat = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    info["battery"] = None if bat is None else {"percent": round(bat.percent), "plugged_in": bool(bat.power_plugged)}
    info["blender"] = _find_blender()
    info["ollama"] = bool(shutil.which("ollama"))
    return info


def benchmark() -> dict:
    """Tiny, repeatable timings. Higher score = faster machine (M2 8 GB ≈ 100)."""

    a = np.random.default_rng(0).random((512, 512), dtype=np.float32)
    t = time.perf_counter()
    for _ in range(20):
        a = a @ a
        a /= np.abs(a).max()
    matmul_ms = (time.perf_counter() - t) * 1000

    from shapely.geometry import box
    from shapely.ops import unary_union

    t = time.perf_counter()
    unary_union([box(i, j, i + 1.5, j + 1.5) for i in range(40) for j in range(40)])
    geom_ms = (time.perf_counter() - t) * 1000
    # Reference values measured on the M2 / 8 GB dev machine.
    score = round(100 * ((5.0 / max(matmul_ms, 0.1)) ** 0.5) * ((31.0 / max(geom_ms, 0.1)) ** 0.5))
    return {"matmul_ms": round(matmul_ms, 1), "geometry_ms": round(geom_ms, 1), "score": score}


def choose(info: dict) -> tuple[str, list[str]]:
    why: list[str] = []
    ram = info.get("ram_gb", 0)
    gpu = info.get("gpu", {})
    if info.get("unified_memory"):
        if ram >= 64:
            tier = "ultra"
        elif ram >= 16:
            tier = "pro"
        else:
            tier = "standard"
        why.append(f"Apple Silicon with {ram:g} GB unified memory → {tier}")
    elif gpu.get("vendor") == "nvidia" and gpu.get("vram_gb"):
        v = gpu["vram_gb"]
        tier = "ultra" if v >= 16 else "pro" if v >= 8 else "standard" if v >= 4 else "lite"
        why.append(f"NVIDIA {gpu.get('model')} with {v:g} GB VRAM → {tier}")
    else:
        tier = "standard" if ram >= 16 else "lite"
        why.append(f"No dedicated GPU detected, {ram:g} GB RAM → {tier}")
    bat = info.get("battery")
    if bat and not bat["plugged_in"] and tier != "lite":
        tier = TIERS[TIERS.index(tier) - 1]
        why.append(f"On battery → dropped one level to {tier} (plug in for full quality)")
    if info.get("disk_free_gb", 99) < 10:
        why.append("Less than 10 GB free disk: large model and render downloads are disabled")
    return tier, why


def settings_for(tier: str, info: dict) -> dict:
    ram = info.get("ram_gb", 8)
    base = {
        "lite": {
            "viewer": {"max_pixel_ratio": 1.0, "antialias": False, "shadows": False, "shadow_map_size": 0, "ssao": False},
            "assets": {"lods": ["low"], "texture_max": 1024, "floor_texture_px": 512, "segments": 8},
            "lighting": "realtime",
            "video": {"default": "browser_720p", "hq": None},
            "ai": {"detector": "yolo-nano", "segmenter": None, "ocr": "rapidocr", "vlm": None, "local_llm": None},
            "jobs": {"max_heavy_parallel": 1},
        },
        "standard": {
            "viewer": {"max_pixel_ratio": 1.5, "antialias": True, "shadows": True, "shadow_map_size": 1024, "ssao": False},
            "assets": {"lods": ["low", "mid"], "texture_max": 2048, "floor_texture_px": 1024, "segments": 12},
            "lighting": "realtime+optional_bake",
            "video": {"default": "browser_1080p", "hq": "eevee_720p"},
            "ai": {"detector": "yolo-small", "segmenter": "sam2.1-tiny", "ocr": "apple-vision" if info.get("os") == "Darwin" else "rapidocr",
                   "vlm": None, "local_llm": "qwen2.5-3b-4bit (only while Blender is idle)" if ram >= 8 else None},
            "jobs": {"max_heavy_parallel": 1},
        },
        "pro": {
            "viewer": {"max_pixel_ratio": 2.0, "antialias": True, "shadows": True, "shadow_map_size": 2048, "ssao": True},
            "assets": {"lods": ["low", "mid", "high"], "texture_max": 4096, "floor_texture_px": 2048, "segments": 16},
            "lighting": "baked",
            "video": {"default": "eevee_1080p", "hq": "cycles_still_finals"},
            "ai": {"detector": "yolo-small", "segmenter": "sam2.1-small", "ocr": "rapidocr", "vlm": "qwen2.5-vl-3b-4bit", "local_llm": "qwen2.5-7b-4bit"},
            "jobs": {"max_heavy_parallel": 1},
        },
        "ultra": {
            "viewer": {"max_pixel_ratio": 2.0, "antialias": True, "shadows": True, "shadow_map_size": 4096, "ssao": True},
            "assets": {"lods": ["low", "mid", "high"], "texture_max": 4096, "floor_texture_px": 2048, "segments": 24},
            "lighting": "baked",
            "video": {"default": "cycles_1080p", "hq": "cycles_4k"},
            "ai": {"detector": "yolo-medium", "segmenter": "sam2.1-base", "ocr": "rapidocr", "vlm": "qwen2.5-vl-7b", "local_llm": "qwen2.5-14b-4bit"},
            "jobs": {"max_heavy_parallel": 2},
        },
    }[tier]
    # 8 GB rule from the blueprint: never run Blender and a local LLM together.
    base["jobs"]["memory_guard"] = ram <= 8.5
    return base


def build_profile(data_dir: Path | None = None, override: str | None = None, run_benchmark: bool = True) -> dict:
    info = detect(data_dir)
    auto, why = choose(info)
    tier = override if override in TIERS else auto
    if tier != auto:
        why.append(f"Overridden by you: {tier}")
    return {
        "tier": tier,
        "auto_tier": auto,
        "override": override if override in TIERS else None,
        "reasons": why,
        "machine": info,
        "benchmark": benchmark() if run_benchmark else None,
        "settings": settings_for(tier, info),
        "detected_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
