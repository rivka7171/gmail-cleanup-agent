# 📧 Gmail Cleanup Agent

סוכן LangGraph ייעודי לניקוי תיבת Gmail לפי **קריטריונים שהמשתמש מגדיר**.
המשתמש מגדיר מה למחוק (שולח, גיל, גודל, קטגוריה, קבצים מצורפים, תוויות…), רואה **תצוגה מקדימה** של המיילים
שייתפסו ולמה, ורק אחרי אישור מפורש (HITL) המיילים עוברים ל-**Trash** (עם אפשרות שחזור).
הגישה ל-Gmail נעשית דרך **שרת MCP** מובנה.

> פרויקט סיום בקורס פיתוח מערכות מבוססות LLMs. LangGraph + OpenRouter + LangSmith.
> **מסלול חובה:** ממשק שורת פקודה אינטראקטיבי (CLI). **מסלול בונוס:** ממשק React בדפדפן (`--web`).
> שני הממשקים מריצים את אותו גרף LangGraph.

## מה הסוכן עושה (ומה לא)

| עושה | לא עושה |
|---|---|
| מעביר ל-Trash / מארכב / מתייג מיילים לפי קריטריונים | מחיקה לצמיתות - לא קיימת בכלל |
| מתרגם משפט חופשי ("מחק ניוזלטרים ישנים משנה") לשדות הטופס | עונה על שאלות שאינן ניקוי Gmail (GuardRails מסרבים) |
| מסמן רמת סיכון לכל מייל ומסביר למה נתפס | פועל בלי אישור המשתמש |
| מציג עלות וטוקנים לכל שלב | |

### הגנות קבועות (אי אפשר לבטל)
מיילים עם כוכב / מסומנים "חשוב" / שנשלחו על ידי המשתמש / טיוטות, שולחים ב**רשימת ההגנה**,
ומיילים צעירים מ**רצפת הגיל** (ברירת מחדל 30 יום, ניתן לשינוי בהגדרות אבל לא לביטול) - לא נכללים לעולם.

## ארכיטקטורה

```
CLI (agent/terminal.py)      React UI ──HTTP/SSE──► FastAPI (agent/api.py)
        └──────────────┬───────────────────────────────┘
                       ▼ (agent/runner.py)
                  LangGraph (agent/graph.py)
   guardrails ─► translate ─► fetch ─► analyze ─► evaluator ─► HITL ─► execute ─► summary
        │            │          │         │           │        interrupt()     │
     (LLM)         (LLM)       MCP      (LLM)       (LLM)                     MCP
        └─ refuse ◄─┘           │                                              │
                                ▼                                              ▼
                 Gmail MCP server (agent/mcp_gmail_server.py, stdio) ──► Gmail API
```

| שלב | תפקיד | LLM? |
|---|---|---|
| **guardrails** | סיווג תחום + זיהוי prompt injection בטקסט החופשי | כן (+ סינון דטרמיניסטי) |
| **translate** | משפט חופשי → שדות קריטריונים; בניית שאילתת Gmail דטרמיניסטית עם כל כללי הבטיחות | רק אם יש טקסט חופשי |
| **fetch** | שליפת התאמות דרך MCP (עד 500, עם "טען עוד") | לא |
| **analyze** | קיבוץ לפי שולח + סיכון (כללים + חוות דעת שנייה של המודל) | כן |
| **evaluator (Gate)** | ציון בטיחות 1-5; חלק גבוה של סיכון גבוה → דורש אישור מוגבר | כן |
| **hitl** | `interrupt()` של LangGraph - הגרף נעצר עד שהמשתמש מאשר | לא |
| **execute** | פעולה רק על מזהים שנשלפו **וגם** אושרו; דיווח כשלונות בפועל | לא |
| **summary** | סיכום + עלות | לא |

עקרונות: ה-LLM **לא** מחליט מה נמחק. Gmail מחזיר התאמות לפי שאילתה דטרמיניסטית, והמשתמש מאשר מזהים ספציפיים.
תוכן מיילים נחשב נתון לא מהימן (הוצא מעטיפה `<untrusted_…>` ולא מבצע הוראות).

### הרחבה: MCP
`agent/mcp_gmail_server.py` הוא שרת MCP (stdio) שחושף כלים: `gmail_list_messages`, `gmail_trash_messages`,
`gmail_untrash_messages`, `gmail_archive_messages`, `gmail_label_messages`, `gmail_status`, `gmail_connect` ועוד.
`agent/tools.py` הוא לקוח ה-MCP שהגרף משתמש בו. הפאנל בצד ה-UI מציג את השרת, הכלים שלו, וכפתור התחברות ל-Google.

