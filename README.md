# Binance Kaldıraç & Komisyon Tarayıcı

Binance'teki **kaldıraçlı tüm enstrümanları** (USDⓈ-M Futures, COIN-M Futures, isteğe bağlı
Isolated Margin) çeker, **en yüksek kaldıraçtan en düşüğe** sıralar ve her biri için
**maker / taker komisyonunu** doğrudan Binance API'sinden alır.

Sonuçta şunu görürsünüz:

- Hangi coin/kontrat **maker ve taker ücretsiz**
- Hangilerinde **sadece maker** (veya sadece taker) ücretsiz
- Hangileri **ücretli** ve ücret oranı ne kadar (%)
- Her birinin **maksimum kaldıracı** ve o kaldıraçta açılabilecek maksimum pozisyon büyüklüğü

```
# | Piyasa         | Sembol  | Tür       | Max Kaldıraç | Max Kaldıraç Limiti |   Maker |   Taker | Durum
--+----------------+---------+-----------+--------------+---------------------+---------+---------+---------------
1 | USDⓈ-M Futures | BTCUSDT | PERPETUAL |         125x |         50,000 USDT | 0.0200% | 0.0500% | ÜCRETLİ
2 | USDⓈ-M Futures | ETHUSDC | PERPETUAL |         100x |         25,000 USDC | 0.0000% | 0.0400% | MAKER ÜCRETSİZ
...
```
*(Yukarıdaki satırlar örnektir; gerçek değerler sizin hesabınızdan gelir.)*

## Kurulum

```bash
git clone https://github.com/enes133416-ctrl/chat.git
cd chat
git checkout kaldıraccommision
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env    # sonra .env içine API anahtarınızı yazın
```

### API anahtarı

Binance'te kaldıraç kademeleri (`leverageBracket`) ve komisyon oranları (`commissionRate`,
`tradeFee`) **hesaba özel (USER_DATA)** uç noktalardır, bu yüzden API anahtarı gerekir.

1. Binance → Hesap → **API Yönetimi** → yeni API anahtarı oluşturun (HMAC).
2. Sadece **"Enable Reading"** işaretli kalsın. Trade, Futures, Withdraw izinlerini **açmayın**.
3. `.env` dosyasına yazın:
   ```
   BINANCE_API_KEY=...
   BINANCE_API_SECRET=...
   ```

> `.env` dosyası `.gitignore` içindedir, GitHub'a gönderilmez.

## Bilgisayarsız: GitHub Actions'ta çalıştırma

Bilgisayarınız yoksa raporu GitHub'ın sunucularında (telefondan bile) çalıştırabilirsiniz.

1. **API anahtarını secret olarak ekleyin:** Repo → **Settings** → **Secrets and variables** →
   **Actions** → **New repository secret**:
   - `BINANCE_API_KEY` → API anahtarınız
   - `BINANCE_API_SECRET` → secret anahtarınız
2. **Çalıştırın:** Repo → **Actions** → **Binance kaldıraç & komisyon raporu** →
   **Run workflow** → piyasa ve filtreyi seçin → **Run workflow**.
3. **Sonuç:** Çalışma bitince sayfanın **Summary** kısmında tam tablo görünür.
   CSV/JSON/Markdown dosyaları en altta **Artifacts → binance-rapor** içinden indirilir.

> ⚠️ **Ülke engeli:** GitHub'ın sunucuları ABD'dedir ve Binance ABD'den gelen istekleri
> engeller (HTTP 451). İş akışı önce bunu kontrol eder. Engellenirse, Binance'in desteklediği
> bir ülkedeki bir proxy adresini `BINANCE_PROXY` secret'ı olarak ekleyin
> (ör. `http://kullanici:sifre@host:port` veya `socks5h://kullanici:sifre@host:port`).
> Proxy'ye güvenmeniz gerekir: istekler (API anahtarınızın başlığı dahil) ondan geçer.
> Yine de anahtar yalnızca okuma izinli olduğu için işlem yapılamaz, para çekilemez.

## Kullanım

