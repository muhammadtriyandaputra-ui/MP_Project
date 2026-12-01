"""Pipeline dari notebook project_MP: Whisper (ASR) -> Qwen2.5 4-bit + LoRA -> SRT -> ffmpeg."""
import gc
import os
import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MODEL_ID = os.getenv("MODEL_ID", "Qwen/Qwen2.5-1.5B-Instruct")
ADAPTER_PATH = Path(os.getenv("ADAPTER_PATH", BASE_DIR / "adapter_qwen_ja_id"))
WHISPER_SIZE = os.getenv("WHISPER_SIZE", "base")
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "auto")  # auto | cuda | cpu
DEMO_MODE = os.getenv("DEMO_MODE", "0") == "1"

# 3 contoh few-shot, sama persis dengan di notebook
FEW_SHOT = [
    ("皆さん、こんにちは！今日も動画を見てくれてありがとうございます。",
     "Halo semuanya! Terima kasih sudah menonton video hari ini juga."),
    ("これ、マジで美味しいから絶対に食べてみて！",
     "Ini beneran enak banget, kalian wajib coba!"),
    ("駅に着いたけど、思ったより人がめっちゃ多いね。",
     "Sudah sampai di stasiun, tapi orangnya jauh lebih ramai dari perkiraan ya."),
]


def buat_prompt(kalimat_ja, few_shot=True):
    instruksi = ("Terjemahkan kalimat bahasa Jepang berikut ke bahasa Indonesia yang natural "
                 "dan santai. Berikan hanya hasil terjemahannya.\n\n")
    contoh = "".join(f"Jepang: {ja}\nIndonesia: {idn}\n\n" for ja, idn in FEW_SHOT) if few_shot else ""
    return f"{instruksi}{contoh}Jepang: {kalimat_ja}\nIndonesia:"


def ada_adapter():
    return (ADAPTER_PATH / "adapter_config.json").is_file()


def bersihkan_gpu():
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass


def perangkat():
    if DEMO_MODE:
        return "demo"
    try:
        import torch
        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "belum terpasang"


def _jalankan(cmd, cwd=None):
    try:
        return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True)
    except FileNotFoundError:
        raise RuntimeError("ffmpeg tidak ditemukan. Pasang ffmpeg dan pastikan ada di PATH.")
    except subprocess.CalledProcessError as e:
        pesan = e.stderr.decode(errors="ignore").strip().splitlines()[-3:]
        raise RuntimeError("ffmpeg gagal: " + " | ".join(pesan))


# ---------- Tahap 1: ASR ----------
def transkripsi(video_path, progres):
    if DEMO_MODE:
        return [{"start": i * 2.0, "end": i * 2.0 + 1.8, "ja": ja} for i, (ja, _) in enumerate(FEW_SHOT)]

    import numpy as np
    from faster_whisper import WhisperModel

    # Audio didekode lewat ffmpeg, bukan PyAV. Ini menghindari error di notebook:
    # TypeError: open() got an unexpected keyword argument 'metadata_errors'
    pcm = _jalankan(["ffmpeg", "-nostdin", "-i", str(video_path), "-vn", "-ac", "1",
                     "-ar", "16000", "-f", "s16le", "-"]).stdout
    audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
    if audio.size == 0:
        raise RuntimeError("Video tidak memiliki audio.")

    def jalan(device):
        asr = WhisperModel(WHISPER_SIZE, device=device,
                           compute_type="int8_float16" if device == "cuda" else "int8")
        segmen, info = asr.transcribe(audio, language="ja", beam_size=2)
        hasil = []
        for s in segmen:
            if s.text.strip():
                hasil.append({"start": s.start, "end": s.end, "ja": s.text.strip()})
            progres(min(s.end / max(info.duration, 0.1), 1.0))
        return hasil

    device = WHISPER_DEVICE if WHISPER_DEVICE != "auto" else perangkat()
    try:
        return jalan(device)
    except Exception as e:
        if device != "cuda":
            raise
        print(f"[ASR] GPU gagal ({e}), mencoba CPU...")
        bersihkan_gpu()
        return jalan("cpu")
    finally:
        bersihkan_gpu()


# ---------- Tahap 2: Terjemahan ----------
def muat_penerjemah():
    """Kembalikan fungsi terjemah(teks, few_shot)."""
    if DEMO_MODE:
        kamus = dict(FEW_SHOT)
        return lambda teks, few_shot=True: kamus.get(teks, "[MODE DEMO] model tidak dijalankan")

    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    bersihkan_gpu()
    tok = AutoTokenizer.from_pretrained(str(ADAPTER_PATH) if (ADAPTER_PATH / "tokenizer_config.json").is_file() else MODEL_ID)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    if torch.cuda.is_available():
        opsi = {"device_map": "auto", "quantization_config": BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.float16, bnb_4bit_use_double_quant=True)}
    else:  # bitsandbytes 4-bit butuh GPU, jadi CPU memakai bobot penuh
        opsi = {"torch_dtype": torch.float32}

    model = AutoModelForCausalLM.from_pretrained(MODEL_ID, **opsi)
    if ada_adapter():
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, str(ADAPTER_PATH))
    model.eval()

    def terjemah(teks, few_shot=True):
        inputs = tok(buat_prompt(teks, few_shot), return_tensors="pt").to(model.device)
        with torch.no_grad():
            out = model.generate(**inputs, max_new_tokens=64, do_sample=False,
                                 pad_token_id=tok.pad_token_id)
        hasil = tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)
        return hasil.strip().split("\n")[0]

    return terjemah


# ---------- Tahap 3: SRT dan render ----------
def format_waktu(detik, pemisah=","):
    ms_total = int(round(detik * 1000))
    jam, sisa = divmod(ms_total, 3_600_000)
    menit, sisa = divmod(sisa, 60_000)
    det, ms = divmod(sisa, 1000)
    return f"{jam:02d}:{menit:02d}:{det:02d}{pemisah}{ms:03d}"


def tulis_srt(segmen, path):
    blok = []
    for i, s in enumerate(segmen, 1):
        teks = " ".join(s["id"].split()) or " "
        blok.append(f"{i}\n{format_waktu(s['start'])} --> {format_waktu(s['end'])}\n{teks}\n")
    Path(path).write_text("\n".join(blok), encoding="utf-8")


def render_video(folder, nama_input):
    """Bakar subtitle.srt ke video. Dijalankan dengan cwd=folder agar aman di Windows."""
    gaya = "FontSize=18,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2"
    _jalankan(["ffmpeg", "-nostdin", "-y", "-i", nama_input,
               "-vf", f"subtitles=subtitle.srt:force_style='{gaya}',scale=trunc(iw/2)*2:trunc(ih/2)*2",
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-movflags", "+faststart", "hasil.mp4"], cwd=folder)
