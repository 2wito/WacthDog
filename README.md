<div dir="rtl">

# Edge Watchdog & Telemetry Health

מערכת ניטור לצומת חכם. היא מקבלת דופק ממצלמות, מכ״מים וגלאים, ומחליטה בכל שנייה אם אפשר לסמוך עליהם:

- **`SMART`**: החיישנים אמינים, והרמזור פועל לפיהם.
- **`FIXED_TIME`**: מצב בטוח. הרמזור עובר לטיימר קבוע.

בכל ספק נבחר `FIXED_TIME`: כשחיישן קריטי נופל, כשהשרת רק עלה וכשאין חיישנים.

![מסך הניטור במצב חירום: מצלמה קריטית התחממה, והרמזור עבר לטיימר](docs/images/monitor-emergency.png)

**תוכן:** [התחלה מהירה](#התחלה-מהירה) | [המסכים](#המסכים) | [איך מתקבלת החלטה](#איך-מתקבלת-החלטה) | [הדגמת תקלות](#הדגמת-תקלות) | [API](#api) | [מבנה](#מבנה) | [הגדרות השרת](#הגדרות-השרת) | [בדיקות](#בדיקות) | [מגבלות](#מגבלות)

## התחלה מהירה

דרוש Python 3.13 ומעלה. הפקודות הן ל-PowerShell, מתיקיית הפרויקט.

**1. התקנה**

</div>

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

<div dir="rtl">

**2. יצירת מפתחות גישה.** השרת לא עולה בלי שני מפתחות שונים. הפקודה יוצרת קובץ `.env` עם מפתחות אקראיים, ולא נוגעת בקובץ קיים:

</div>

```powershell
if (-not (Test-Path .env)) { .venv\Scripts\python -c "import secrets; [print(f'WATCHDOG_{n}_API_KEY={secrets.token_urlsafe(32)}') for n in ('ADMIN', 'SENSOR')]" | Set-Content .env }
```

<div dir="rtl">

**3. הפעלת השרת**

</div>

```powershell
.venv\Scripts\python -m uvicorn app.main:create_app --factory
```

<div dir="rtl">

**4. הזרמת נתונים מדומים**, בחלון שני:

</div>

```powershell
.venv\Scripts\python scripts\mock_stream.py
```

<div dir="rtl">

**5. פתיחת המסך** ב-http://127.0.0.1:8000, וכניסה עם הערך של `WATCHDOG_ADMIN_API_KEY` מקובץ `.env`. אחרי כדקה של יציבות השלט הופך לירוק.

הזרמת הנתונים מדמה 16 חיישנים, שניים מהם קריטיים, שמתקלקלים ומתאוששים לבד. Ctrl-C עוצר אותה ומסיר את החיישנים, כולל שמות וקריטיות שערכתם להם.

> **פורט 8000 תפוס?** מוסיפים `--port 8010` לפקודת השרת, ו-`--url http://127.0.0.1:8010` לסקריפטים.
>
> **הדגמה בלי מפתחות:** מוסיפים `WATCHDOG_OPEN_ACCESS=true` ל-`.env`. אז כל מי שמגיע לשרת יכול לנהל אותו, ולכן אין להשתמש בזה בשרת שנגיש מהרשת.

## המסכים

### ניטור

השלט למעלה מסכם את מצב הצומת, ונשאר גלוי בכל הלשוניות:

| מצב תקין | תקלה לא דחופה |
|---|---|
| ![שלט ירוק: כל החיישנים תקינים](docs/images/monitor-ok.png) | ![שלט צהוב: מצלמה רגילה מקולקלת ומכ״ם שותק](docs/images/monitor-warning.png) |

| צבע | משמעות |
|---|---|
| ירוק | כל החיישנים תקינים, והרמזור פועל לפיהם |
| צהוב | תקלה בחיישן רגיל, או המתנה על טיימר בלי תקלה דחופה: עליית השרת, חזרה לשגרה או צומת בלי חיישנים |
| אדום | חיישן קריטי לא תקין, יותר מדי חיישנים לא תקינים, או שבדיקת הצומת נתקעה |
| אפור | אין תשובה מהשרת. המסך לא ממשיך להציג מצב ישן |

- **הדחופים קודם:** חיישנים לא תקינים קופצים לראש הרשימה לפי חומרה. אפשר לסנן לפי סטטוס, סוג ושם, ולשנות את הסדר.
- **הפס בכל שורה** הוא הדקה האחרונה: קו מקווקו הוא דופק תקין, אדום הוא תקלה, וריק הוא שתיקה.
- **התראות:** תקלה שחיישן מדווח עליה מוצגת עד שלוחצים **אישור (Acknowledge)**. האישור רק משתיק את ההתראה, והחיישן נשאר לא תקין עד שהוא מתאושש.

### עריכת חיישן

<img src="docs/images/edit-sensor.png" alt="חלון עריכת חיישן עם שם, סוג וקריטיות" width="640">

"עריכה" משנה שם, סוג וקריטיות בלי לאפס את מצב החיישן. המזהה קבוע, כי המכשיר משדר אליו.

### יומן אירועים

![יומן האירועים עם סינון לפי זמן, סוג אירוע וחיישן](docs/images/events.png)

כל שינוי במצב חיישן, התראה, מעבר ברמזור, עריכה ושינוי הגדרות, עם סינון לפי זמן, סוג אירוע וחיישן. האירועים נשמרים 90 יום.

### הגדרות

<img src="docs/images/settings.png" alt="מסך ההגדרות עם ספי התקינות, החירום והחזרה לשגרה" width="640">

כאן קובעים מתי חיישן נחשב לא תקין, כמה חיישנים כאלה הם מצב חירום ומתי חוזרים לשגרה. שינוי פועל מיד ונשמר ב-DB, וצירוף מסוכן או סותר נדחה עם הסבר. בצילום מופיעים ספים מקוצרים להדגמה.

### בטלפון

<img src="docs/images/mobile.png" alt="מסך הניטור ברוחב של טלפון" width="280">

## איך מתקבלת החלטה

</div>

```mermaid
flowchart LR
    S[Sensors] -- heartbeat --> T[Record and classify]
    T --> E{"Every second:<br/>can we trust them?"}
    E -- "yes, for 60 s" --> SMART
    E -- "no, at once" --> FIXED_TIME
    SMART --> C[Traffic light controller]
    FIXED_TIME --> C
```

<div dir="rtl">

| מצב חיישן | תנאי |
|---|---|
| `UNKNOWN` | עוד לא שלח דופק מאז שהשרת עלה |
| `ONLINE` | שלח דופק ב-5 השניות האחרונות. המצב התקין היחיד |
| `STALE` | לא שלח דופק יותר מ-5 שניות |
| `FLAPPING` | 4 ניתוקים וחיבורים בתוך דקה |
| `FAULTY` | שולח דופק ומדווח על תקלה |

- **מעבר לחירום** הוא מיידי: כשחיישן קריטי אחד לא תקין, או כש-50% מהחיישנים לא תקינים. אפשר להוסיף גם מספר קבוע של חיישנים.
- **חזרה לשגרה** היא הדרגתית: אחרי 60 שניות רצופות שבהן כל הקריטיים תקינים, וגם לפחות 70% מכלל החיישנים.
- **קפיצה בשעון המחשב לא משפיעה על ההחלטה.** משכי זמן נמדדים בשעון מונוטוני, תאריכים נשמרים ב-UTC, וקפיצה נרשמת ביומן.

אלה ברירות המחדל, ואפשר לשנות את הספים במסך ההגדרות.

> **חשוב לבקר הרמזור:** כל החלטה כוללת `valid_for_seconds`. הבקר חייב לעבור לבד לטיימר אם לא הגיעה החלטה חדשה בזמן הזה, כי שרת שנפל לא יכול להודיע על כך.

## הדגמת תקלות

הסימולטור רושם 10 חיישנים זמניים, אחד מהם קריטי, מחכה ל-`SMART`, יוצר תקלה, מתקן אותה ומסיר את החיישנים. עוצרים קודם את הזרמת הנתונים, כדי שהחיישנים שלה לא ישפיעו על התוצאה.

</div>

```powershell
.venv\Scripts\python scripts\simulator.py critical
```

<div dir="rtl">

| תרחיש | מה קורה | תוצאה |
|---|---|---|
| `healthy` | הכול תקין | `SMART` |
| `disconnect` | 3 חיישנים רגילים שותקים | `SMART` |
| `majority` | 5 חיישנים רגילים שותקים | `FIXED_TIME` |
| `critical` | החיישן הקריטי שותק | `FIXED_TIME` |
| `flapping` | כבל רופף בחיישן הקריטי | `FIXED_TIME` |
| `fault` | מצלמה מקולקלת שעדיין שולחת דופק | `FIXED_TIME` והתראה |

עם ספי ברירת המחדל תרחיש לוקח כ-2.5 דקות, ו-`flapping` יותר. כדי לאשר את ההתראה בעצמכם במסך, מריצים `fault --manual --seconds 60`.

להדגמה מהירה, מוסיפים ל-`.env` ומפעילים מחדש את השרת:

</div>

```text
WATCHDOG_STALE_AFTER_S=2
WATCHDOG_RECOVERY_HOLD_S=5
WATCHDOG_FLAP_WINDOW_S=15
```

<div dir="rtl">

## API

התיעוד האינטראקטיבי נמצא ב-http://127.0.0.1:8000/docs. המפתח נשלח בכותרת `X-API-Key`.

| נתיב | מה הוא עושה | מפתח |
|---|---|---|
| `POST /api/v1/sensors` | רישום חיישן | ניהול |
| `PATCH /api/v1/sensors/{id}` | עריכת שם, סוג וקריטיות | ניהול |
| `DELETE /api/v1/sensors/{id}` | הסרת חיישן | ניהול |
| `POST /api/v1/sensors/{id}/heartbeats` | שליחת דופק | חיישנים |
| `GET /api/v1/sensors/health` | מצב כל החיישנים | אחד מהם |
| `GET /api/v1/junction/decision` | ההחלטה הנוכחית | אחד מהם |
| `GET /api/v1/junction/decisions` | המעברים האחרונים | אחד מהם |
| `GET /api/v1/alerts` | התראות פתוחות | אחד מהם |
| `POST /api/v1/alerts/{id}/acknowledge` | אישור התראה | ניהול |
| `GET /api/v1/events` | יומן האירועים | אחד מהם |
| `GET /api/v1/events/sensor-ids` | כל החיישנים שמופיעים ביומן | אחד מהם |
| `GET /api/v1/settings` | ההגדרות, ברירות המחדל והטווחים | אחד מהם |
| `PATCH /api/v1/settings` | שינוי הגדרות | ניהול |
| `DELETE /api/v1/settings` | חזרה לברירת המחדל | ניהול |
| `GET /health` | תקינות השרת עצמו | ללא |

דופק תקין הוא `{"status": "OK"}`. מצלמה מקולקלת שעדיין משדרת שולחת:

</div>

```json
{
  "status": "FAULT",
  "fault_code": "LENS_BLOCKED",
  "fault_message": "Lens is covered"
}
```

<div dir="rtl">

## מבנה

מונולית מודולרי בשיטת Ports & Adapters, עם FastAPI, Pydantic ו-SQLite:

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
scripts/          mock data stream and failure simulator
tests/            unit, integration and end-to-end tests
```

<div dir="rtl">

בכל מודול יש `domain.py` (כללים), `ports.py` (ממשקים), `service.py` (תרחישי שימוש) ו-`adapters/` (API ו-SQLite). הלוגיקה לא מכירה את FastAPI או את SQLite, ו-[בדיקת ארכיטקטורה](tests/unit/test_architecture.py) נכשלת אם שכבה חורגת מהכללים.

ההחלטות מתקבלות מהזיכרון, וההיסטוריה נכתבת ברקע. לכן DB איטי או תקול לא מעכב מעבר לחירום.

להרחבה: [מסמך התכנון](docs/superpowers/specs/2026-12-27-edge-watchdog-design.md).

## הגדרות השרת

כל ברירות המחדל נמצאות ב-[app/config.py](app/config.py), וכל אחת ניתנת לשינוי ב-`.env` עם הקידומת `WATCHDOG_`. ערכים מסוכנים או סותרים מונעים מהשרת לעלות. מה ששונה במסך ההגדרות נשמר ב-DB וגובר על `.env`.

הנתונים נשמרים בקובץ `watchdog.db`, ו-DB מגרסה קודמת משודרג לבד בהפעלה.

## בדיקות

</div>

```powershell
.venv\Scripts\python -m pytest
```

<div dir="rtl">

הבדיקות של לוגיקת המסך דורשות Node.js, ובלעדיו pytest מדלג עליהן.

## מגבלות

- צומת אחד ותהליך uvicorn אחד. אין להפעיל עם `--workers`.
- מחוץ למחשב המקומי חובה HTTPS, כי המפתח עובר ברשת כמו שהוא.
- מפתח החיישנים משותף, ולכן חיישן שנפרץ יכול להתחזות לאחר.
- מצלמה מקולקלת שמדווחת `OK` לא תזוהה.
- קריסה פתאומית יכולה לאבד את רשומות ההיסטוריה האחרונות.

</div>
