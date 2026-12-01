# SubJepang — Penerjemah Video Jepang → Indonesia

Versi web lokal dari notebook `project_MP.ipynb`.

## Kebutuhan
- Python 3.10–3.12 (disarankan)
- ffmpeg terpasang dan ada di PATH
  - Windows: `winget install Gyan.FFmpeg` (lalu buka ulang terminal)
  - macOS: `brew install ffmpeg` (pastikan mendukung filter `subtitles`)
  - Ubuntu: `sudo apt install ffmpeg`
- Disarankan GPU NVIDIA 4 GB+. Tanpa GPU tetap bisa, tetapi lambat (RAM ±8 GB+).
- Internet saat pertama kali (mengunduh model ±3 GB).

## Menjalankan
- Windows: klik dua kali `run_windows.bat`
- macOS/Linux: `./run_mac_linux.sh`

Lalu buka http://localhost:5000

### GPU NVIDIA di Windows
`pip` bisa memasang PyTorch versi CPU. Jika label di pojok kanan atas bertuliskan CPU,
aktifkan venv lalu pasang PyTorch CUDA sesuai perintah di https://pytorch.org/get-started/locally/

### Coba tampilan tanpa model AI
    pip install flask
    python app.py --demo
Subtitle pada mode demo hanya contoh. ffmpeg tetap diperlukan.

## Memasang adapter LoRA hasil training
Di Colab, jalankan sel ini (setelah sel training):

    !zip -r adapter.zip adapter_qwen_ja_id
    from google.colab import files
    files.download("adapter.zip")

Ekstrak, lalu salin isinya ke folder `adapter_qwen_ja_id/` di proyek ini.
Tanpa adapter, aplikasi memakai model dasar + few-shot.

## Pengaturan (environment variable)
| Nama | Default | Keterangan |
|---|---|---|
| PORT | 5000 | Ganti jika port terpakai (macOS sering memakai 5000) |
| WHISPER_SIZE | base | `small` / `medium` lebih akurat, lebih berat |
| WHISPER_DEVICE | auto | isi `cpu` jika muncul error cuBLAS/cuDNN |

## Struktur
    app.py            server Flask dan API
    pipeline.py       Whisper, Qwen + LoRA, SRT, ffmpeg
    templates/        halaman HTML
    static/           CSS dan JavaScript
    jobs/             video unggahan & hasil (boleh dihapus)

## Catatan
- Setiap video memuat ulang model agar hemat VRAM, seperti di notebook.
- Riwayat pekerjaan hilang saat server dimatikan.
- Untuk pemakaian lokal saja (tidak ada login).
