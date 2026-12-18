# بسته BTCUSD — استراتژی SP2L + S/R، بازوی «A12 Mon-Fri only»

این بسته بهینه‌ساز **واقعی هفتگی** پایتون، اکسپرت MT5 و استراتژی Pine v6 را دارد.
دو پروفایل دارد:

- **پیش‌فرض `sgb_fix`** (همین پوشه): پیش‌فرض‌های پیشنهادی SGB با اصلاح ۱۲٪،
  اصلاح no-activity، margin ری‌فیت ۰.۰۵، ریسک ۰.۳٪/۰.۲٪ و **قفل سود ماهانه ۳٪**.
  نتیجه با SGB: ۱۰۰۰ دلار **+۴۱.۷۰٪** (IS +۲۰.۷٪، OOS +۲۵.۲٪)، ۱۲٪ و ۵٪
  PASS در هر چهار اندازه، ۳۹/۶۰ ماه مثبت.
- **`--profile original`** (پوشه `a12_original/`): نسخه **+۱۳۸.۳٪** با ری‌فیت
  هفتگی و ریسک ثابت ۰.۵٪. روی دفتر واقعی بدون برداشت **+۱۵۸.۶۵٪** و با SGB
  ثابت ۰.۵٪ **+۸۷.۶۷٪** (کف ۱۲٪ FAIL). راهنمای کامل و EA جدا در
  `a12_original/README_FA.md` و `a12_original/BTCUSD_A12_original.mq5`.

> **هشدارها**
> 1. اکسپرت‌های MT5 **بتا هستند و اینجا کامپایل نشده‌اند** (MetaEditor نبود).
>    بازبینی دستی سینتکس/کلیدها انجام شد؛ اول روی حساب دمو کامپایل و تست کنید.
> 2. **SGB اکسپرت ورود خودکار را قبول نمی‌کند**؛ فقط اکسپرت مدیریت سرمایه مجاز
>    است. این EA برای تست/بک‌تست است؛ قوانین SGB را کتبی بپرسید.
> 3. **اسکالپ تیکی (<۳۰ ثانیه) حل نشده:** همه بردهای زیر ۳۰ ثانیه در M5
>    بستن هدف در همان کندل ورود هستند. حذف آن‌ها سود را از +۳۷٪ به منفی می‌برد
>    (hold1: −۱۹.۰۶٪؛ خروج در باز شدن کندل بعد: −۱۶.۱۶٪). این بازو آماده SGB
>    نیست. جزئیات در `SGB_REPORT.md` بخش «tick-scalping fix».
> 4. **هر ۶۰ ماه مثبت ممکن نیست:** بهترین نتیجه صادقانه ۳۹/۶۰ ماه مثبت است
>    (margin 0.05 + ریسک ۰.۳٪ + قفل ۳٪). ۲۱ ماه منفی باقی می‌ماند؛ ۰ ماه منفی
>    فقط با فیت‌کردن به تاریخ‌ها یا حذف سود به دست می‌آید. جزئیات در بخش
>    «month fix» گزارش.
> 5. Pine و MQL5 اینجا کامپایل نشده‌اند؛ اسکریپت پایتون با `ast.parse` و اجرای
>    واقعی روی ۵ سال داده (۶۳۰٬۸۳۴ کندل M5) چک شد.
> 6. قواعد SGB: کف ۱۲٪ ثابت روی بالانس اولیه (۱۰۰۰ → ۸۸۰)، استاپ روزانه ۵٪
>    از بالانس ابتدای روز UTC، برداشت کل سود هر ۱۴ روز و بازگشت به ۱۰۰۰،
>    ممنوعیت کریپتو شنبه/یکشنبه، اهرم ۱:۱۰، حداقل لات ۰.۰۱.

## فایل‌های بسته

