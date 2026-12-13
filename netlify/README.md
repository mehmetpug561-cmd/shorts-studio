# Netlify panel arka ucu

1. Netlify sitesini bu depoya bagla. Dizin: gh-pages dali, kok klasor.
2. GitHub'da ince jeton ac: depo shorts-studio, izin Actions (read/write) + Contents (read).
3. Netlify: Site configuration -> Environment variables -> GITHUB_TOKEN = jeton.
4. Deploy et. Panel once /.netlify/functions yollarini dener, olmazsa eski Worker'a duser.
5. Kontrol: panelde Klip kes -> link yaz -> Tamam; ilerleme cubugu 2 saniyede bir artar.
