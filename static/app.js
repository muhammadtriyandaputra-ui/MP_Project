const $ = (id) => document.getElementById(id);
const video = $("video");
let file = null, jobId = null, segmen = [], track = null, cues = [];

// ---------- util ----------
async function api(url, opsi) {
  const res = await fetch(url, opsi);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || "Terjadi kesalahan pada server.");
  return data;
}
const kirimJSON = (url, body) =>
  api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

function toast(pesan) {
  const t = $("toast");
  t.textContent = pesan;
  t.hidden = false;
  clearTimeout(t.timer);
  t.timer = setTimeout(() => (t.hidden = true), 5000);
}
const waktu = (d) => `${String(Math.floor(d / 60)).padStart(2, "0")}:${(d % 60).toFixed(1).padStart(4, "0")}`;

// ---------- tema & info ----------
function setTema(t) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("tema", t); } catch {}
}
let tema = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
try { tema = localStorage.getItem("tema") || tema; } catch {}
setTema(tema);
$("tema").onclick = () => setTema(document.documentElement.dataset.theme === "dark" ? "light" : "dark");

api("/api/info").then((i) => {
  $("info").textContent = `${i.perangkat.toUpperCase()} · Whisper ${i.whisper}${i.adapter ? " · LoRA aktif" : ""}`;
  const w = $("peringatan");
  if (i.demo) w.textContent = "Mode demo: subtitle hanya contoh, bukan hasil terjemahan video Anda.";
  else if (i.perangkat === "belum terpasang") w.textContent = "Library AI belum terpasang. Jalankan: pip install -r requirements.txt";
  else if (!i.adapter) w.textContent = "Adapter LoRA belum ditemukan, memakai model dasar + few-shot. Lihat README.";
  w.hidden = !w.textContent;
}).catch(() => ($("info").textContent = "Server tidak terhubung"));

// ---------- tab ----------
document.querySelectorAll(".tab").forEach((btn) => (btn.onclick = () => {
  document.querySelectorAll(".tab").forEach((b) => {
    b.classList.toggle("active", b === btn);
    b.setAttribute("aria-selected", b === btn);
  });
  $("tab-video").hidden = btn.dataset.tab !== "video";
  $("tab-teks").hidden = btn.dataset.tab !== "teks";
}));

