"""N2a trial (docs/narration-proposal.md): read sample sentences in a cloned voice, measure speed.

usage (from tts/): uv run python try_voice.py <ref.wav> "<ref text>" <out dir> [model]
Model files go to <repo>/data/models/tts (HF_HOME), so `app.cli clean --models` removes them.
Writes one WAV per sentence plus report.json (load time, seconds per sentence, RTF, peak VRAM).
"""

import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
os.environ.setdefault("HF_HOME", str(REPO / "data" / "models" / "tts"))

import soundfile as sf  # noqa: E402
import torch  # noqa: E402
from omnivoice import OmniVoice  # noqa: E402

SR = 24_000
SENTENCES = [
    "Xin chào các bạn, hôm nay mình sẽ làm món cá Kinmedai hấp rượu sake.",
    "Đầu tiên mình đánh vẩy từ đuôi lên đầu cho nhanh nhé.",
    "Con cá này nặng khoảng một ký hai, giá tầm ba nghìn rưỡi yên.",
    "Mình khứa nhẹ hai đường trên lưng để cá chín đều.",
    "Cho thêm chút muối, rồi để yên mười lăm phút cho cá ra bớt nước.",
    "Sashimi khò lửa thì da giòn, thơm, còn thịt bên trong vẫn ngọt.",
    "Nước dùng gồm dashi, nước tương, mirin và một chút đường.",
    "Ngon quá các bạn ạ!",
    "Nếu thấy video hữu ích thì đừng quên bấm đăng ký kênh nhé.",
    "Hẹn gặp lại các bạn trong video lần sau.",
]


def main() -> None:
    ref, ref_text, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    model_name = sys.argv[4] if len(sys.argv) > 4 else "kjanh/KhanhTTS-OmniVoice"
    out.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {"model": model_name, "ref": ref, "torch": torch.__version__,
                                 "gpu": torch.cuda.get_device_name(0)}  # fmt: skip

    t0 = time.perf_counter()
    model = OmniVoice.from_pretrained(model_name, device_map="cuda:0", dtype=torch.float16)
    report["load_s"] = round(time.perf_counter() - t0, 1)
    t0 = time.perf_counter()
    prompt = model.create_voice_clone_prompt(ref_audio=ref, ref_text=ref_text)
    report["prompt_s"] = round(time.perf_counter() - t0, 2)

    rows = []
    for steps in (32, 16):
        for i, text in enumerate(SENTENCES):
            torch.cuda.synchronize()
            t0 = time.perf_counter()
            audio = model.generate(text=text, language="vi", voice_clone_prompt=prompt, num_step=steps)[0]
            torch.cuda.synchronize()
            took = time.perf_counter() - t0
            dur = len(audio) / SR
            sf.write(out / f"{steps}steps_{i + 1:02d}.wav", audio, SR)
            rows.append({"steps": steps, "i": i + 1, "audio_s": round(dur, 2),
                         "took_s": round(took, 2), "rtf": round(took / dur, 3), "text": text})
            print(rows[-1], flush=True)

    # forcing a length: sentence 2 squeezed to 80% of its natural length
    nat = next(r for r in rows if r["steps"] == 32 and r["i"] == 2)
    target = round(float(nat["audio_s"]) * 0.8, 2)  # type: ignore[arg-type]
    audio = model.generate(text=SENTENCES[1], language="vi", voice_clone_prompt=prompt,
                           duration=target)[0]
    sf.write(out / "forced_80pct_02.wav", audio, SR)
    report["forced"] = {"target_s": target, "got_s": round(len(audio) / SR, 2)}

    report["rows"] = rows
    report["peak_vram_mb"] = round(torch.cuda.max_memory_allocated() / 2**20)
    for steps in (32, 16):
        rs = [r for r in rows if r["steps"] == steps and r["i"] > 1]  # first call warms up
        report[f"rtf_{steps}steps"] = round(sum(r["took_s"] for r in rs)  # type: ignore[misc]
                                            / sum(r["audio_s"] for r in rs), 3)  # type: ignore[misc]
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print({k: v for k, v in report.items() if k != "rows"})


if __name__ == "__main__":
    main()
