"""Text-to-speech runner, started by the backend's gpu worker as a child process.

usage (from tts/): uv run python narrate.py <request.json> <result.json>

request: {"model": str, "voice": {"audio": path, "text": str} | null, "language": "vi",
          "steps": int, "items": [{"key": str, "text": str, "duration_s": float | null,
                                   "out": path}]}
  `voice` null: the model's own voice. `duration_s`: force that length (seconds, without the
  0.1 s of silence the model pads at each end).
result:  {"items": [{"key": str, "out": path, "ms": int}]}
stdout:  one JSON line per finished item: {"done": n, "total": m} (progress for the worker).
The model files live in HF_HOME (the worker sets it to data/models/tts).
"""

import json
import os
import sys
import time
from pathlib import Path

import soundfile as sf
import torch
from omnivoice import OmniVoice

SR = 24_000


def main() -> None:
    req = json.loads(Path(sys.argv[1]).read_text("utf-8"))
    result_path = Path(sys.argv[2])
    t0 = time.perf_counter()
    model = OmniVoice.from_pretrained(req["model"], device_map="cuda:0", dtype=torch.float16)
    voice = req.get("voice")
    prompt = (
        model.create_voice_clone_prompt(ref_audio=voice["audio"], ref_text=voice["text"])
        if voice
        else None
    )
    print(json.dumps({"loaded_s": round(time.perf_counter() - t0, 1)}), flush=True)

    out_items = []
    items = req["items"]
    for n, it in enumerate(items, start=1):
        kw = {"language": req.get("language") or None, "num_step": int(req.get("steps", 32))}
        if prompt is not None:
            kw["voice_clone_prompt"] = prompt
        if it.get("duration_s"):
            kw["duration"] = float(it["duration_s"])
        audio = model.generate(text=it["text"], **kw)[0]
        out = Path(it["out"])
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_suffix(".part.wav")
        sf.write(part, audio, SR)
        os.replace(part, out)
        out_items.append({"key": it["key"], "out": str(out), "ms": round(len(audio) * 1000 / SR)})
        print(json.dumps({"done": n, "total": len(items)}), flush=True)

    tmp = result_path.with_suffix(".part.json")
    tmp.write_text(json.dumps({"items": out_items}, ensure_ascii=False), "utf-8")
    os.replace(tmp, result_path)


if __name__ == "__main__":
    main()
