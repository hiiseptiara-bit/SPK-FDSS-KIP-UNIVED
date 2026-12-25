import os
import io
import json
import time
import shutil
import sqlite3
import hashlib
from datetime import datetime
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from fdss_engine import load_rules, evaluate_applicant

st.set_page_config(
    page_title="SPK KIP Kuliah - Universitas Lembah Dempo",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded"
)

st.markdown("""
<style>
    @import url('https://googleapis.com');
    html, body, [class*="css"] { font-family: 'Plus Jakarta Sans', sans-serif; }
    .hero-header {
        background: linear-gradient(135deg, #0B192C 0%, #1E3E62 60%, #2C5364 100%);
        padding: 1.8rem 2.2rem;
        border-radius: 16px;
        color: #FFFFFF;
        margin-bottom: 1.5rem;
        border-left: 6px solid #F59E0B;
    }
    .kpi-card {
        background: #FFFFFF;
        padding: 1.1rem;
        border-radius: 12px;
        border: 1px solid #E2E8F0;
        text-align: center;
    }
</style>
""", unsafe_allow_html=True)

DB_FILE = "data_kip_persisten.db"

def hash_pwd(pwd):
    return hashlib.sha256(pwd.encode("utf-8")).hexdigest()

def mask_nik(nik_str):
    s = str(nik_str).strip()
    if len(s) >= 8:
        return s[:6] + "*" * (len(s) - 8) + s[-2:]
    return "******"

