from __future__ import annotations

import datetime as dt
import json
import math
from urllib.parse import urlencode, urlparse
from zoneinfo import ZoneInfo
import os
import tempfile
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_LATITUDE = 36.0626
DEFAULT_LONGITUDE = -94.1574
DEFAULT_LOCATION = "Fayetteville, AR 72701"
DEFAULT_CORNER = "lower-right"
ALLOWED_CORNERS = ("upper-left", "upper-right", "lower-left", "lower-right", "random")
USER_AGENT = "Steve5150Frame/1.0 (personal picture frame)"
ACCEPT = "application/geo+json"


@dataclass(frozen=True)
class WeatherSettings:
    enabled: bool = False
    corner: str = DEFAULT_CORNER
    location: dict | None = None
    units: str = "fahrenheit"
    clockEnabled: bool = False
    clockFormat: str = "12"
    clockCorner: str = "upper-left"
    combineWidgets: bool = False
    showLocation: bool = True
    showSource: bool = True
    locationQuery: str = ""
    clockStyle: str = "digital"
    hourlyForecastEnabled: bool = True


def _atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def parse_settings(data: object) -> WeatherSettings:
    if data is None:
        return WeatherSettings()
    if not isinstance(data, dict):
        raise ValueError("weather settings must be an object")
    enabled = data.get("enabled", False)
    corner = str(data.get("corner", DEFAULT_CORNER))
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be boolean")
    if corner not in ALLOWED_CORNERS:
        raise ValueError("invalid weather corner")
    location = data.get("location")
    if location is not None:
        location = validated_location(location)
    location_query=data.get('locationQuery','')
    if not isinstance(location_query,str) or len(location_query)>100 or any(ord(c)<32 or ord(c)==127 for c in location_query):
        raise ValueError('invalid location search text')
    location_query=location_query.strip()
    units = data.get("units", "fahrenheit")
    if units not in ("fahrenheit", "celsius"):
        raise ValueError("invalid temperature units")
    options = {key: data.get(key, default) for key, default in (
        ("clockEnabled", False), ("combineWidgets", False), ("showLocation", True),
        ("showSource", True), ("hourlyForecastEnabled", True),
    )}
    if any(type(value) is not bool for value in options.values()):raise ValueError("widget toggles must be boolean")
    clock_style = data.get("clockStyle", "digital")
    if clock_style not in ("digital", "analog"):
        raise ValueError("invalid clock style")
    clock_format=data.get("clockFormat","12");clock_corner=data.get("clockCorner","upper-left")
    if clock_format not in ("12","24") or clock_corner not in ALLOWED_CORNERS:raise ValueError("invalid clock preferences")
    return WeatherSettings(enabled=enabled, corner=corner, location=location, units=units, clockStyle=clock_style,
                           clockFormat=clock_format, clockCorner=clock_corner, locationQuery=location_query, **options)


def load_settings(path: str | Path) -> WeatherSettings:
    target = Path(path)
    if not target.exists():
        return WeatherSettings()
    return parse_settings(json.loads(target.read_text(encoding="utf-8")))


def save_settings(path: str | Path, settings: WeatherSettings) -> None:
    _atomic_json(Path(path), asdict(settings))


def load_cache(path: str | Path) -> dict | None:
    target = Path(path)
    if not target.exists():
        return None
    data = json.loads(target.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else None


def _request_json(url: str, timeout: float = 12.0) -> dict:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"api.weather.gov", "geocoding-api.open-meteo.com", "api.open-meteo.com"}:
        raise ValueError("untrusted weather URL")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": ACCEPT},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(1048577)
        if len(raw) > 1048576:
            raise ValueError("oversized weather response")
        data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("NWS response was not an object")
    return data


def _condition_key(description: str) -> str:
    text = description.lower()
    if any(word in text for word in ("thunder", "storm")):
        return "storm"
    if any(word in text for word in ("snow", "sleet", "ice", "freezing")):
        return "snow"
    if any(word in text for word in ("rain", "drizzle", "shower")):
        return "rain"
    if any(word in text for word in ("fog", "mist", "haze")):
        return "fog"
    if any(word in text for word in ("cloud", "overcast")):
        return "cloudy"
    if any(word in text for word in ("partly", "mostly sunny", "mostly clear")):
        return "partly-cloudy"
    if any(word in text for word in ("clear", "sunny", "fair")):
        return "clear"
    if "wind" in text:
        return "wind"
    return "unknown"


