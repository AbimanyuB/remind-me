# Remind Me

Timebox dan pengingat untuk kerjaan yang sedang dikerjakan atau ditunggu. Catat kerjaannya, kapan harus dicek, dan batas maksimalnya. Contoh: "Input ke DB, nunggu DevOps", cek di menit ke-5 dan ke-30, batas 2 jam.

- Alarm diulang tiap 15 menit sampai dijawab, lalu berhenti setelah 2 jam. Tugasnya tetap ada di daftar.
- Jawab langsung dari notifikasi: **Selesai**, **Belum selesai**, atau **+30 menit**.
- Saat batas waktu habis, alarm hanya bisa diselesaikan atau ditambah waktunya.

## Menjalankan di laptop

Salin `.env.example` menjadi `backend/.env` dan isi. `QSTASH_*` dan `DATABASE_URL` boleh kosong.

```bash
cd backend && uv sync && uv run uvicorn main:app --reload --env-file .env
cd frontend && npm install && npm run dev
```

Buka http://localhost:5173. Alarm hanya jalan selama backend menyala.

Test: `cd backend && uv run pytest && uv run ruff check .` dan `cd frontend && npm run build`.

## Deploy ke Vercel

1. Import repo ini di Vercel, lalu tambahkan database Postgres (Neon) di tab **Storage**.
2. Buat akun gratis di [console.upstash.com](https://console.upstash.com), buka **QStash**, salin `QSTASH_URL` dan `QSTASH_TOKEN`.
3. Isi semua variabel dari `.env.example` di **Environment Variables**, lalu deploy.
4. Di Google Cloud Console, tambahkan alamat webnya ke **Authorized JavaScript origins**.

## Memasang di HP Android

1. Buka webnya di Chrome, lalu menu **⋮ > Tambahkan ke layar utama > Instal**.
2. Buka aplikasinya, ketuk **Nyalakan notifikasi**, lalu **Kirim tes**.
3. Di pengaturan HP, buka notifikasi Remind Me. Pilih suara yang keras dan izinkan tampil di layar kunci.
4. Kalau notifikasi sering telat, set baterai untuk Chrome dan Remind Me ke **Tidak dibatasi**.

Notifikasi web mengikuti mode senyap dan Jangan Ganggu, jadi tidak sekuat alarm bawaan HP.

## Cara kerja

Jadwal disimpan di database. Saat tugas dibuat, server menitipkan satu pesan tertunda ke QStash untuk tiap waktu cek. Pada waktunya, QStash memanggil `/api/wake`, lalu server mencari tugas yang jatuh tempo dan mengirim Web Push. Server tidak mengecek database terus-menerus, supaya database gratisnya bisa tidur.
