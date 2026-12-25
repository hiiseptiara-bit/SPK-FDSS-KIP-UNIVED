import re
import json
import numpy as np
import pandas as pd
import skfuzzy as fuzz

def load_rules(config_path="rules_config.json"):
    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)

def clean_text_value(val, default="Tidak Diketahui"):
    if pd.isna(val) or val is None:
        return default
    cleaned = re.sub(r"\s+", " ", str(val)).strip()
    if cleaned.lower() in ["", "nan", "none", "null"]:
        return default
    return cleaned

def hitung_batas_dinamis(cfg):
    bk = cfg["bobot_khusus"]
    bu = cfg["bobot_prioritas_umum"]
    b_jarak = float(cfg.get("bobot_jarak", 1.0))

    max_desil = max([float(v) for v in bk["desil"].values()]) if bk["desil"] else 0.0
    min_desil = min([float(v) for v in bk["desil"].values()]) if bk["desil"] else 0.0

    skor_max = (
        float(bk["aktif_dtsen"]) + float(bk["no_kip"]) + float(bk["no_kks"]) + max_desil
        + (10 * float(bu["P1"])) + (float(bu["P1"]) * b_jarak)
    )
    skor_min = (
        min_desil
        + (2 * float(bu["P6"])) + (5 * float(bu["P5"])) + (3 * float(bu["P4"]))
        + (float(bu["P5"]) * b_jarak)
    )
    return skor_min, skor_max

def hitung_centroid_4_dimensi(c1_norm, c2_norm, c3_norm, c4_norm):
    x = np.linspace(0, 1, 101)
    kurang_layak = fuzz.trapmf(x, [0.0, 0.0, 0.25, 0.45])
    dipertimbangkan = fuzz.trimf(x, [0.35, 0.50, 0.65])
    layak = fuzz.trimf(x, [0.55, 0.70, 0.85])
    sangat_layak = fuzz.trapmf(x, [0.75, 0.85, 1.0, 1.0])

    skor_gabungan = (0.35 * c1_norm) + (0.25 * c2_norm) + (0.20 * c3_norm) + (0.20 * c4_norm)

    mu_kl = fuzz.interp_membership(x, kurang_layak, skor_gabungan)
    mu_dp = fuzz.interp_membership(x, dipertimbangkan, skor_gabungan)
    mu_ly = fuzz.interp_membership(x, layak, skor_gabungan)
    mu_sl = fuzz.interp_membership(x, sangat_layak, skor_gabungan)

    out_kl = np.fmin(mu_kl, kurang_layak)
    out_dp = np.fmin(mu_dp, dipertimbangkan)
    out_ly = np.fmin(mu_ly, layak)
    out_sl = np.fmin(mu_sl, sangat_layak)
    aggregated = np.fmax(out_kl, np.fmax(out_dp, np.fmax(out_ly, out_sl)))

    if np.sum(aggregated) == 0:
        return float(np.clip(skor_gabungan, 0.0, 1.0))
    return float(fuzz.defuzz(x, aggregated, "centroid"))