def refresh_weather(cache_path: str | Path, settings: WeatherSettings | None = None) -> dict:
    location = validated_location(settings.location) if settings and settings.location else None
    if location and location["country"] != "US":
        return refresh_global_weather(cache_path, location)
    try:
        payload = _nws_weather(location)
    except (OSError, ValueError):
        if location is None:
            raise
        return refresh_global_weather(cache_path, location)
    # A local storage error must not be mistaken for an unavailable provider.
    _atomic_json(Path(cache_path), payload)
    return payload


def _nws_daily(periods):
    days = {}
    for item in periods[:16]:
        try:
            start = dt.datetime.fromisoformat(item["startTime"])
            temperature = item["temperature"]
            daytime = item["isDaytime"]
            if type(temperature) not in (int, float) or not math.isfinite(temperature) or type(daytime) is not bool:
                continue
            if item["temperatureUnit"] == "C":
                temperature = temperature * 9 / 5 + 32
            elif item["temperatureUnit"] != "F":
                continue
            day = start.date()
            if not daytime and start.hour < 6:
                day -= dt.timedelta(days=1)
            row = days.setdefault(day, {"date": day.isoformat(), "highF": None, "lowF": None})
            key = "highF" if daytime else "lowF"
            row[key] = round(temperature)
            summary = item.get("shortForecast")
            if isinstance(summary, str) and summary.strip() and (daytime or "description" not in row):
                row.update(description=summary.strip()[:120], condition=_condition_key(summary))
        except (KeyError, TypeError, ValueError):
            continue
    return [days[day] for day in sorted(days)]


def _global_daily(daily):
    if not isinstance(daily, dict):
        return []
    fields = [daily.get(key) for key in ("time", "temperature_2m_max", "temperature_2m_min")]
    if not all(isinstance(value, list) for value in fields):
        return []
    rows = []
    codes = daily.get("weather_code")
    for index, (date, high, low) in enumerate(zip(*(value[:5] for value in fields))):
        try:
            date = dt.date.fromisoformat(date).isoformat()
        except (TypeError, ValueError):
            continue
        values = [round(value) if type(value) in (int, float) and math.isfinite(value) else None
                  for value in (high, low)]
        if any(value is not None for value in values):
            row = dict(date=date, highF=values[0], lowF=values[1])
            if isinstance(codes, list) and index < len(codes) and type(codes[index]) is int:
                description = _wmo_description(codes[index])
                row.update(description=description, condition=_condition_key(description))
            rows.append(row)
    return rows


def _nws_weather(location: dict | None = None) -> dict:
    latitude = location["latitude"] if location else DEFAULT_LATITUDE
    longitude = location["longitude"] if location else DEFAULT_LONGITUDE
    point = _request_json(
        f"https://api.weather.gov/points/{latitude:.4f},{longitude:.4f}"
    )
    props = point.get("properties") or {}
    stations_url = str(props.get("observationStations") or "")
    hourly_url = str(props.get("forecastHourly") or "")
    if not stations_url:
        raise ValueError("NWS points response did not include observation stations")

    stations = _request_json(stations_url + "?limit=1")
    features = stations.get("features") or []
    if not features:
        raise ValueError("NWS returned no observation stations")
    station_props = features[0].get("properties") or {}
    station = str(station_props.get("stationIdentifier") or "")
    if not station:
        raise ValueError("NWS station identifier missing")

    observation = _request_json(
        f"https://api.weather.gov/stations/{station}/observations/latest"
    )
    obs = observation.get("properties") or {}
    temp_c = (obs.get("temperature") or {}).get("value")
    description = str(obs.get("textDescription") or "").strip()

    if temp_c is None and hourly_url:
        hourly = _request_json(hourly_url)
        periods = (hourly.get("properties") or {}).get("periods") or []
        if periods:
            first = periods[0]
            value = first.get("temperature")
            unit = str(first.get("temperatureUnit") or "F").upper()
            if value is not None:
                temp_f = float(value) if unit == "F" else float(value) * 9.0 / 5.0 + 32.0
            else:
                temp_f = None
            if not description:
                description = str(first.get("shortForecast") or "").strip()
        else:
            temp_f = None
    else:
        temp_f = None if temp_c is None else float(temp_c) * 9.0 / 5.0 + 32.0

    if temp_f is None:
        raise ValueError("NWS temperature unavailable")
    if not description:
        description = "Conditions unavailable"

    forecast = []
    forecast_url = props.get("forecast")
    if isinstance(forecast_url, str) and forecast_url:
        try:
            daily = (_request_json(forecast_url).get("properties") or {}).get("periods")
            if isinstance(daily, list):
                forecast = _nws_daily(daily)
        except (OSError, ValueError):
            pass  # A forecast outage must not discard the current observation.
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    payload = {
        "forecast": forecast,
        "location": location["label"] if location else DEFAULT_LOCATION,
        "latitude": latitude,
        "longitude": longitude,
        "station": station,
        "stationName": str(station_props.get("name") or "").strip(),
        "source": "National Weather Service",
        "temperatureF": int(round(temp_f)),
        "description": description,
        "condition": _condition_key(description),
        "observationTime": obs.get("timestamp"),
        "fetchedAt": now.isoformat(),
    }
    if location:
        payload["timezone"] = location["timezone"]
    return payload


