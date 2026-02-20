import csv
import logging
import math
import os
from dataclasses import dataclass
from typing import List, Optional, Tuple

import requests
from telegram import ReplyKeyboardMarkup, Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

CSV_PATH = os.getenv("PARKING_CSV_PATH", "discount_parking_lots.csv")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
GEOAPIFY_API_KEY = os.getenv("GEOAPIFY_API_KEY", "")

# Geoapify APIs
GEOAPIFY_GEOCODE_URL = "https://api.geoapify.com/v1/geocode/search"
GEOAPIFY_ROUTE_URL = "https://api.geoapify.com/v1/routing"

# Search tuning
EARTH_RADIUS_KM = 6371.0
PREFILTER_K = int(os.getenv("PREFILTER_K", "20"))
MAX_WALKING_DISTANCE_KM = float(os.getenv("MAX_WALKING_DISTANCE_KM", "5.0"))
REQUEST_TIMEOUT = float(os.getenv("REQUEST_TIMEOUT", "8"))

logging.basicConfig(
    format="%(asctime)s | %(name)s | %(levelname)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("discount_parking_bot")


@dataclass
class ParkingLot:
    name: str
    city: str
    street: str
    lat: float
    lon: float


@dataclass
class WalkingResult:
    parking: ParkingLot
    distance_m: float
    duration_s: float


def parse_coordinates(value: str) -> Optional[Tuple[float, float]]:
    try:
        lat_str, lon_str = [part.strip() for part in value.split(",")]
        return float(lat_str), float(lon_str)
    except Exception:
        return None


def load_parking_lots(path: str) -> List[ParkingLot]:
    lots: List[ParkingLot] = []
    with open(path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            parsed = parse_coordinates(row.get("coordinates", ""))
            if not parsed:
                logger.warning("Skipping row with bad coordinates: %s", row)
                continue
            lat, lon = parsed
            lots.append(
                ParkingLot(
                    name=row.get("parking lot name", "").strip(),
                    city=row.get("parking lot city", "").strip(),
                    street=row.get("street name", "").strip(),
                    lat=lat,
                    lon=lon,
                )
            )
    if not lots:
        raise RuntimeError("No parking lots were loaded from CSV")
    return lots


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(d_lon / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return EARTH_RADIUS_KM * c


def in_israel_bounds(lat: float, lon: float) -> bool:
    return 29.3 <= lat <= 33.5 and 34.1 <= lon <= 35.9


def geocode_address(address: str) -> Optional[Tuple[float, float, str]]:
    params = {
        "text": address,
        "limit": 1,
        "lang": "he",
        "filter": "countrycode:il",
        "apiKey": GEOAPIFY_API_KEY,
    }
    try:
        response = requests.get(
            GEOAPIFY_GEOCODE_URL,
            params=params,
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException:
        logger.exception("Geocoding API request failed")
        return None
    except ValueError:
        logger.exception("Failed to parse geocoding response")
        return None

    features = payload.get("features") if isinstance(payload, dict) else None
    if not features:
        return None

    first = features[0]
    try:
        geometry = first.get("geometry", {})
        coords = geometry.get("coordinates", [])
        if not isinstance(coords, list) or len(coords) < 2:
            return None

        lon = float(coords[0])
        lat = float(coords[1])
        display_name = first.get("properties", {}).get("formatted", address)
        return lat, lon, display_name
    except Exception:
        logger.exception("Invalid geocoding payload: %s", first)
        return None


def fetch_walking_route(
    src_lat: float,
    src_lon: float,
    dst_lat: float,
    dst_lon: float,
) -> Optional[Tuple[float, float]]:
    params = {
        "waypoints": f"{src_lat},{src_lon}|{dst_lat},{dst_lon}",
        "mode": "walk",
        "apiKey": GEOAPIFY_API_KEY,
    }
    try:
        response = requests.get(GEOAPIFY_ROUTE_URL, params=params, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException:
        logger.exception("Walking route request failed")
        return None
    except ValueError:
        logger.exception("Failed to parse walking route response")
        return None

    features = payload.get("features") if isinstance(payload, dict) else None
    if not features:
        return None

    best = features[0]
    properties = best.get("properties", {})
    distance_m = properties.get("distance")
    duration_s = properties.get("time")

    # Fallback when top-level metrics are absent.
    if distance_m is None or duration_s is None:
        legs = properties.get("legs")
        if isinstance(legs, list) and legs:
            try:
                distance_m = sum(float(leg.get("distance", 0.0)) for leg in legs)
                duration_s = sum(float(leg.get("time", 0.0)) for leg in legs)
            except Exception:
                return None

    if distance_m is None or duration_s is None:
        return None
    return float(distance_m), float(duration_s)


def waze_link(lat: float, lon: float) -> str:
    return f"https://waze.com/ul?ll={lat:.6f}%2C{lon:.6f}&navigate=yes"


def format_minutes(duration_s: float) -> int:
    return max(1, int(round(duration_s / 60)))


def find_top_parkings(lat: float, lon: float, lots: List[ParkingLot]) -> List[WalkingResult]:
    prefiltered = sorted(
        lots,
        key=lambda p: haversine_km(lat, lon, p.lat, p.lon),
    )[:PREFILTER_K]

    results: List[WalkingResult] = []
    for parking in prefiltered:
        route = fetch_walking_route(lat, lon, parking.lat, parking.lon)
        if not route:
            continue
        distance_m, duration_s = route
        if distance_m / 1000 > MAX_WALKING_DISTANCE_KM:
            continue
        results.append(
            WalkingResult(
                parking=parking,
                distance_m=distance_m,
                duration_s=duration_s,
            )
        )

    results.sort(key=lambda r: r.duration_s)
    return results[:3]


def parking_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [["עזרה"]],
        resize_keyboard=True,
        one_time_keyboard=False,
    )



async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "ברוכים הבאים ל-Discount Parking Bot 🚗\n"
        "אפשר לשלוח כתובת בעברית או לשתף מיקום דרך טלגרם, "
        "ואחזיר את 3 חניוני מפתח דיסקונט הקרובים ביותר לפי מרחק הליכה."
    )
    await update.message.reply_text(text, reply_markup=parking_keyboard())


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "איך משתמשים?\n"
        "1. כתבו כתובת מלאה בעברית (לדוגמה: יגאל אלון 98 תל אביב).\n"
        "2. או לחצו על '📍 שלח/י מיקום' ושתפו מיקום.\n"
        "3. אחשב מסלול הליכה ואחזיר את 3 החניונים הקרובים ביותר."
    )


async def handle_location(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    location = update.message.location
    if location is None:
        return

    lat, lon = location.latitude, location.longitude
    if not in_israel_bounds(lat, lon):
        await update.message.reply_text(
            "המיקום ששלחת נראה מחוץ לאזור השירות בישראל. "
            "אפשר לשלוח מיקום אחר או כתובת מדויקת בעברית."
        )
        return

    await respond_with_parkings(update, context, lat, lon, "המיקום ששלחת")


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    raw_text = (update.message.text or "").strip()
    if not raw_text:
        await update.message.reply_text("לא התקבלה כתובת. נסו שוב עם כתובת בעברית.")
        return

    if raw_text == "📍 שלח/י מיקום":
        await update.message.reply_text("מעולה, פתח/י את תפריט ה-📎 ושלח/י מיקום נוכחי.")
        return

    geocoded = geocode_address(raw_text)
    if not geocoded:
        await update.message.reply_text(
            "לא הצלחתי לזהות את הכתובת 😕\n"
            "נסו לכתוב כתובת מלאה יותר (רחוב + מספר + עיר), או לשתף מיקום."
        )
        return

    lat, lon, display = geocoded
    if not in_israel_bounds(lat, lon):
        await update.message.reply_text(
            "הכתובת שזוהתה נמצאת מחוץ לאזור השירות בישראל. "
            "אפשר לשלוח כתובת אחרת או מיקום."
        )
        return

    await respond_with_parkings(update, context, lat, lon, f"הכתובת: {display}")


async def respond_with_parkings(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    lat: float,
    lon: float,
    source_desc: str,
) -> None:
    lots: List[ParkingLot] = context.application.bot_data["parking_lots"]
    await update.message.reply_text("בודק מסלולי הליכה לחניונים הקרובים... ⏳")

    results = find_top_parkings(lat, lon, lots)
    if not results:
        await update.message.reply_text(
            "לא מצאתי חניונים קרובים בטווח הליכה מהמיקום הזה.\n"
            "אפשר לנסות כתובת אחרת או לשלוח מיקום מדויק יותר."
        )
        return

    lines = [f"מצאתי את החניונים הקרובים ביותר עבור {source_desc}:\n"]
    for idx, result in enumerate(results, start=1):
        p = result.parking
        minutes = format_minutes(result.duration_s)
        km = result.distance_m / 1000
        lines.append(
            f"{idx}. {p.name}\n"
            f"   עיר: {p.city}\n"
            f"   כתובת: {p.street}\n"
            f"   זמן הליכה משוער: {minutes} דקות\n"
            f"   מרחק הליכה: {km:.2f} ק\"מ\n"
            f"   ניווט ב-Waze: {waze_link(p.lat, p.lon)}"
        )

    await update.message.reply_text("\n\n".join(lines), disable_web_page_preview=True)


def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN environment variable is required")
    if not GEOAPIFY_API_KEY:
        raise RuntimeError("GEOAPIFY_API_KEY environment variable is required")

    parking_lots = load_parking_lots(CSV_PATH)
    logger.info("Loaded %d parking lots", len(parking_lots))

    app = Application.builder().token(BOT_TOKEN).build()
    app.bot_data["parking_lots"] = parking_lots

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(MessageHandler(filters.LOCATION, handle_location))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    logger.info("Discount Parking Bot is running")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