| فایل | کاربرد |
|---|---|
| `btcusd_sp2l_a12.py` | **فایل اصلی پایتون:** بهینه‌ساز هفتگی؛ `--mode batch` بک‌تست، `--mode update` نوشتن کانفیگ هفته بعد؛ `--profile sgb_fix|original`. |
| `sp2l_engine/` | موتور آفلاین (استراتژی، S/R، فضای جستجو، walk-forward، دفتر SGB). |
| `sp2l_engine.b64` | همان موتور فشرده برای بازکردن خودکار در گیت‌هاب (اگر پوشه نبود). |
| `BTCUSD_A12.mq5` | اکسپرت MT5 نسخه پیشنهادی SGB (بتا). فایل هفتگی را می‌خواند. |
| `BTCUSD_A12_config.txt` | کانفیگ هفته `2026-01-05` (کانفیگ ۱۱۰) با پیش‌فرض‌های پیشنهادی. |
| `BTCUSD_A12_weekly.csv` | برنامه هفتگی: `تاریخ دوشنبه,نام فایل کانفیگ`. |
| `BTCUSD_A12.pine` | استراتژی Pine v6 (بدون ری‌فیت خودکار؛ پیش‌فرض‌ها کانفیگ ۱۱۰). |
| `a12_original/` | نسخه ORIGINAL +۱۳۸.۳٪: `README_FA.md`، `BTCUSD_A12_original.mq5`، کانفیگ و CSV هفتگی. |
| `unpack_ea.py` | بازسازی فایل‌های `.mq5` از قطعه‌های فشرده گیت‌هاب: `python unpack_ea.py`. |
| `requirements.txt` | `numpy`, `pandas`, `pyarrow`. |

## ۱) پایتون — یک دستور

```bash
pip install -r requirements.txt

# پیشنهادی SGB (کل بک‌تست ۵ ساله + جدول‌های A/B/C)
python btcusd_sp2l_a12.py --data btcusd_5m.parquet --mode batch

# نسخه ORIGINAL +۱۳۸.۳٪ (A = +۱۵۸.۶۵٪، B = +۸۷.۶۷٪)
python btcusd_sp2l_a12.py --data btcusd_5m.parquet --mode batch --profile original

# ری‌فیت هفته بعد و نوشتن کانفیگ برای EA
python btcusd_sp2l_a12.py --data btcusd_5m.parquet --mode update
python btcusd_sp2l_a12.py --data btcusd_5m.parquet --mode update --profile original
```

دیتا: CSV یا Parquet کندل‌های ۵ دقیقه‌ای BTCUSD با ستون‌های `time` (UTC)،
`open`, `high`, `low`, `close`, و اختیاری `volume`.

خروجی `batch` برای پروفایل پیش‌فرض (اعداد واقعی اجرای همین بسته):
- A) بدون برداشت، ریسک ۰.۵٪: ۱۰۰۰ دلار **+۱۵۸.۶۵٪** (مرجع ORIGINAL).
- B) SGB با ریسک ثابت ۰.۵٪: **+۸۷.۶۷٪**، کف ۱۲٪ FAIL.
- C) پیش‌فرض‌های پیشنهادی: ۱۰۰۰/۵۰۰۰/۱۰۰۰۰/۲۵۰۰۰ دلار
  **+۴۱.۷۰٪ / +۴۴.۲۵٪ / +۴۰.۲۹٪ / +۴۱.۶۷٪**، ۱۲٪ و ۵٪ **PASS** در همه
  اندازه‌ها، ۳۹/۶۰ ماه مثبت (۱k)، بدترین روز −۱.۴۰٪، بلندترین فاصله ۲۶.۰ روز.

کش پول ۲۸۰ کانفیگ در `cache/pool.npz` و `pool.json` است؛ هر ۱۰ کانفیگ یک
چک‌پوینت (`cache/partial.npz`) نوشته می‌شود. اگر قطع شد همان دستور را دوباره
بزنید. ساخت اول ۴ تا ۶ دقیقه، اجرای بعدی ۲ تا ۴ ثانیه. برای ساخت از صفر
`--rebuild` بدهید. `update` فایل کانفیگ و CSV هفتگی را در پوشه پروفایل می‌نویسد
(`sgb_fix` → همین پوشه، `original` → `a12_original/`).

## ۲) اکسپرت MT5 نسخه پیشنهادی (`BTCUSD_A12.mq5`)

در گیت‌هاب، EA به صورت دو قطعه فشرده `BTCUSD_A12.mq5.xz.b64.p1` و `.p2` است.
یک بار `python unpack_ea.py` را اجرا کنید تا فایل کامل `BTCUSD_A12.mq5` ساخته شود
(در زیپ کامل است). سپس:

1. `BTCUSD_A12.mq5` → `MQL5/Experts`.
2. `BTCUSD_A12_config.txt` و `BTCUSD_A12_weekly.csv` → `MQL5/Files`.
3. در MetaEditor (F4) فایل را باز و با F7 کامپایل کنید (**اینجا کامپایل نشده**).
4. روی چارت BTCUSD M5 بکشید؛ Algo Trading روشن.
5. ورودی‌ها: `InpConfigFile=BTCUSD_A12_config.txt`،
   `InpWeeklyFile=BTCUSD_A12_weekly.csv`، `InpStartBalance=1000`،
   `InpLeverage=10`، `InpServerToUtc` = اختلاف ساعت سرور با UTC،
   `InpMaxSpreadUsd=5`.
