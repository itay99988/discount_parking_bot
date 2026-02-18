# Discount Parking Bot

בוט טלגרם שמקבל כתובת בעברית או מיקום מצורף, ומחזיר את **3 חניוני הדיסקאונט הקרובים ביותר לפי מרחק הליכה אמיתי** (לא מרחק אווירי).

## איך זה עובד

1. הבוט טוען חניונים מתוך `discount_parking_lots.csv`.
2. אם המשתמש שולח כתובת, מתבצע Geocoding עם **Nominatim (OpenStreetMap)**.
3. הבוט מסנן מועמדים לפי מרחק אווירי (מהיר), ואז מחשב לכל מועמד מרחק/זמן הליכה בעזרת **OSRM foot routing** (שירות חינמי).
4. מוחזרים 3 החניונים עם זמן ההליכה הקצר ביותר.

## מידע שהבוט מחזיר למשתמש

לכל חניון:
- שם החניון
- עיר
- רחוב
- זמן הליכה משוער בדקות
- מרחק הליכה בק"מ
- קישור ניווט ב-Waze

כל ההודעות למשתמש בעברית.

## טיפול בשגיאות

הבוט כולל טיפול למצבים הבאים:

- **כתובת לא מזוהה**: הודעה שמבקשת להזין כתובת מלאה יותר או לשתף מיקום.
- **מיקום לא הגיוני / מחוץ לישראל**: הודעה שהמיקום מחוץ לאזור השירות.
- **אין חניונים בטווח הליכה** (ברירת מחדל עד 5 ק"מ): הודעה ידידותית שמציעה לנסות מיקום/כתובת אחרים.
- **כשל זמני ב-API**: אם שירות חיצוני לא זמין, הבוט מדלג על תוצאות לא תקינות וממשיך במה שאפשר.

## התקנה והרצה מקומית

### 1) דרישות מוקדמות
- Python 3.10+
- טוקן בוט מטלגרם (מ-@BotFather)

### 2) התקנת תלויות

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3) הגדרת משתני סביבה

```bash
export TELEGRAM_BOT_TOKEN="<your_bot_token>"
# אופציונלי:
# export PARKING_CSV_PATH="discount_parking_lots.csv"
# export PREFILTER_K="20"
# export MAX_WALKING_DISTANCE_KM="5.0"
# export REQUEST_TIMEOUT="8"
```

### 4) הפעלה

```bash
python bot.py
```

## בדיקות ידניות בטלגרם (מפורט)

אחרי שהבוט רץ:

1. חפשו את הבוט בטלגרם לפי שם המשתמש שקבעתם ב-BotFather.
2. שלחו `/start`.
3. בדקו קלט כתובת תקינה, למשל:
   - `אבן גבירול 69 תל אביב`
   - `דרך מנחם בגין 132 תל אביב`
4. ודאו שהבוט מחזיר 3 חניונים עם:
   - זמן הליכה
   - מרחק הליכה
   - קישור Waze
5. בדקו שיתוף מיקום:
   - לחצו על אייקון הסיכה 📎
   - בחרו "מיקום"
   - שלחו מיקום נוכחי
6. בדקו תרחישי שגיאה:
   - כתובת לא תקינה: `בלה בלה 9999`
   - מיקום מחוץ לישראל (אפשר לשלוח מיקום ידני)
   - מיקום מבודד/לא הגיוני
7. בדקו עומס קל:
   - שלחו כמה בקשות ברצף כדי לוודא תגובה יציבה.

## פריסה (Deployment) מומלצת

אפשר לפרוס בקלות על שרת Linux קטן (VPS) או שירות PaaS.

### אפשרות A: systemd על VPS

1. העתיקו את הפרויקט לשרת.
2. צרו virtualenv והתקינו תלויות.
3. הגדירו משתני סביבה.
4. צרו שירות systemd, לדוגמה:

```ini
[Unit]
Description=Discount Parking Bot
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/discount_parking_bot
Environment=TELEGRAM_BOT_TOKEN=YOUR_TOKEN
ExecStart=/opt/discount_parking_bot/.venv/bin/python /opt/discount_parking_bot/bot.py
Restart=always
RestartSec=5
User=ubuntu

[Install]
WantedBy=multi-user.target
```

5. הפעלה:

```bash
sudo systemctl daemon-reload
sudo systemctl enable discount-parking-bot
sudo systemctl start discount-parking-bot
sudo systemctl status discount-parking-bot
```

### אפשרות B: Docker

אפשר לארוז את הבוט כ-container ולפרוס בכל פלטפורמת containers.

## למה לשים לב בפרודקשן

1. **Rate limits של שירותים חינמיים**:
   - Nominatim ו-OSRM הציבוריים מוגבלים.
   - לבוט פופולרי כדאי לשקול שירות גיאוקודינג/ראוטינג עם SLA.
2. **User-Agent תקין**:
   - חשוב במיוחד ל-Nominatim.
3. **ניהול סודות**:
   - לא לשמור טוקנים בקוד או ב-git.
4. **Monitoring ו-Logging**:
   - לאסוף לוגים, לזהות תקלות API וזמני תגובה.
5. **הגדלת סקייל**:
   - אם קצב הבקשות גדל, לשקול caching לכתובות נפוצות.
6. **איכות נתונים**:
   - לשמור את קובץ החניונים מעודכן ונקי.

## שיפורים עתידיים מומלצים

- Cache לכתובות/מסלולים פופולריים.
- מעבר ל-Webhooks במקום polling.
- הוספת תמיכה בשעות פעילות חניונים ועלויות.
- העשרת תגובה עם ETA בזמן אמת ותנועה.
