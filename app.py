"""Server web lokal. Jalankan: python app.py   (atau: python app.py --demo)"""
import json
import os
import sys
import threading
import uuid
from pathlib import Path

if "--demo" in sys.argv:
    os.environ["DEMO_MODE"] = "1"

from flask import Flask, abort, jsonify, render_template, request, send_from_directory

import pipeline

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024  # 200 MB

JOBS_DIR = Path(__file__).resolve().parent / "jobs"
JOBS_DIR.mkdir(exist_ok=True)
EKSTENSI = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
jobs = {}
kunci_model = threading.Lock()  # hanya satu proses berat sekaligus (hemat VRAM)


def update(jid, **data):
    jobs[jid].update(data)


def proses(jid):
    job, folder = jobs[jid], JOBS_DIR / jid
    try:
        with kunci_model:
            update(jid, status="proses", tahap=1, progres=5, pesan="Mentranskripsi suara Jepang...")
            segmen = pipeline.transkripsi(folder / job["input"],
                                          lambda p: update(jid, progres=5 + int(p * 35)))
            if not segmen:
                raise RuntimeError("Tidak ada ucapan bahasa Jepang yang terdeteksi.")

            update(jid, tahap=2, progres=42, pesan="Memuat model penerjemah (pertama kali mengunduh ±3 GB)...")
            terjemah = pipeline.muat_penerjemah()
            for i, s in enumerate(segmen, 1):
                s["id"] = terjemah(s["ja"])
                update(jid, progres=42 + int(i / len(segmen) * 43),
                       pesan=f"Menerjemahkan kalimat {i}/{len(segmen)}...")
            del terjemah
            pipeline.bersihkan_gpu()

        pipeline.tulis_srt(segmen, folder / "subtitle.srt")
        update(jid, segmen=segmen, tahap=3, progres=88, pesan="Menempelkan subtitle ke video...")
        pipeline.render_video(folder, job["input"])
        update(jid, status="selesai", progres=100, pesan="Selesai")
    except Exception as e:
        app.logger.exception("Proses gagal")
        update(jid, status="gagal", pesan=str(e))


def ambil_job(jid):
    if jid not in jobs:
        abort(404, "Pekerjaan tidak ditemukan. Unggah ulang videonya.")
    return jobs[jid]


@app.get("/")
def beranda():
    return render_template("index.html")


@app.get("/api/info")
def info():
    return jsonify(perangkat=pipeline.perangkat(), adapter=pipeline.ada_adapter(),
                   demo=pipeline.DEMO_MODE, whisper=pipeline.WHISPER_SIZE)


@app.post("/api/proses")
def unggah():
    f = request.files.get("video")
    if not f or not f.filename:
        abort(400, "Pilih file video terlebih dahulu.")
    ext = Path(f.filename).suffix.lower()
    if ext not in EKSTENSI:
        abort(400, "Format tidak didukung. Gunakan MP4, MOV, MKV, WEBM, AVI, atau M4V.")
    jid = uuid.uuid4().hex
    (JOBS_DIR / jid).mkdir()
    f.save(JOBS_DIR / jid / f"input{ext}")
    jobs[jid] = {"status": "antre", "tahap": 0, "progres": 0, "pesan": "Menunggu antrean...",
                 "input": f"input{ext}", "segmen": []}
    threading.Thread(target=proses, args=(jid,), daemon=True).start()
    return jsonify(id=jid)


@app.get("/api/status/<jid>")
def status(jid):
    return jsonify(ambil_job(jid))


@app.post("/api/render/<jid>")
def render_ulang(jid):
    job = ambil_job(jid)
    if job["status"] != "selesai":
        abort(409, "Video masih diproses.")
    data = request.get_json(silent=True) or {}
    teks = data.get("teks")
    if not isinstance(teks, list) or len(teks) != len(job["segmen"]):
        abort(400, "Data subtitle tidak cocok.")
    update(jid, status="proses")
    try:
        for s, t in zip(job["segmen"], teks):
            s["id"] = str(t)[:300]
        pipeline.tulis_srt(job["segmen"], JOBS_DIR / jid / "subtitle.srt")
        pipeline.render_video(JOBS_DIR / jid, job["input"])
    except Exception as e:
        abort(500, str(e))
    finally:
        update(jid, status="selesai")
    return jsonify(ok=True)


@app.post("/api/terjemah")
def terjemah_teks():
    data = request.get_json(silent=True) or {}
    teks = str(data.get("teks", "")).strip()
    if not teks:
        abort(400, "Tulis kalimat bahasa Jepang terlebih dahulu.")
    if len(teks) > 500:
        abort(400, "Maksimal 500 karakter.")
    if not kunci_model.acquire(blocking=False):
        abort(409, "Model sedang dipakai. Coba lagi sebentar.")
    try:
        fungsi = pipeline.muat_penerjemah()
        hasil = fungsi(teks, bool(data.get("few_shot", True)))
        del fungsi
        return jsonify(hasil=hasil)
    except Exception as e:
        app.logger.exception("Terjemahan gagal")
        abort(500, str(e))
    finally:
        pipeline.bersihkan_gpu()
        kunci_model.release()


@app.get("/file/<jid>/<jenis>")
def berkas(jid, jenis):
    job = ambil_job(jid)
    nama = {"asli": job["input"], "video": "hasil.mp4", "srt": "subtitle.srt"}.get(jenis)
    if not nama:
        abort(404)
    unduh = {"video": "video_sub_id.mp4", "srt": "subtitle_id.srt"}.get(jenis)
    return send_from_directory(JOBS_DIR / jid, nama, conditional=True,
                               as_attachment="unduh" in request.args and bool(unduh),
                               download_name=unduh)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(409)
@app.errorhandler(413)
@app.errorhandler(500)
def galat(e):
    pesan = "Ukuran video melebihi 200 MB." if e.code == 413 else e.description
    return jsonify(error=pesan), e.code


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    print(f"\n  Buka di browser: http://localhost:{port}\n")
    app.run(host="127.0.0.1", port=port, threaded=True)