def get_db_connection():
    conn = sqlite3.connect(DB_FILE, timeout=30, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn

def init_database():
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL, nama_lengkap TEXT NOT NULL,
        role TEXT NOT NULL, no_pendaftaran TEXT, created_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS calon_pendaftar (
        no_pendaftaran TEXT PRIMARY KEY, nik TEXT, nama_siswa TEXT NOT NULL,
        asal_sekolah TEXT, prodi TEXT, aktif_dtsen TEXT, desil_dtsen TEXT,
        no_kip TEXT, no_kks TEXT, pekerjaan_ayah TEXT, pekerjaan_ibu TEXT,
        penghasilan_ayah TEXT, penghasilan_ibu TEXT, kepemilikan_rumah TEXT,
        sumber_listrik TEXT, luas_tanah TEXT, luas_bangunan TEXT,
        sumber_air TEXT, mck TEXT, prestasi_siswa TEXT, jumlah_tanggungan TEXT,
        jarak_km REAL DEFAULT 10.0, status_verifikasi TEXT DEFAULT 'Menunggu Verifikasi',
        catatan_operator TEXT DEFAULT '', updated_at TEXT)""")
    # Migrasi aman jika kolom jarak_km belum ada di database lama
    c.execute("PRAGMA table_info(calon_pendaftar)")
    if "jarak_km" not in [col[1] for col in c.fetchall()]:
        c.execute("ALTER TABLE calon_pendaftar ADD COLUMN jarak_km REAL DEFAULT 10.0")

    c.execute("""CREATE TABLE IF NOT EXISTS hasil_evaluasi_fdss (
        eval_id INTEGER PRIMARY KEY AUTOINCREMENT, no_pendaftaran TEXT UNIQUE,
        skor_pakar REAL, indeks_fuzzy REAL, kategori_keputusan TEXT,
        flag_gugur INTEGER, keterangan TEXT, rincian_json TEXT, evaluated_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS calon_penerima (
        nominasi_id INTEGER PRIMARY KEY AUTOINCREMENT, no_pendaftaran TEXT UNIQUE,
        nama_siswa TEXT, prodi TEXT, indeks_fuzzy REAL, peringkat_prodi INTEGER,
        diverifikasi_oleh TEXT, tanggal_nominasi TEXT, status_rekomendasi TEXT DEFAULT 'Direkomendasikan')""")
    c.execute("""CREATE TABLE IF NOT EXISTS penetapan_final (
        sk_id INTEGER PRIMARY KEY AUTOINCREMENT, nomor_sk TEXT, no_pendaftaran TEXT UNIQUE,
        nama_siswa TEXT, asal_sekolah TEXT, prodi TEXT, indeks_fuzzy REAL,
        status_penetapan TEXT DEFAULT 'DITETAPKAN SEBAGAI PENERIMA KIP KULIAH',
        ditetapkan_oleh TEXT, tanggal_penetapan TEXT)""")

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute("INSERT OR IGNORE INTO users (username, password_hash, nama_lengkap, role, no_pendaftaran, created_at) VALUES (?, ?, ?, 'admin', NULL, ?)",
              ("admin", hash_pwd("adminunived2026"), "Administrator Utama SPK Unived", now_str))
    c.execute("INSERT OR IGNORE INTO users (username, password_hash, nama_lengkap, role, no_pendaftaran, created_at) VALUES (?, ?, ?, 'operator', NULL, ?)",
              ("operator", hash_pwd("unived2026"), "Operator Seleksi Kemahasiswaan", now_str))
    conn.commit()
    conn.close()

init_database()
cfg = load_rules("rules_config.json")

if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
    st.session_state.user_role = "publik"
    st.session_state.username = ""
    st.session_state.nama_lengkap = "Pengunjung Publik"
    st.session_state.no_pendaftaran = None

st.markdown("""
<div class="hero-header">
    <h1>🎓 Sistem Pendukung Keputusan Seleksi KIP Kuliah</h1>
    <p><b>Universitas Lembah Dempo</b> • Metode <i>Fuzzy Decision Support System (FDSS)</i> (15 Kriteria & Centroid Defuzzification)</p>
</div>
""", unsafe_allow_html=True)

with st.sidebar:
    if st.session_state.logged_in:
        st.success(f"Login: **{st.session_state.nama_lengkap}** ({st.session_state.user_role.upper()})")
        if st.button("🚪 Keluar (Logout)", use_container_width=True):
            st.session_state.logged_in = False
            st.session_state.user_role = "publik"
            st.rerun()
    else:
        st.info("Mode: **Publikasi Umum**")

    nav_options = ["🌐 Portal Publik & Transparansi Hasil"]
    if not st.session_state.logged_in:
        nav_options.append("🔐 Login / Registrasi Akun")
    elif st.session_state.user_role == "pendaftar":
        nav_options.append("🎓 Portal Calon Pendaftar")
    elif st.session_state.user_role == "operator":
        nav_options.append("📋 Portal Operator Kemahasiswaan")
    elif st.session_state.user_role == "admin":
        nav_options.extend(["🛡️ Portal Administrator Utama", "📋 Portal Operator Kemahasiswaan"])

    selected_portal = st.radio("Pilih Portal:", nav_options)

# ==============================================================================
# 1. PORTAL PUBLIK & TRANSPARANSI HASIL
# ==============================================================================
if selected_portal == "🌐 Portal Publik & Transparansi Hasil":
    conn = get_db_connection()
    df_pub = pd.read_sql_query("SELECT p.*, e.indeks_fuzzy, e.kategori_keputusan FROM calon_pendaftar p LEFT JOIN hasil_evaluasi_fdss e ON p.no_pendaftaran = e.no_pendaftaran", conn)
    df_sk = pd.read_sql_query("SELECT * FROM penetapan_final ORDER BY indeks_fuzzy DESC", conn)
    conn.close()

    c1, c2, c3 = st.columns(3)
    c1.metric("Total Pendaftar", len(df_pub))
    c2.metric("Berkas Terverifikasi", len(df_pub[df_pub["status_verifikasi"] == "Terverifikasi"]) if not df_pub.empty else 0)
    c3.metric("Penerima Ditetapkan SK", len(df_sk))

    t1, t2, t3 = st.tabs(["📊 Statistik & Grafik FDSS", "🔎 Cek Kelulusan (Privasi NIK)", "🏆 Pengumuman SK Final"])
    with t1:
        if not df_pub.empty:
            fig = px.histogram(df_pub, x="kategori_keputusan", color="kategori_keputusan", title="Distribusi Keputusan Seleksi FDSS", text_auto=True)
            st.plotly_chart(fig, use_container_width=True)
    with t2:
        cari = st.text_input("Masukkan Nomor Pendaftaran (Contoh: KIP2026-0001):")
        if st.button("🔍 Cari Status"):
            hasil = df_pub[df_pub["no_pendaftaran"] == cari.strip()]
            if hasil.empty:
                st.error("Nomor Pendaftaran tidak ditemukan.")
            else:
                r = hasil.iloc[0]
                st.success(f"Nama: **{r['nama_siswa']}** | NIK: `{mask_nik(r['nik'])}` (Dilindungi)")
                st.write(f"Program Studi: **{r['prodi']}** | Kategori FDSS: **{r['kategori_keputusan']}** (Indeks: `{r['indeks_fuzzy']}`)")
    with t3:
        st.dataframe(df_sk, use_container_width=True, hide_index=True)

# ==============================================================================
# LOGIN / REGISTRASI
# ==============================================================================
elif selected_portal == "🔐 Login / Registrasi Akun":
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("🔑 Login Sistem")
        with st.form("login_f"):
            u = st.text_input("Username / No. Pendaftaran")
            p = st.text_input("Password", type="password")
            if st.form_submit_button("Masuk"):
                conn = get_db_connection()
                cur = conn.cursor()
                cur.execute("SELECT username, nama_lengkap, role, no_pendaftaran FROM users WHERE username=? AND password_hash=?", (u.strip(), hash_pwd(p)))
                row = cur.fetchone()
                conn.close()
                if row:
                    st.session_state.logged_in = True
                    st.session_state.username, st.session_state.nama_lengkap, st.session_state.user_role, st.session_state.no_pendaftaran = row
                    st.rerun()
                else:
                    st.error("Username atau Password salah.")
    with col2:
        st.subheader("📝 Daftar Akun Baru")
        with st.form("reg_f"):
            rn = st.text_input("Nama Lengkap")
            rnik = st.text_input("NIK (16 Digit)")
            rp = st.text_input("Password", type="password")
            if st.form_submit_button("Buat Akun"):
                if rn and rp:
                    conn = get_db_connection()
                    cur = conn.cursor()
                    cur.execute("SELECT COUNT(*) FROM calon_pendaftar")
                    no_baru = f"KIP2026-{str(cur.fetchone()[0] + 1).zfill(4)}"
                    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    cur.execute("INSERT INTO users (username, password_hash, nama_lengkap, role, no_pendaftaran, created_at) VALUES (?,?,?,'pendaftar',?,?)", (no_baru, hash_pwd(rp), rn.strip(), no_baru, now_s))
                    cur.execute("INSERT INTO calon_pendaftar (no_pendaftaran, nik, nama_siswa, updated_at) VALUES (?,?,?,?)", (no_baru, rnik.strip(), rn.strip(), now_s))
                    conn.commit()
                    conn.close()
                    st.success(f"Berhasil! Username Anda: **{no_baru}**. Silakan login di sebelah kiri.")

# ==============================================================================
# 2. PORTAL CALON PENDAFTAR
# ==============================================================================
elif selected_portal == "🎓 Portal Calon Pendaftar":
    no_p = st.session_state.no_pendaftaran
    st.subheader(f"🎓 Formulir & Evaluasi Real-Time ({no_p})")
    with st.form("form_mhs"):
        c1, c2, c3 = st.columns(3)
        with c1:
            nama_s = st.text_input("Nama Lengkap", value=st.session_state.nama_lengkap)
            nik_s = st.text_input("NIK")
            sekolah_s = st.text_input("Asal Sekolah")
            prodi_s = st.selectbox("Program Studi", ["Informatika", "Sistem Informasi", "Manajemen", "Akuntansi", "Bisnis Digital"])
            dtsen_s = st.selectbox("Aktif DTSEN", ["Aktif", "Tidak Aktif"])
            desil_s = st.selectbox("Desil DTSEN", [f"Desil {i}" for i in range(1, 11)])
            kip_s = st.text_input("No. KIP", value="-")
            kks_s = st.text_input("No. KKS", value="-")
        with c2:
            pk_ayah = st.selectbox("Pekerjaan Ayah", ["Belum / Tidak Bekerja", "Buruh Harian Lepas", "Sopir", "Petani / Pekebun", "Karyawan Swasta"])
            pk_ibu = st.selectbox("Pekerjaan Ibu", ["Ibu Rumah Tangga", "Belum / Tidak Bekerja", "Buruh Tani / Perkebunan", "Pedagang", "Guru"])
            ph_ayah = st.selectbox("Penghasilan Ayah", ["Tidak Berpenghasilan", "< Rp 1.000.000 / bulan", "Rp 1.000.000 – Rp 2.500.000 / bulan", "> Rp 4.000.000 / bulan"])
            ph_ibu = st.selectbox("Penghasilan Ibu", ["Tidak Berpenghasilan", "< Rp 1.000.000 / bulan", "Rp 1.000.000 – Rp 2.500.000 / bulan", "> Rp 4.000.000 / bulan"])
            tanggungan_s = st.selectbox("Jumlah Tanggungan", [">6", "5", "4", "3", "2", "1"])
            prestasi_s = st.selectbox("Prestasi Siswa", ["Tingkat Nasional", "Tingkat Provinsi", "Tingkat Kabupaten/Kota", "Tingkat Sekolah", "Tidak Ada Prestasi"])
            jarak_s = st.number_input("Jarak Pusat Kota Pagar Alam (KM)", min_value=1.0, max_value=100.0, value=15.0, step=0.5)
        with c3:
            rumah_s = st.selectbox("Kepemilikan Rumah", ["Bebas Sewa / Menumpang", "Kontrak / Sewa", "Milik Sendiri"])
            listrik_s = st.selectbox("Sumber Listrik", ["Tidak Ada Listrik", "Menumpang (Sambungan dari pihak lain)", "PLN"])
            tanah_s = st.selectbox("Luas Tanah", ["Tidak Memiliki Tanah (0 M2)", "Sangat Sempit / Padat (< 50 M2)", "Sederhana / Standar Subsidi (50-100 M2)", "Sangat Luas (> 200 M2)"])
            bangunan_s = st.selectbox("Luas Bangunan", ["Sangat Sempit / Hunian Darurat (< 21 M2)", "Kecil / Standar MBR (21 - 36 M2)", "Sederhana Menengah (37-60 M2)", "Besar (> 100 M2)"])
            air_s = st.selectbox("Sumber Air", ["Mata Air", "Sumur Gali Terlindung", "Sumur Bor / Pompa Listrik", "Leding / PDAM"])
            mck_s = st.selectbox("MCK", ["Berbagi Pakai", "Kepemilikan Sendiri Diluar", "Kepemilikan Sendiri Didalam"])

        if st.form_submit_button("💾 Simpan & Hitung Skor FDSS", use_container_width=True):
            payload = {
                "Aktif DTSEN": dtsen_s, "Desil DTSEN": desil_s, "No. KIP": kip_s, "No. KKS": kks_s,
                "Pekerjaan Ayah": pk_ayah, "Pekerjaan Ibu": pk_ibu, "Penghasilan Ayah": ph_ayah, "Penghasilan Ibu": ph_ibu,
                "Kepemilikan Rumah": rumah_s, "Sumber Listrik": listrik_s, "Luas Tanah": tanah_s, "Luas Bangunan": bangunan_s,
                "Sumber Air": air_s, "MCK": mck_s, "Prestasi Siswa": prestasi_s, "Jumlah Tanggungan": tanggungan_s,
                "Jarak Pusat Kota (KM)": jarak_s
            }
            res = evaluate_applicant(payload, cfg)
            now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn = get_db_connection()
            conn.execute("""INSERT OR REPLACE INTO calon_pendaftar VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'Menunggu Verifikasi','',?)""",
                         (no_p, nik_s, nama_s, sekolah_s, prodi_s, dtsen_s, desil_s, kip_s, kks_s, pk_ayah, pk_ibu, ph_ayah, ph_ibu, rumah_s, listrik_s, tanah_s, bangunan_s, air_s, mck_s, prestasi_s, tanggungan_s, jarak_s, now_s))
            conn.execute("""INSERT OR REPLACE INTO hasil_evaluasi_fdss (no_pendaftaran, skor_pakar, indeks_fuzzy, kategori_keputusan, flag_gugur, keterangan, rincian_json, evaluated_at) VALUES (?,?,?,?,?,?,?,?)""",
                         (no_p, res["Skor_Pakar"], res["Indeks_Fuzzy"], res["Kategori_Keputusan"], 1 if res["Flag_Gugur"] else 0, res["Keterangan"], json.dumps(res["Detail_Poin"]), now_s))
            conn.commit()
            conn.close()
            st.success(f"Tersimpan! Skor Pakar: **{res['Skor_Pakar']}** | Indeks Fuzzy: **{res['Indeks_Fuzzy']}** ({res['Kategori_Keputusan']})")

# ==============================================================================
# 3. PORTAL OPERATOR KEMAHASISWAAN (DENGAN SIMULASI WHAT-IF ANALYSIS)
# ==============================================================================
elif selected_portal == "📋 Portal Operator Kemahasiswaan":
    st.subheader("📋 Portal Operator & Simulasi What-If Analysis")
    conn = get_db_connection()
    df_op = pd.read_sql_query("""
        SELECT p.no_pendaftaran, p.nama_siswa, p.prodi, p.desil_dtsen, p.jarak_km, p.status_verifikasi,
               e.skor_pakar, e.indeks_fuzzy, e.kategori_keputusan, e.flag_gugur
        FROM calon_pendaftar p LEFT JOIN hasil_evaluasi_fdss e ON p.no_pendaftaran = e.no_pendaftaran
        ORDER BY e.flag_gugur ASC, e.indeks_fuzzy DESC
    """, conn)
    conn.close()

    st.markdown("### 🎛️ Simulasi Interaktif What-If Analysis (Ambang Batas Kelayakan)")
    sim_cutoff = st.slider("Geser Ambang Batas Minimal Indeks Fuzzy untuk Lolos Kuota:", 0.30, 0.95, float(cfg["fuzzy_membership"]["layak_min"]), 0.01)
    df_lolos_sim = df_op[(df_op["flag_gugur"] == 0) & (df_op["indeks_fuzzy"] >= sim_cutoff)]
    st.info(f"📊 **Hasil Simulasi Real-Time:** Dengan ambang batas `Indeks Fuzzy >= {sim_cutoff:.2f}`, terdapat **{len(df_lolos_sim)} kandidat** yang memenuhi syarat lolos kuota.")

    st.divider()
    st.dataframe(df_op, use_container_width=True, hide_index=True)

    if not df_op.empty:
        c1, c2 = st.columns(2)
        with c1:
            sel_id = st.selectbox("Pilih No. Pendaftaran untuk Verifikasi:", df_op["no_pendaftaran"].tolist())
        with c2:
            st_ver = st.selectbox("Status Verifikasi Lapangan:", ["Terverifikasi", "Berkas Tidak Valid", "Menunggu Verifikasi"])
        if st.button("✅ Simpan Verifikasi & Nominasikan"):
            row_s = df_op[df_op["no_pendaftaran"] == sel_id].iloc[0]
            now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn = get_db_connection()
            conn.execute("UPDATE calon_pendaftar SET status_verifikasi=?, updated_at=? WHERE no_pendaftaran=?", (st_ver, now_s, sel_id))
            if st_ver == "Terverifikasi" and row_s["flag_gugur"] == 0:
                conn.execute("INSERT OR REPLACE INTO calon_penerima (no_pendaftaran, nama_siswa, prodi, indeks_fuzzy, peringkat_prodi, diverifikasi_oleh, tanggal_nominasi) VALUES (?,?,?,?,1,?,?)",
                             (sel_id, row_s["nama_siswa"], row_s["prodi"], float(row_s["indeks_fuzzy"]), st.session_state.username, now_s))
            else:
                conn.execute("DELETE FROM calon_penerima WHERE no_pendaftaran=?", (sel_id,))
            conn.commit()
            conn.close()
            st.success("Status verifikasi & nominasi diperbarui!")
            st.rerun()

# ==============================================================================
# 4. PORTAL ADMINISTRATOR UTAMA (AUTO-BACKUP + BATCH RE-EVALUATION + SK)
# ==============================================================================
elif selected_portal == "🛡️ Portal Administrator Utama":
    st.subheader("🛡️ Portal Administrator Utama")
    tab_a1, tab_a2 = st.tabs(["⚙️ Editor Bobot (Auto-Backup & Batch Re-Evaluation)", "📜 Penerbitan SK Final"])

    with tab_a1:
        c1, c2 = st.columns(2)
        with c1:
            b_dtsen = st.number_input("Bobot Aktif DTSEN", value=int(cfg["bobot_khusus"]["aktif_dtsen"]))
            b_kip = st.number_input("Bobot No. KIP", value=int(cfg["bobot_khusus"]["no_kip"]))
            b_kks = st.number_input("Bobot No. KKS", value=int(cfg["bobot_khusus"]["no_kks"]))
            b_jarak_in = st.number_input("Pengali Bobot Jarak KM", value=float(cfg.get("bobot_jarak", 1.0)), step=0.1)
        with c2:
            d1 = st.number_input("Bobot Desil 1", value=int(cfg["bobot_khusus"]["desil"]["1"]))
            d2 = st.number_input("Bobot Desil 2", value=int(cfg["bobot_khusus"]["desil"]["2"]))
            d3 = st.number_input("Bobot Desil 3", value=int(cfg["bobot_khusus"]["desil"]["3"]))
            d4 = st.number_input("Bobot Desil 4", value=int(cfg["bobot_khusus"]["desil"]["4"]))

        if st.button("🔄 Auto-Backup Config & Batch Re-Evaluation", use_container_width=True):
            # 1. Mekanisme Auto-Backup ke folder 05_SISTEM_UPDATE_AMAN
            backup_dir = os.path.join("..", "05_SISTEM_UPDATE_AMAN", "backup_otomatis")
            os.makedirs(backup_dir, exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            if os.path.exists("rules_config.json"):
                shutil.copy2("rules_config.json", os.path.join(backup_dir, f"rules_config_backup_{ts}.json"))

            # 2. Simpan Config Baru
            cfg["bobot_khusus"]["aktif_dtsen"] = b_dtsen
            cfg["bobot_khusus"]["no_kip"] = b_kip
            cfg["bobot_khusus"]["no_kks"] = b_kks
            cfg["bobot_jarak"] = b_jarak_in
            cfg["bobot_khusus"]["desil"] = {"1": d1, "2": d2, "3": d3, "4": d4}
            cfg["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open("rules_config.json", "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=4)

            # 3. Batch Re-Evaluation ke tabel hasil_evaluasi_fdss
            conn = get_db_connection()
            df_re = pd.read_sql_query("SELECT * FROM calon_pendaftar", conn)
            for _, r in df_re.iterrows():
                mapped = {
                    "Aktif DTSEN": r["aktif_dtsen"], "Desil DTSEN": r["desil_dtsen"], "No. KIP": r["no_kip"], "No. KKS": r["no_kks"],
                    "Pekerjaan Ayah": r["pekerjaan_ayah"], "Pekerjaan Ibu": r["pekerjaan_ibu"], "Penghasilan Ayah": r["penghasilan_ayah"],
                    "Penghasilan Ibu": r["penghasilan_ibu"], "Kepemilikan Rumah": r["kepemilikan_rumah"], "Sumber Listrik": r["sumber_listrik"],
                    "Luas Tanah": r["luas_tanah"], "Luas Bangunan": r["luas_bangunan"], "Sumber Air": r["sumber_air"], "MCK": r["mck"],
                    "Prestasi Siswa": r["prestasi_siswa"], "Jumlah Tanggungan": r["jumlah_tanggungan"], "Jarak Pusat Kota (KM)": r["jarak_km"]
                }
                res = evaluate_applicant(mapped, cfg)
                conn.execute("""UPDATE hasil_evaluasi_fdss SET skor_pakar=?, indeks_fuzzy=?, kategori_keputusan=?, flag_gugur=?, keterangan=?, rincian_json=?, evaluated_at=? WHERE no_pendaftaran=?""",
                             (res["Skor_Pakar"], res["Indeks_Fuzzy"], res["Kategori_Keputusan"], 1 if res["Flag_Gugur"] else 0, res["Keterangan"], json.dumps(res["Detail_Poin"]), cfg["last_updated"], r["no_pendaftaran"]))
            conn.commit()
            conn.close()
            st.success(f"Auto-backup berhasil & seluruh {len(df_re)} data mahasiswa telah dihitung ulang!")

    with tab_a2:
        conn = get_db_connection()
        df_siap = pd.read_sql_query("SELECT c.no_pendaftaran, c.nama_siswa, p.asal_sekolah, c.prodi, c.indeks_fuzzy FROM calon_penerima c JOIN calon_pendaftar p ON c.no_pendaftaran=p.no_pendaftaran ORDER BY c.indeks_fuzzy DESC", conn)
        conn.close()
        no_sk = st.text_input("Nomor SK Rektor:", value="SK/042/UNIVED-KIP/2026")
        kuota = st.number_input("Kuota Penerima:", min_value=1, max_value=500, value=min(10, max(1, len(df_siap))))
        if st.button("🏅 Terbitkan SK Final"):
            terpilih = df_siap.head(int(kuota))
            now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn = get_db_connection()
            conn.execute("DELETE FROM penetapan_final")
            for _, r in terpilih.iterrows():
                conn.execute("INSERT INTO penetapan_final (nomor_sk, no_pendaftaran, nama_siswa, asal_sekolah, prodi, indeks_fuzzy, ditetapkan_oleh, tanggal_penetapan) VALUES (?,?,?,?,?,?,?,?)",
                             (no_sk, r["no_pendaftaran"], r["nama_siswa"], r["asal_sekolah"], r["prodi"], float(r["indeks_fuzzy"]), st.session_state.username, now_s))
            conn.commit()
            conn.close()
            st.success("SK Final berhasil diterbitkan ke Portal Publik!")