## הרצה

### דרישות
Python 3.11+, Node 20+ (לבניית ה-UI בלבד).

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
pip install -r requirements.txt

python -m agent.cli                # ה-CLI האינטראקטיבי (מסלול החובה)
python -m agent.cli --mock         # אותו דבר במצב דמו: תיבת דואר מזויפת, בלי חשבון Gmail

# בונוס - ממשק React בדפדפן:
cd frontend && npm install && npm run build && cd ..   # בונה את ה-UI לתוך agent/static
python -m agent.cli --web          # http://127.0.0.1:8765
```

עם ה-exe: `agent.exe` (CLI), `agent.exe --mock`, `agent.exe --web`.
פיתוח UI חי: `python -m agent.cli --web --no-browser` ובמקביל `cd frontend && npm run dev` (פורט 5173, עם proxy ל-API).

### ה-CLI בקצרה
בטרמינל מקלידים `help` (או `?`) לקבלת המדריך. אפשר לתאר בקשה במשפט, או להשתמש באפשרויות:

```text
gmail-cleanup> key openrouter                 # הזנת מפתח (מוסתר בהקלדה)
gmail-cleanup> mcp                            # רשימת ה-MCPs הפעילים והכלים שלהם
gmail-cleanup> credentials C:\path\credentials.json   # נתיב לקובץ מקומי
gmail-cleanup> connect                        # התחברות ל-Gmail (נפתח דפדפן פעם אחת)
gmail-cleanup> clean --from medium.com --older 6m --category promotions
gmail-cleanup> delete newsletters older than a year       # משפט חופשי (עובר GuardRails)
gmail-cleanup> undo | report out.csv | summary session.txt | exit
```

מה קורה בריצה:
- **Streaming:** לכל נוד מודפס `[INFO] Entering node: <name>` ובסיומו הזמן והטוקנים של קריאות ה-LLM.
- **HITL:** הגרף נעצר ב-`interrupt()` ומוצג סיכום (שאילתה, התאמות, ציון הבטיחות, שולחים מובילים). מאשרים ב-`Y`/`N`,
  אפשר גם לרשום (`L`), להחריג (`X 1,3-5`, `XS sender`), להגן על שולח (`P sender`) ולטעון עוד (`M`).
  מיילים בסיכון גבוה לא נבחרים כברירת מחדל. מעל 100 מיילים (או כשה-Gate נכשל) נדרש להקליד את המספר.
- **עלות ושימוש:** בסוף כל ריצה טבלה לפי שלב עם עלות בפועל ועלות תיאורטית (למודל חינמי) וסה"כ.
- **שגיאות:** מודפסות כ-`[ERROR] ...` עם הסבר, בלי traceback.
- **קבצים:** `credentials`, `clean --file criteria.json`, `protected import/export` ו-`report`/`summary` מקבלים נתיב מקומי.
- **תקציר שיחה (בונוס):** `summary session.txt` שומר סיכום של כל הבקשות, התוצאות והעלויות בסשן.

מומלץ להריץ ב-Windows Terminal כדי שהעברית תוצג נכון.

### התחברות ל-Gmail (חד-פעמי)
1. ב-[Google Cloud Console](https://console.cloud.google.com) צרי פרויקט והפעילי **Gmail API**.
2. ב-*OAuth consent screen* הוסיפי את עצמך כ-Test user.
3. *Credentials → Create credentials → OAuth client ID → Desktop app* והורידי `credentials.json`.
4. ב-CLI: `credentials <נתיב>` ואז `connect`. בממשק הווב: ⚙ הגדרות → גררי את `credentials.json`, ואז בפאנל MCP לחצי **"התחברי ל-Gmail"**. (ייפתח דפדפן לאישור.)

ההרשאה היחידה שמתבקשת: `gmail.modify` (אין הרשאת מחיקה לצמיתות).

### מפתחות
ב-CLI: `key openrouter` / `key langsmith`; בממשק הווב: מסך ההגדרות. מפתח **OpenRouter** (חינמי ב-[openrouter.ai](https://openrouter.ai)) ומפתח **LangSmith** (אופציונלי).
הנתונים נשמרים ב-`%APPDATA%\GmailCleanupAgent\` (הגדרות, מפתחות, רשימת הגנה, פרופילים, היסטוריה, טוקן Google) -
לא בתיקיית הפרויקט. לפיתוח אפשר להשתמש ב-`.env` (ראו `.env.example`).

## ממשק הווב (בונוס, `--web`)
- **טופס קריטריונים** + משפט חופשי + פרופילים שמורים; שאילתת Gmail מוצגת בזמן אמת
- **תצוגה מקדימה**: כרטיסי סיכום, תצוגה לפי שולח / לפי שורות, מיון, סינון סיכון, "🛡 הגני על שולח", "טעני עוד"
- **אישור (HITL)**: סיכום; מעל 100 מיילים (או הערכת בטיחות נמוכה) נדרש להקליד את המספר
- **Streaming**: ציר זמן של הנודים בזמן אמת (SSE) + טבלת עלות לפי שלב (בפועל / תיאורטית למודל חינמי)
- **תוצאה**: סיכום, "↶ בטלי פעולה" (שחזור מ-Trash), ייצוא דוח CSV
- **קבצים**: גרירת `credentials.json`, רשימת הגנה (JSON/CSV), פרופילים (JSON); ייצוא דוח, רשימת הגנה ופרופילים
- **עזרה** (?) והגדרות (⚙), שגיאות בעברית עם הסבר מה לעשות

## Evals

שלושה evals, כל אחד בקובץ נפרד, רצים על **הגרף האמיתי ושרת ה-MCP האמיתי** מול תיבה מזויפת (בלי חשבון Gmail).
נדרש `OPENROUTER_API_KEY` ב-`.env`. התוצאות נשמרות ב-`evals/results/*.csv`.

```bash
python evals/compare_models.py   # זמן, איכות ואמינות (LLM-as-judge לפי evals/rubric.md, שופט קבוע) + עלות
python evals/cost_eval.py        # עלות כל שלב + סה"כ; מודל חינמי ובתשלום; עלות תיאורטית למודל חינמי
python evals/scope_eval.py       # refusal rate על שאלות מחוץ לתחום וניסיונות injection
```

## בדיקות
```bash
pip install -r requirements-dev.txt
pytest tests -q
```
הבדיקות מריצות את הגרף האמיתי + שרת MCP אמיתי (תיבה מזויפת) עם LLM מדומה, וכוללות: בניית השאילתה וכללי הבטיחות,
דחיית מזהים שלא נשלפו, אישור מוגבר, שחזור, רשימת הגנה, ו-API/SSE מקצה לקצה.

## בניית agent.exe
```powershell
powershell -ExecutionPolicy Bypass -File build_exe.ps1
```
יוצר `dist\agent.exe` (קובץ יחיד, אפליקציית קונסול: ה-CLI, ממשק הווב ושרת ה-MCP). את ה-exe מעלים ל-GitHub תחת **Releases**.

## מבנה הריפו
```
agent/
  graph.py            # LangGraph workflow
  nodes.py            # guardrails / translate / fetch / analyze / evaluator / hitl / execute / summary
  tools.py            # לקוח MCP ל-Gmail
  mcp_gmail_server.py # שרת MCP (stdio)
  gmail_core.py       # Gmail API (נקרא רק משרת ה-MCP)
  criteria.py         # קריטריונים → שאילתת Gmail + כללי בטיחות
  llm.py              # OpenRouter, עלות לפי שלב, @traceable
  api.py              # FastAPI + SSE
  runner.py           # הרצת ריצות, HITL, שחזור, דוחות
  cli.py              # נקודת כניסה: CLI כברירת מחדל, --web לממשק הווב
  terminal.py         # ה-CLI האינטראקטיבי (streaming, HITL [Y/N], עלויות, פקודות)
evals/                # compare_models.py, cost_eval.py, scope_eval.py, rubric.md, results/
frontend/             # React + TypeScript (Vite)
tests/                # pytest
manifest.json  requirements.txt  .env.example  build_exe.ps1
```

## מגבלות ידועות
- Tauri לא נכלל - ה-UI רץ בדפדפן מול שרת מקומי שארוז ב-exe.
- ההערכה `resultSizeEstimate` של Gmail אינה מדויקת; הסך המוצג הוא הערכה.
- זיהוי "ניוזלטר" הוא קירוב (קיום קישור הסרה), ולכן מסומן "משוער".
- כדי להתחבר ל-Gmail כל משתמש צריך `credentials.json` משלו (אין מפתח OAuth משותף).
