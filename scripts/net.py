"""Kleine HTTP-helper zonder externe pakketten, met herhaalpogingen en cache per run."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

_cache = {}


def get_json(url, params=None, headers=None, retries=5, pause=3):
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    key = (url, tuple(sorted((headers or {}).items())))
    if key in _cache:
        return _cache[key]
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "voetbal-voorspeller/1.0", **(headers or {})})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            _cache[key] = data
            return data
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code == 429:  # te veel verzoeken: langer wachten
                time.sleep(pause * 4 * (attempt + 1))
            elif e.code in (401, 403):
                raise RuntimeError(f"Toegang geweigerd ({e.code}) voor {url.split('?')[0]} - controleer je API-sleutel/abonnement") from e
            else:  # 5xx: server even onbereikbaar, langer wachten (3, 6, 9, 12 s)
                time.sleep(pause * (attempt + 1))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last_err = e
            time.sleep(pause * (attempt + 1))
    raise RuntimeError(f"Kon {url.split('?')[0]} niet ophalen: {last_err}")