6. EA هر دوشنبه ۰۰:۰۰ UTC آخرین ردیف CSV با تاریخ ≤ دوشنبه را می‌خواند. بعد از
   `update` پایتون، دو فایل را در `MQL5/Files` جایگزین کنید.

**کلیدهای کانفیگ که EA می‌خواند (۴۷ کلید):** `pgap_atr`, `spike_mult`,
`sl_mode`, `use_lowerlow_sl`, `swing_depth`, `atr_period`, `atr_mult`,
`max_sl_atr`, `tp_r`, `partial_1r`, `be_1r`, `entry_immediately`,
`pending_bars`, `limit_offset_atr`, `use_second_entry`, `second_frac`,
`second_mult`, `second_confirm`, `use_candle_color`, `use_trend`,
`max_opposite`, `use_ema`, `ema_len`, `use_adx`, `adx_len`, `min_adx`,
`use_adx_rising`, `sr_on`, `sr_mode`, `sr_tf`, `sr_before`, `sr_after`,
`sr_min_strength`, `sr_buffer_atr`, `sr_cluster`, `sess_start`, `sess_end`,
`weekday_filter`, `risk_pct`, `risk_low_pct`, `floor_buffer_pct`,
`floor_guard_risk_pct`, `daily_stop_pct`, `total_loss_pct`, `min_hold_bars`,
`min_partial_bars`, `month_lock_pct`. در پیش‌فرض پیشنهادی:
`risk_pct=0.3`, `risk_low_pct=0.2`, `floor_buffer_pct=1.0`,
`floor_guard_risk_pct=0.1`, `month_lock_pct=3.0`, `daily_stop_pct=5.0`,
`total_loss_pct=12.0`, `weekday_filter=mon_fri`.

**قفل سود ماهانه در EA:** اگر سود بسته‌شده معاملات همین ماه (از تاریخچه با
Magic خود EA) به ۳٪ بالانس اولیه برسد، تا اول ماه بعد ورود جدید نمی‌گذارد و
Pending را لغو می‌کند. این تقریب همان قانون دفتر است.

**بازبینی دستی EA:** حجم با Contract size نماد و فاصله استاپ حساب می‌شود؛
قیمت‌ها با تعداد رقم نماد نرمال می‌شوند؛ مارجین با `OrderCalcMargin` و اهرم
نماد چک می‌شود؛ حداقل لات از مشخصات نماد؛ شنبه/یکشنبه مسدود؛ استاپ روزانه و
کف ۱۲٪ چک می‌شود. S/R در MQL5 ساده‌شده است (بدون ادغام کلاستر و واکنش
۱۲باری). برداشت سود را EA انجام نمی‌دهد.

## ۳) Pine و MT5 نسخه ORIGINAL

راهنمای کامل در `a12_original/README_FA.md` است. خلاصه: فایل‌های
`a12_original/BTCUSD_A12_original.mq5` (در گیت‌هاب دو قطعه فشرده، با
`python unpack_ea.py` باز می‌شود)، `BTCUSD_A12_original_config.txt`،
`BTCUSD_A12_original_weekly.csv` را در `MQL5/Experts` و `MQL5/Files` بگذارید و
با `--profile original` ری‌فیت کنید.

## ۴) نتیجه‌های صادقانه هر سه تسک

- **تسک ۱ (اسکالپ تیکی):** حل نشد. جزئیات و اسکوربورد در `SGB_REPORT.md` بخش
  «tick-scalping fix». بهترین حالت‌های بدون برد <۳۰ ثانیه (hold1، hold1_open)
  کف ۱۲٪ را رد می‌کنند و در IS و OOS منفی هستند.
- **تسک ۲ (+۱۳۸.۳٪):** پایتون با `--profile original` عدد +۱۵۸.۶۵٪ (دفتر واقعی
  بدون برداشت) و +۸۷.۶۷٪ (SGB ثابت ۰.۵٪) را چاپ می‌کند؛ EA و کانفیگ جدا در
  `a12_original/`.
- **تسک ۳ (همه ماه‌ها مثبت):** ۰ ماه منفی ممکن نیست. بهترین گزینه صادقانه و
  PASS همه اندازه‌ها: ۳۹/۶۰ ماه مثبت، +۴۱.۷۰٪ (IS +۲۰.۷٪، OOS +۲۵.۲٪) با
  `margin 0.05` + ریسک ۰.۳٪ + قفل ۳٪؛ همین الان پیش‌فرض بسته است.