```bash
# Tüm USDⓈ-M + COIN-M vadeli işlemler: kaldıraç sırası + komisyon
python -m binance_leverage

# Sonuçları dosyaya da kaydet (Excel'de açılabilen CSV, JSON, Markdown)
python -m binance_leverage --csv rapor.csv --json rapor.json --md rapor.md

# Sadece maker VE taker ücretsiz olanlar
python -m binance_leverage --only free

# Maker ücretsiz olanlar (taker ücretli olabilir)
python -m binance_leverage --only maker-free

# Herhangi bir tarafı ücretsiz olanlar
python -m binance_leverage --only any-free

# Izole margin dahil tüm piyasalar
python -m binance_leverage --markets usdm coinm margin

# Sadece kaldıraç listesi (komisyon çekmeden, saniyeler içinde)
python -m binance_leverage --no-fees

# En yüksek kaldıraçlı ilk 50 enstrüman
python -m binance_leverage --top 50

# Belirli semboller
python -m binance_leverage --symbols BTCUSDT ETHUSDT SOLUSDT
```

| Parametre | Açıklama |
|---|---|
| `--markets usdm coinm margin` | Taranacak piyasalar (varsayılan `usdm coinm`) |
| `--symbols ...` | Sadece belirtilen semboller |
| `--top N` | En yüksek kaldıraçlı ilk N enstrüman |
| `--min-leverage N` | N'den düşük kaldıraçlıları gizle |
| `--only` | `all`, `free`, `maker-free`, `taker-free`, `any-free`, `paid`, `unknown` |
| `--no-fees` | Komisyonları çekme |
| `--csv / --json / --md` | Çıktı dosyaları |
| `-q` / `-v` | Sessiz / detaylı mod |

### Komisyon durumları

| Durum | Anlamı |
|---|---|
| `ÜCRETSİZ` | maker = 0 ve taker = 0 |
| `MAKER ÜCRETSİZ` | maker ≤ 0, taker ücretli |
| `TAKER ÜCRETSİZ` | taker ≤ 0, maker ücretli |
| `(maker iade)` | maker oranı negatif: emir başına size ödeme (rebate) yapılır |
| `ÜCRETLİ` | ikisi de ücretli |
| `BİLİNMİYOR` | o sembol için komisyon çekilemedi |

## Ne kadar sürer?

Binance, `commissionRate` isteğini sembol başına tek tek verir ve her istek **20 ağırlık**
sayılır (dakikada 2400 limit → dakikada ~120 sembol). Tüm USDⓈ-M sembolleri için
komisyon çekmek bu yüzden **birkaç dakika** sürer. Araç limiti otomatik takip eder ve
gerektiğinde bekler; ban yemezsiniz. Hızlı sonuç için `--top`, `--symbols` veya `--no-fees`
kullanın. Izole margin komisyonları tek istekte (`tradeFee`) toplu gelir.

## Kullanılan Binance uç noktaları

| Piyasa | Liste | Max kaldıraç | Komisyon |
|---|---|---|---|
| USDⓈ-M Futures | `GET /fapi/v1/exchangeInfo` | `GET /fapi/v1/leverageBracket` | `GET /fapi/v1/commissionRate` |
| COIN-M Futures | `GET /dapi/v1/exchangeInfo` | `GET /dapi/v2/leverageBracket` | `GET /dapi/v1/commissionRate` |
| Isolated Margin | `GET /sapi/v1/margin/isolated/allPairs` | `GET /sapi/v1/margin/isolatedMarginTier` (`effectiveMultiple`) | `GET /sapi/v1/asset/tradeFee` |

## Önemli notlar

- **Komisyonlar hesaba özeldir.** VIP seviyeniz, aktif promosyonlar (ör. USDC kontratlarında
  0 maker) ve hesap türünüz sonuçları değiştirir. Araç *sizin* gerçek oranlarınızı gösterir.
- **BNB ile ödeme indirimi** (futures'ta %10, spot'ta %25) API'nin döndürdüğü oranlara dahil değildir.
- **Max kaldıraç**, en küçük pozisyon kademesindeki kaldıraçtır. Pozisyon büyüdükçe izin verilen
  kaldıraç düşer; "Max Kaldıraç Limiti" sütunu o kaldıracın geçerli olduğu maksimum pozisyondur
  (USDⓈ-M'de notional, COIN-M'de kontrat adedi). Hesabınızda kaldıraç sınırı varsa (ör. yeni
  hesaplarda 20x) API bunu da yansıtır.
- **Cross margin** kaldıracı çift bazında değil hesap bazındadır (3x / 5x / Pro modda 10x);
  bu yüzden yalnızca isolated margin listelenir. Margin komisyonları spot ile aynıdır.
- **HTTP 451 hatası:** Binance bazı ülkelerden (ör. ABD) ve bazı bulut sunucularından gelen
  istekleri engeller. Aracı desteklenen bir ülkeden, kendi bilgisayarınızda çalıştırın.

## Testler

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

Testler Binance'e bağlanmaz; sahte (mock) cevaplarla çalışır.