// ---------- unggah ----------
const drop = $("drop");
function pilih(f) {
  if (!f) return;
  if (!/\.(mp4|mov|mkv|webm|avi|m4v)$/i.test(f.name)) return toast("Format video tidak didukung.");
  if (f.size > 200 * 1024 * 1024) return toast("Ukuran video melebihi 200 MB.");
  file = f;
  $("nama-file").textContent = `${f.name} (${(f.size / 1048576).toFixed(1)} MB)`;
  $("mulai").disabled = false;
}
$("file").onchange = (e) => pilih(e.target.files[0]);
drop.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("file").click(); } };
["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => pilih(e.dataTransfer.files[0]));

function tampil(panel) {
  ["unggah", "progres", "hasil"].forEach((p) => ($(`panel-${p}`).hidden = p !== panel));
}

$("mulai").onclick = async () => {
  const fd = new FormData();
  fd.append("video", file);
  $("mulai").disabled = true;
  tampil("progres");
  perbarui({ tahap: 0, progres: 2, pesan: "Mengunggah video..." });
  try {
    jobId = (await api("/api/proses", { method: "POST", body: fd })).id;
    await pantau();
  } catch (e) {
    toast(e.message);
    tampil("unggah");
    $("mulai").disabled = false;
  }
};

function perbarui(s) {
  $("isi-bar").style.width = s.progres + "%";
  $("pesan").textContent = s.pesan;
  document.querySelectorAll(".steps li").forEach((li, i) => {
    li.classList.toggle("active", i + 1 === s.tahap);
    li.classList.toggle("done", i + 1 < s.tahap);
  });
}

async function pantau() {
  while (true) {
    const s = await api(`/api/status/${jobId}`);
    perbarui(s);
    if (s.status === "gagal") throw new Error(s.pesan);
    if (s.status === "selesai") return tampilkanHasil(s.segmen);
    await new Promise((r) => setTimeout(r, 1000));
  }
}

// ---------- hasil & editor ----------
function tampilkanHasil(data) {
  segmen = data;
  const ul = $("daftar");
  ul.replaceChildren(...segmen.map((s, i) => {
    const li = document.createElement("li");
    const w = document.createElement("button");
    w.className = "waktu";
    w.textContent = `▶ ${waktu(s.start)} – ${waktu(s.end)}`;
    w.onclick = () => { video.currentTime = s.start; video.play().catch(() => {}); };
    const ja = document.createElement("div");
    ja.className = "ja";
    ja.lang = "ja";
    ja.textContent = s.ja;
    const ta = document.createElement("textarea");
    ta.rows = 2;
    ta.maxLength = 300;
    ta.value = s.id;
    ta.setAttribute("aria-label", `Terjemahan baris ${i + 1}`);
    ta.oninput = () => {
      s.id = ta.value;
      if (cues[i]) cues[i].text = ta.value;
      $("simpan").disabled = false;
    };
    li.append(w, ja, ta);
    return li;
  }));
  $("unduh-video").href = `/file/${jobId}/video?unduh`;
  $("unduh-srt").href = `/file/${jobId}/srt?unduh`;
  $("simpan").disabled = true;
  tampil("hasil");
  mode("edit");
}

// "edit": video asli + subtitle langsung; "render": video dengan subtitle tertanam
function mode(m) {
  $("v-edit").classList.toggle("active", m === "edit");
  $("v-render").classList.toggle("active", m === "render");
  track = track || video.addTextTrack("subtitles", "Indonesia", "id");
  track.mode = "showing";
  cues.forEach((c) => track.removeCue(c));
  cues = [];
  video.onerror = m === "edit" ? () => mode("render") : null; // format asli tak bisa diputar browser
  video.src = `/file/${jobId}/${m === "edit" ? "asli" : "video"}?v=${Date.now()}`;
  if (m === "edit") {
    video.addEventListener("loadedmetadata", () => {
      if (!$("v-edit").classList.contains("active") || cues.length) return;
      track.mode = "showing";
      cues = segmen.map((s) => new VTTCue(s.start, s.end, s.id));
      cues.forEach((c) => track.addCue(c));
    }, { once: true });
  }
}
$("v-edit").onclick = () => mode("edit");
$("v-render").onclick = () => mode("render");

video.ontimeupdate = () => {
  [...$("daftar").children].forEach((li, i) =>
    li.classList.toggle("now", video.currentTime >= segmen[i].start && video.currentTime < segmen[i].end));
};

$("simpan").onclick = async () => {
  const btn = $("simpan");
  btn.disabled = true;
  btn.textContent = "Merender...";
  try {
    await kirimJSON(`/api/render/${jobId}`, { teks: segmen.map((s) => s.id) });
    mode("render");
    toast("Subtitle tersimpan dan video sudah dirender ulang.");
  } catch (e) {
    btn.disabled = false;
    toast(e.message);
  }
  btn.textContent = "Simpan & render ulang";
};

$("baru").onclick = () => {
  if (!$("simpan").disabled && !confirm("Ada perubahan yang belum disimpan. Lanjutkan?")) return;
  video.onerror = null;
  video.pause();
  video.removeAttribute("src");
  video.load();
  file = null;
  $("file").value = "";
  $("nama-file").textContent = "Tarik video ke sini atau klik untuk memilih";
  $("mulai").disabled = true;
  tampil("unggah");
};

// ---------- terjemah teks ----------
document.querySelectorAll(".contoh button").forEach((b) => (b.onclick = () => ($("teks-ja").value = b.textContent)));
$("terjemah").onclick = async () => {
  const btn = $("terjemah"), out = $("hasil-teks");
  btn.disabled = true;
  out.textContent = "Menerjemahkan... (memuat model bisa memakan waktu)";
  try {
    out.textContent = (await kirimJSON("/api/terjemah", { teks: $("teks-ja").value, few_shot: $("few").checked })).hasil;
  } catch (e) {
    out.textContent = "Gagal: " + e.message;
  }
  btn.disabled = false;
};