def evaluate_applicant(row, cfg):
    skor = 0.0
    gagal_mutlak = False
    alasan_gugur = []
    detail = {}

    bk = cfg["bobot_khusus"]
    bu = cfg["bobot_prioritas_umum"]
    b_jarak = float(cfg.get("bobot_jarak", 1.0))

    # C1: Administrasi & Desil DTSEN
    t_dtsen = clean_text_value(row.get("Aktif DTSEN", "")).lower()
    p_dtsen = bk["aktif_dtsen"] if ("aktif" in t_dtsen and "tidak" not in t_dtsen) else 0
    skor += p_dtsen

    desil_raw = clean_text_value(row.get("Desil DTSEN", ""))
    match = re.search(r"\d+", desil_raw)
    p_desil = 0
    if match:
        d = int(match.group())
        if str(d) in bk["desil"]:
            p_desil = bk["desil"][str(d)]
            skor += p_desil
        elif d >= 5:
            gagal_mutlak = True
            alasan_gugur.append(f"Gugur Mutlak: Desil {d} (Aturan: Desil 5-10 Tidak Memenuhi Syarat)")

    t_kip = clean_text_value(row.get("No. KIP", "-"))
    p_kip = bk["no_kip"] if t_kip.lower() not in ["-", "0", "tidak diketahui", "tidak ada"] else 0
    skor += p_kip

    t_kks = clean_text_value(row.get("No. KKS", "-"))
    p_kks = bk["no_kks"] if t_kks.lower() not in ["-", "0", "tidak diketahui", "tidak ada"] else 0
    skor += p_kks

    c1_skor = p_dtsen + p_desil + p_kip + p_kks
    c1_max = bk["aktif_dtsen"] + bk["no_kip"] + bk["no_kks"] + max(bk["desil"].values())
    detail["C1_Administrasi_Desil"] = c1_skor

    # C2: Kerentanan Ekonomi Orang Tua
    def kasta_pekerjaan(teks, is_ibu=False):
        t = clean_text_value(teks).lower()
        if any(k in t for k in ["belum", "tidak bekerja"]): return bu["P1"]
        if is_ibu and "ibu rumah tangga" in t: return bu["P1"]
        if any(k in t for k in ["buruh", "harian lepas", "pembantu"]): return bu["P2"]
        if any(k in t for k in ["tukang", "tabib", "paraji", "mekanik", "sopir", "pandai besi", "penata", "seniman", "ustadz", "mubaligh"]): return bu["P3"]
        if any(k in t for k in ["perdagangan", "pedagang", "petani", "pekebun", "peternak", "nelayan", "perikanan", "industri", "konstruksi", "transportasi"]): return bu["P4"]
        if any(k in t for k in ["guru", "perawat", "bidan", "karyawan", "swasta", "honorer", "tata usaha", "operator", "wartawan", "pensiunan"]): return bu["P5"]
        return bu["P6"]

    def kasta_penghasilan(teks):
        t = clean_text_value(teks).lower()
        if "tidak berpenghasilan" in t: return bu["P1"]
        elif "<" in t or "kurang" in t or ("1.000.000" in t and "–" not in t and "-" not in t): return bu["P2"]
        elif "1.000.000" in t and "2.500.000" in t: return bu["P3"]
        elif "2.500.001" in t: return bu["P4"]
        return bu["P5"]

    c2_skor = (
        kasta_pekerjaan(row.get("Pekerjaan Ayah", ""), False)
        + kasta_pekerjaan(row.get("Pekerjaan Ibu", ""), True)
        + kasta_penghasilan(row.get("Penghasilan Ayah", ""))
        + kasta_penghasilan(row.get("Penghasilan Ibu", ""))
    )
    skor += c2_skor
    detail["C2_Ekonomi_Ortu"] = c2_skor

    # C3: Kondisi Fisik Hunian & Sanitasi
    t_rumah = clean_text_value(row.get("Kepemilikan Rumah", "")).lower()
    p_rumah = bu["P1"] if ("bebas sewa" in t_rumah or "menumpang" in t_rumah) else (bu["P2"] if ("kontrak" in t_rumah or "sewa" in t_rumah) else (bu["P3"] if "milik sendiri" in t_rumah else bu["P4"]))

    t_listrik = clean_text_value(row.get("Sumber Listrik", "")).lower()
    p_listrik = bu["P1"] if "tidak ada" in t_listrik else (bu["P2"] if "menumpang" in t_listrik else (bu["P3"] if ("genset" in t_listrik or "mandiri" in t_listrik) else bu["P4"]))

    t_tanah = clean_text_value(row.get("Luas Tanah", "")).lower()
    p_tanah = bu["P1"] if ("tidak memiliki" in t_tanah or "0 m2" in t_tanah) else (bu["P2"] if ("< 50" in t_tanah or "sempit" in t_tanah) else (bu["P3"] if "50-100" in t_tanah else (bu["P4"] if "101-200" in t_tanah else bu["P5"])))

    col_b = "Luas Bangunan" if "Luas Bangunan" in row else "Sumber Bangunan"
    t_bangunan = clean_text_value(row.get(col_b, "")).lower()
    p_bangunan = bu["P1"] if ("< 21" in t_bangunan or "darurat" in t_bangunan) else (bu["P2"] if ("21 - 36" in t_bangunan or "21-36" in t_bangunan) else (bu["P3"] if "37-60" in t_bangunan else (bu["P4"] if "61-100" in t_bangunan else bu["P5"])))

    t_air = clean_text_value(row.get("Sumber Air", "")).lower()
    p_air = bu["P1"] if any(w in t_air for w in ["mata air", "sungai", "danau", "waduk", "hujan"]) else (bu["P2"] if "sumur gali" in t_air else (bu["P3"] if ("bor" in t_air or "pompa" in t_air) else bu["P4"]))

    t_mck = clean_text_value(row.get("MCK", "")).lower()
    p_mck = bu["P1"] if "berbagi" in t_mck else (bu["P2"] if "diluar" in t_mck else bu["P3"])

    c3_skor = p_rumah + p_listrik + p_tanah + p_bangunan + p_air + p_mck
    skor += c3_skor
    detail["C3_Hunian_Sanitasi"] = c3_skor

    # C4: Beban Tanggungan, Prestasi, & Jarak Wilayah
    t_prestasi = clean_text_value(row.get("Prestasi Siswa", "")).lower()
    p_prestasi = bu["P1"] if "nasional" in t_prestasi else (bu["P2"] if ("provinsi" in t_prestasi or "provensi" in t_prestasi) else (bu["P3"] if ("kabupaten" in t_prestasi or "kota" in t_prestasi) else (bu["P4"] if "sekolah" in t_prestasi else bu["P5"])))

    t_tanggungan = clean_text_value(row.get("Jumlah Tanggungan", "")).lower()
    p_tanggungan = bu["P1"] if (">6" in t_tanggungan or "6" in t_tanggungan) else (bu["P2"] if "5" in t_tanggungan else (bu["P3"] if "4" in t_tanggungan else (bu["P4"] if "3" in t_tanggungan else (bu["P5"] if "2" in t_tanggungan else bu["P6"]))))

    try:
        jarak_km = float(row.get("Jarak Pusat Kota (KM)", 10.0))
        if np.isnan(jarak_km): jarak_km = 10.0
    except Exception:
        jarak_km = 10.0

    if jarak_km > 30: p_jarak = bu["P1"] * b_jarak
    elif jarak_km >= 21: p_jarak = bu["P2"] * b_jarak
    elif jarak_km >= 11: p_jarak = bu["P3"] * b_jarak
    elif jarak_km >= 5: p_jarak = bu["P4"] * b_jarak
    else: p_jarak = bu["P5"] * b_jarak

    c4_skor = p_prestasi + p_tanggungan + p_jarak
    skor += c4_skor
    detail["C4_Tanggungan_Prestasi_Jarak"] = round(c4_skor, 2)

    SKOR_MIN, SKOR_MAX = hitung_batas_dinamis(cfg)

    if gagal_mutlak:
        indeks_fuzzy = 0.0
        kategori_fdss = "GUGUR ADMINISTRATIF"
    else:
        c1_norm = np.clip(c1_skor / max(1.0, c1_max), 0.0, 1.0)
        c2_norm = np.clip(c2_skor / (4 * bu["P1"]), 0.0, 1.0)
        c3_norm = np.clip(c3_skor / (6 * bu["P1"]), 0.0, 1.0)
        c4_norm = np.clip(c4_skor / ((2 * bu["P1"]) + (bu["P1"] * b_jarak)), 0.0, 1.0)

        indeks_fuzzy = hitung_centroid_4_dimensi(c1_norm, c2_norm, c3_norm, c4_norm)
        fm = cfg["fuzzy_membership"]
        if indeks_fuzzy >= fm["sangat_layak_min"]: kategori_fdss = "SANGAT LAYAK"
        elif indeks_fuzzy >= fm["layak_min"]: kategori_fdss = "LAYAK"
        elif indeks_fuzzy >= fm["dipertimbangkan_min"]: kategori_fdss = "DIPERTIMBANGKAN"
        else: kategori_fdss = "KURANG LAYAK"

    return {
        "Skor_Pakar": round(skor, 2),
        "Indeks_Fuzzy": round(indeks_fuzzy, 4),
        "Kategori_Keputusan": kategori_fdss,
        "Flag_Gugur": gagal_mutlak,
        "Keterangan": "; ".join(alasan_gugur) if alasan_gugur else "Memenuhi Syarat Administratif",
        "Detail_Poin": detail
    }
