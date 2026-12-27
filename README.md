<div dir="rtl">

# Edge Watchdog & Telemetry Health

שרת שיושב בצומת חכם, מקבל דופק ממצלמות וחיישנים, ומחליט בכל שנייה אם אפשר לסמוך על הרמזור החכם:

- `SMART`: החיישנים אמינים.
- `FIXED_TIME`: מצב חירום בטוח, רמזור לפי טיימר רגיל.

בכל ספק נבחר `FIXED_TIME`.

## התקנה

דרוש Python 3.13 ומעלה.

</div>

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

<div dir="rtl">

יצירת קובץ `.env` עם שני מפתחות אקראיים (דורס `.env` קיים):

</div>

```powershell
.venv\Scripts\python -c "import secrets; [print(f'WATCHDOG_{n}_API_KEY={secrets.token_urlsafe(32)}') for n in ('ADMIN', 'SENSOR')]" | Set-Content .env
```

<div dir="rtl">

## הרצה

</div>

```powershell
.venv\Scripts\python -m uvicorn app.main:create_app --factory
```

<div dir="rtl">

**מסך הניטור** נמצא ב-http://127.0.0.1:8000. נכנסים עם מפתח הניהול מ-`.env`. מפתח החיישנים מאפשר צפייה בלבד. אם המסך לא מקבל תשובה מהשרת, הוא מפסיק להציג את המצב האחרון ומודיע שאין מידע עדכני.

| צבע | משמעות |
|---|---|
| ירוק, "מצב תקין" | כל החיישנים תקינים והרמזור פועל לפיהם |
| צהוב | תקלה בחיישן רגיל, או המתנה על טיימר בלי תקלה דחופה (עלייה, חזרה לשגרה, אין חיישנים) |
| אדום, "מצב חירום" | חיישן קריטי או רוב החיישנים לא תקינים, או שבדיקת הצומת נתקעה |

במסך שלוש לשוניות:

- **ניטור:** החיישנים מסודרים לפי דחיפות, עם סמל לפי הסוג. אפשר למיין, לסנן, ולערוך שם, סוג וקריטיות. המזהה קבוע, כי המכשיר משדר אליו.
- **יומן אירועים:** כל מה שקרה, עם סינון לפי זמן, סוג אירוע וחיישן. נשמר 90 יום.
- **הגדרות:** ספי התקינות והחירום. השינויים פועלים מיד ונשמרים ב-DB.

התיעוד האינטראקטיבי נמצא ב-http://127.0.0.1:8000/docs. לוחצים על Authorize ומדביקים מפתח מ-`.env`.

להדגמה מקומית אפשר לוותר על המפתחות עם `WATCHDOG_OPEN_ACCESS=true` ב-`.env`. אז כל בקשה מתקבלת, ולכן אין להשתמש בזה בשרת שנגיש מהרשת.

## הזרמת נתונים אקראיים

כדי לראות את המסך חי, מריצים בחלון שני:

</div>

```powershell
.venv\Scripts\python scripts\mock_stream.py
```

<div dir="rtl">

16 חיישנים מדומים (2 קריטיים) משדרים כל שנייה, ומתקלקלים ומתאוששים לבד. Ctrl-C עוצר ומסיר אותם, כולל שמות וקריטיות שערכתם. אם השרת רץ בפורט אחר מוסיפים `--url`, ו-`--seed 1` חוזר על אותה ריצה.

## הדגמה

כשהשרת רץ, בחלון שני:

</div>

```powershell
.venv\Scripts\python scripts\simulator.py critical
```

<div dir="rtl">

הסימולטור רושם 10 חיישנים זמניים (אחד קריטי), מחכה ל-`SMART`, יוצר תקלה, מתקן אותה ומסיר את החיישנים. עם הספים הרגילים זה לוקח כ-2.5 דקות, ו-`flapping` יותר.

| תרחיש | מה קורה | תוצאה |
|---|---|---|
| `healthy` | הכול תקין | `SMART` |
| `disconnect` | 3 חיישנים רגילים שותקים | `SMART` |
| `majority` | 5 חיישנים רגילים שותקים | `FIXED_TIME` |
| `critical` | החיישן הקריטי שותק | `FIXED_TIME` |
| `flapping` | כבל רופף בחיישן הקריטי | `FIXED_TIME` |
| `fault` | מצלמה מקולקלת שעדיין שולחת דופק | `FIXED_TIME` והתראה |

כדי לאשר את ההתראה בעצמכם במסך הניטור, מריצים `fault --manual --seconds 60`.