def is_daylight(latitude: float, longitude: float, instant: dt.datetime) -> bool:
    """Approximate apparent sunrise using NOAA solar-position equations (no network)."""
    utc = instant.astimezone(dt.timezone.utc)
    hour = utc.hour + utc.minute / 60 + utc.second / 3600
    days = 366 if utc.year % 4 == 0 and (utc.year % 100 != 0 or utc.year % 400 == 0) else 365
    gamma = 2 * math.pi / days * (utc.timetuple().tm_yday - 1 + (hour - 12) / 24)
    equation = 229.18 * (0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma) - 0.014615 * math.cos(2*gamma) - 0.040849 * math.sin(2*gamma))
    declination = (0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma) - 0.006758 * math.cos(2*gamma) + 0.000907 * math.sin(2*gamma) - 0.002697 * math.cos(3*gamma) + 0.00148 * math.sin(3*gamma))
    angle = math.radians((hour * 60 + equation + 4 * longitude) % 1440 / 4 - 180)
    lat = math.radians(latitude)
    cosine = math.sin(lat) * math.sin(declination) + math.cos(lat) * math.cos(declination) * math.cos(angle)
    return cosine > math.cos(math.radians(90.833))


def api_payload(settings: WeatherSettings, cache: dict | None, *, now: dt.datetime | None = None,
                clock_timezone: str | None = None) -> dict:
    loc = settings.location
    if loc and cache and (cache.get("latitude"), cache.get("longitude")) != (loc["latitude"], loc["longitude"]):
        cache = None
    timezone=clock_timezone or (loc["timezone"] if loc else "America/Chicago")
    instant=now or dt.datetime.now(dt.timezone.utc)
    daylight=is_daylight(loc["latitude"] if loc else DEFAULT_LATITUDE, loc["longitude"] if loc else DEFAULT_LONGITUDE, instant)
    # Approximate phase from the mean synodic month and a UTC new-moon epoch.
    epoch=dt.datetime(2000, 1, 6, 18, 14, tzinfo=dt.timezone.utc)
    phase=((instant-epoch).total_seconds()/(86400*29.530588))%1
    local=instant.astimezone(ZoneInfo(timezone))
    clock_text=local.strftime("%H:%M") if settings.clockFormat=="24" else local.strftime("%I:%M %p").lstrip("0")
    source_label=""
    if cache:
        if cache.get("station"):
            source_label=(str(cache.get("stationName") or cache["station"])+" \u00b7 "+str(cache["station"])) if cache.get("stationName") else str(cache["station"])+" \u00b7 NWS"
        else:source_label=str(cache.get("source") or "")
    weather_date = instant.astimezone(ZoneInfo(loc["timezone"] if loc else "America/Chicago")).date()
    forecasts = cache.get("forecast") if cache else None
    by_date = {}
    if isinstance(forecasts, list):
        by_date = {row["date"]: row for row in forecasts
                   if isinstance(row, dict) and isinstance(row.get("date"), str)}
    days = []
    if by_date:
        for offset in range(5):
            day = weather_date + dt.timedelta(days=offset)
            row = by_date.get(day.isoformat(), {})
            days.append({"day": "Today" if offset == 0 else day.strftime("%a"),
                         "date": day.isoformat(), "highF": row.get("highF"), "lowF": row.get("lowF"),
                         "description": row.get("description"), "condition": row.get("condition")})
    return {
        "forecastDays": days,
        "isDay":daylight, "moonPhase":phase, "southernHemisphere":bool(loc and loc["latitude"] < 0),
        "showLocation":settings.showLocation,"showSource":settings.showSource,"sourceLabel":source_label,
        "clock": {
            "enabled": settings.clockEnabled, "style": settings.clockStyle, "format": settings.clockFormat,
            "corner": settings.clockCorner, "combined": settings.combineWidgets, "text": clock_text,
            "hour": local.hour, "minute": local.minute,
            "date": local.strftime("%A %B ") + str(local.day) + local.strftime(", %Y"),
            "nextTickSeconds": 60 - instant.second - instant.microsecond / 1e6, "timezone": timezone,
        },
        "enabled": settings.enabled,
        "hourlyForecastEnabled": settings.hourlyForecastEnabled,
        "corner": settings.corner,
        "units": settings.units,
        "location": loc["label"] if loc else DEFAULT_LOCATION,
        "selectedLocation": loc,
        "locationQuery": settings.locationQuery,
        "timezone": loc["timezone"] if loc else "America/Chicago",
        "weather": cache,
    }



