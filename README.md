# Nox YT API

yt-dlp tabanlı, Nox Player ile uyumlu (cobalt formatı) YouTube indirme API'si.

## Render'a kurulum
1. Bu klasörü GitHub reposuna yükle.
2. Render > New > Web Service > repoyu seç > Runtime: **Docker** > Plan: Free.
3. Environment: `API_KEY` = kendi uzun rastgele anahtarın.
4. Deploy bitince adresin: `https://ADIN.onrender.com`

## Programda
Admin panelinde API adresi: `https://ADIN.onrender.com/` , API açarı: `API_KEY` değeri.

## Test
curl -X POST https://ADIN.onrender.com/ \
  -H "Authorization: Api-Key ANAHTARIN" -H "Content-Type: application/json" \
  -d '{"url":"https://youtu.be/VIDEO_ID","videoQuality":"720"}'

## Bot engeli (Sign in to confirm you're not a bot)
Render gibi sunucu IP'lerini YouTube sık engeller. Çözüm: tarayıcıdan cookies.txt
çıkarıp Render > Environment > Secret Files'a `cookies.txt` olarak ekle
(`/etc/secrets/cookies.txt`). Kendi hesabını riske atmamak için yan hesap kullan.