להדגמה מהירה, מוסיפים ל-`.env` ומפעילים מחדש את השרת:

</div>

```text
WATCHDOG_STALE_AFTER_S=2
WATCHDOG_RECOVERY_HOLD_S=5
WATCHDOG_FLAP_WINDOW_S=15
```

<div dir="rtl">

## איך מתקבלת החלטה

| מצב חיישן | תנאי |
|---|---|
| `UNKNOWN` | עוד לא שלח דופק מאז שהשרת עלה |
| `ONLINE` | דופק ב-5 השניות האחרונות. המצב התקין היחיד |
| `STALE` | אין דופק מעל 5 שניות |
| `FLAPPING` | 4 ניתוקים וחיבורים בתוך דקה |
| `FAULTY` | שולח דופק ומדווח על תקלה |

אלה ברירות המחדל. אפשר לשנות אותן במסך ההגדרות.

- **לחירום:** מיד, כשחיישן קריטי אחד לא תקין, או 50% מכלל החיישנים. אפשר להוסיף גם מספר קבוע של חיישנים.
- **בחזרה:** אחרי 60 שניות רצופות שבהן כל הקריטיים תקינים, וגם לפחות 70% מהכול.
- **זמן:** משכי זמן נמדדים בשעון מונוטוני, ולכן שינוי בשעון המחשב לא משפיע על ההחלטה.

## API

המפתח נשלח בכותרת `X-API-Key`.

| נתיב | מפתח |
|---|---|
| `POST /api/v1/sensors` | ניהול |
| `PATCH /api/v1/sensors/{id}` | ניהול |
| `DELETE /api/v1/sensors/{id}` | ניהול |
| `POST /api/v1/sensors/{id}/heartbeats` | חיישנים |
| `GET /api/v1/sensors/health` | אחד מהם |
| `GET /api/v1/alerts` | אחד מהם |
| `POST /api/v1/alerts/{id}/acknowledge` | ניהול |
| `GET /api/v1/junction/decision` | אחד מהם |
| `GET /api/v1/junction/decisions` | אחד מהם |
| `GET /api/v1/events` | אחד מהם |
| `GET /api/v1/settings` | אחד מהם |
| `PATCH /api/v1/settings` | ניהול |
| `DELETE /api/v1/settings` (חזרה לברירת המחדל) | ניהול |
| `GET /health` | ללא |

כל החלטה כוללת `valid_for_seconds`. **בקר הרמזור חייב לעבור לבד לטיימר אם לא הגיעה החלטה חדשה בזמן הזה**, כי שרת שנפל לא יכול להודיע על כך.

אישור התראה (Acknowledge) רק משתיק אותה. החיישן נשאר לא תקין עד שהוא מתאושש.

## מבנה

מונולית מודולרי בשיטת Ports & Adapters:

</div>

```text
app/
  modules/
    telemetry/    sensor registry, heartbeats, rate limit
    health/       sensor states
    alerts/       fault alerts and acknowledgement
    junction/     SMART / FIXED_TIME
    events/       searchable event log
    thresholds/   settings that change while running
  watchdog/       evaluation loop
  ui/             monitoring page, no external resources
  shared/         clock, database, history writer, API keys
  container.py    connects services to adapters
```

<div dir="rtl">

בכל מודול: `domain.py` (כללים), `ports.py` (ממשקים), `service.py` (תרחישי שימוש) ו-`adapters/` (API ו-SQLite). `tests/unit/test_architecture.py` נכשל אם שכבה חורגת מהכללים.

## בדיקות

</div>

```powershell
.venv\Scripts\python -m pytest
```

<div dir="rtl">

## הגדרות

כל הספים נמצאים ב-`app/config.py`, וכל אחד ניתן לשינוי ב-`.env` עם הקידומת `WATCHDOG_`. ערכים מסוכנים או סותרים מונעים מהשרת לעלות. מה ששונה במסך ההגדרות נשמר ב-DB וגובר על `.env`.

## מגבלות

- צומת אחד ותהליך uvicorn אחד. אין להפעיל עם `--workers`.
- מחוץ למחשב המקומי חובה HTTPS, כי המפתח עובר ברשת כמו שהוא.
- מפתח החיישנים משותף, ולכן חיישן שנפרץ יכול להתחזות לאחר.
- מצלמה מקולקלת שמדווחת `OK` לא תזוהה.
- ההיסטוריה נכתבת ברקע, ולכן קריסה יכולה לאבד את הרשומות האחרונות.

</div>