def validated_location(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("invalid location")
    identifier = value.get("id")
    if type(identifier) is not int or not 0 < identifier < 2147483648:
        raise ValueError("invalid location ID")
    lat, lon = value.get("latitude"), value.get("longitude")
    if type(lat) not in (int, float) or type(lon) not in (int, float) or not math.isfinite(lat) or not math.isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("invalid coordinates")
    tz = value.get("timezone")
    if not isinstance(tz, str) or len(tz) > 100 or not tz or tz.startswith("/") or ".." in tz:
        raise ValueError("invalid time zone")
    try:
        ZoneInfo(tz)
    except (KeyError, ValueError) as exc:
        raise ValueError("unknown time zone") from exc
    label = value.get("label")
    if not isinstance(label, str) or not label.strip() or len(label) > 250:
        raise ValueError("invalid location label")
    country = value.get("country", "US")
    if not isinstance(country, str) or len(country) != 2 or not country.isascii() or not country.isalpha():
        raise ValueError("invalid country")
    return {"id": identifier, "label": label, "latitude": lat, "longitude": lon, "timezone": tz, "country": country.upper()}


def _location(result: dict) -> dict:
    return validated_location({"id": result.get("id"), "label": ", ".join(str(result[k]) for k in ("name", "admin1", "country") if result.get(k)), "latitude": result.get("latitude"), "longitude": result.get("longitude"), "timezone": result.get("timezone"), "country": result.get("country_code")})


def search_locations(query: object, country: object = "US") -> list[dict]:
    if not isinstance(query, str) or not 2 <= len(query.strip()) <= 100 or not isinstance(country, str) or len(country) != 2 or not country.isascii() or not country.isalpha():
        raise ValueError("invalid location search")
    data = _request_json("https://geocoding-api.open-meteo.com/v1/search?" + urlencode({"name": query.strip(), "countryCode": country.upper(), "count": 10, "language": "en"}))
    return [_location(r) for r in data.get("results", [])[:10]]


def resolve_location(identifier: object) -> dict:
    if type(identifier) is not int or not 0 < identifier < 2147483648:
        raise ValueError("invalid location ID")
    return _location(_request_json("https://geocoding-api.open-meteo.com/v1/get?" + urlencode({"id": identifier})))


def _wmo_description(code):
    return ("Clear" if code == 0 else "Partly cloudy" if code in (1,2) else "Cloudy" if code == 3 else "Fog" if code in (45,48) else "Snow" if code in (71,73,75,77,85,86) else "Thunderstorm" if code in (95,96,97,99) else "Rain" if code in (51,53,55,56,57,61,63,65,66,67,80,81,82) else "Conditions unavailable")


def refresh_global_weather(cache_path: str | Path, location: dict) -> dict:
    location = validated_location(location)
    data = _request_json("https://api.open-meteo.com/v1/forecast?" + urlencode({"latitude": location["latitude"], "longitude": location["longitude"], "current": "temperature_2m,weather_code", "daily": "temperature_2m_max,temperature_2m_min,weather_code", "forecast_days": 5, "temperature_unit": "fahrenheit", "timezone": location["timezone"]}))
    current = data.get("current") or {}
    temperature = current.get("temperature_2m")
    if type(temperature) not in (int, float) or not math.isfinite(temperature):
        raise ValueError("weather temperature unavailable")
    code = current.get("weather_code")
    if type(code) is not int:
        raise ValueError("weather condition unavailable")
    description = _wmo_description(code)
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    payload = {"location": location["label"], "latitude": location["latitude"], "longitude": location["longitude"], "temperatureF": int(round(temperature)), "description": description, "condition": _condition_key(description), "observationTime": current.get("time"), "fetchedAt": now.isoformat(), "source": "Open-Meteo", "timezone": location["timezone"]}
    payload["forecast"] = _global_daily(data.get("daily"))
    _atomic_json(Path(cache_path), payload)
    return payload
