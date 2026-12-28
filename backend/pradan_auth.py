"""Direct session connector for authenticated lunar archive portals (PPT Slide 6).

Reference sites from SIH26166 Slide 6:
  1. ISRO PRADAN / Chandrayaan-2  (https://pradan.issdc.gov.in/)       — login required
  2. NASA LROC / LRO-NAC          (https://lroc.im-ldi.com/)           — public live API (PDS ODE)
  3. JAXA DARTS / SELENE Kaguya   (https://darts.isas.jaxa.jp/)        — public live API (USGS STAC)
  4. NASA Planetary Data System   (https://pds.nasa.gov/)              — public live API
  5. H3 Geospatial Indexing       (https://h3geo.org/)                 — local library

Security & compliance:
  - Passwords are NEVER saved to disk, database, logs, or frontend storage.
  - Session cookies live strictly in backend process memory until logout/restart.
  - CAPTCHA / OTP / SSO challenges are NEVER solved or bypassed; if detected,
    the backend reports them honestly so the user can sign in directly in the
    official portal and either import their browser cookies or upload bundles.
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

PRADAN_BASE = "https://pradan.issdc.gov.in"
PRADAN_CH2_URL = "https://pradan.issdc.gov.in/ch2/"
CHMAP_URL = "https://chmapbrowse.issdc.gov.in/"
CHMAP_OIDC_URL = (
    "https://idp.issdc.gov.in/auth/realms/issdc/protocol/openid-connect/auth"
    "?response_type=code&client_id=ch2browse"
    "&redirect_uri=https%3A%2F%2Fchmapbrowse.issdc.gov.in%2Fserver%2F"
    "&login=true&scope=openid"
)
LROC_URL = "https://lroc.im-ldi.com/"
DARTS_URL = "https://darts.isas.jaxa.jp/"
NASA_PDS_URL = "https://pds.nasa.gov/"

USER_AGENT = "ChandraLens-SIH26166/2.0 (User-authenticated lunar research client)"

# In-memory authenticated session store (cleared on restart or explicit logout)
_SESSION_STATE: dict[str, Any] = {
    "pradan": {
        "session": None,
        "authenticated": False,
        "username": None,
        "login_mode": None,
        "last_login_at": None,
        "portal_url": PRADAN_CH2_URL,
        "last_message": "Not signed in. Use your ISRO PRADAN / ISSDC account to connect.",
        "requires_browser_login": False,
    },
    "jaxa_darts": {
        "session": None,
        "authenticated": False,
        "username": None,
        "login_mode": "public_api",
        "last_login_at": None,
        "portal_url": DARTS_URL,
        "last_message": "Public JAXA DARTS / USGS Kaguya TC STAC access active (no login required).",
        "requires_browser_login": False,
    },
    "nasa_lroc": {
        "session": None,
        "authenticated": False,
        "username": None,
        "login_mode": "public_api",
        "last_login_at": None,
        "portal_url": LROC_URL,
        "last_message": "Public NASA PDS ODE & LROC access active (no login required).",
        "requires_browser_login": False,
    },
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _detect_captcha_or_mfa(html: str) -> str | None:
    low = html.lower()
    if any(k in low for k in ("g-recaptcha", "hcaptcha", "cf-turnstile", "captcha", "enter the code shown", "verification code")):
        return "Portal presented a CAPTCHA/anti-bot verification gate. Complete sign-in directly in the official portal browser page."
    if any(k in low for k in ("otp", "one-time password", "two-factor", "2fa", "totp")):
        return "Portal requires OTP / two-factor authentication. Complete sign-in in the official portal browser page."
    return None


def get_accounts_status() -> dict[str, Any]:
    """Return non-sensitive status for every reference archive from the PPT."""
    def _pub(key: str, label: str, agency: str, auth_required: bool, endpoints: list[str]) -> dict[str, Any]:
        st = _SESSION_STATE[key]
        return {
            "id": key,
            "label": label,
            "agency": agency,
            "auth_required": auth_required,
            "authenticated": bool(st["authenticated"]) or (not auth_required),
            "session_active": bool(st["authenticated"]),
            "username": st["username"],
            "login_mode": st["login_mode"],
            "last_login_at": st["last_login_at"],
            "portal_url": st["portal_url"],
            "endpoints": endpoints,
            "message": st["last_message"],
            "requires_browser_login": bool(st["requires_browser_login"]),
        }

    return {
        "portals": [
            _pub(
                "pradan",
                "ISRO PRADAN — Chandrayaan-2 (OHRC, TMC-2, IIRS)",
                "ISRO / ISSDC",
                True,
                [PRADAN_BASE, PRADAN_CH2_URL, CHMAP_URL, CHMAP_OIDC_URL],
            ),
            _pub(
                "nasa_lroc",
                "NASA LROC / PDS ODE — LRO-NAC",
                "NASA / PDS",
                False,
                [LROC_URL, NASA_PDS_URL, "https://oderest.rsl.wustl.edu/live2/"],
            ),
            _pub(
                "jaxa_darts",
                "JAXA DARTS / USGS STAC — SELENE Kaguya TC",
                "JAXA / USGS",
                False,
                [DARTS_URL, "https://stac.astrogeology.usgs.gov/api/search"],
            ),
        ]
    }


def login_pradan(username: str, password: str, portal_url: str = CHMAP_OIDC_URL, timeout: int = 20) -> dict[str, Any]:
    """Attempt direct session login to ISRO PRADAN using the user's own account.

    If PRADAN displays a CAPTCHA/SSO/OTP gate, immediately stops and reports it
    honestly without trying to bypass it.
    """
    username = username.strip()
    if not username or not password:
        return {"ok": False, "authenticated": False, "message": "Username and password are required."}

    sess = requests.Session()
    sess.headers.update({"User-Agent": USER_AGENT})

    target_url = portal_url.strip() or PRADAN_CH2_URL
    try:
        r0 = sess.get(target_url, timeout=timeout, allow_redirects=True)
    except Exception as exc:
        msg = f"Could not reach {target_url}: {exc}"
        _SESSION_STATE["pradan"].update({"authenticated": False, "last_message": msg, "requires_browser_login": False})
        return {"ok": False, "authenticated": False, "message": msg, "portal_url": target_url}

    gate = _detect_captcha_or_mfa(r0.text)
    if gate:
        _SESSION_STATE["pradan"].update({
            "session": None,
            "authenticated": False,
            "username": username,
            "last_message": gate,
            "requires_browser_login": True,
        })
        return {
            "ok": False,
            "authenticated": False,
            "requires_browser_login": True,
            "portal_url": r0.url,
            "message": gate,
        }

    # Parse login form (supports standard HTML & Keycloak/CAS forms)
    soup = BeautifulSoup(r0.text, "html.parser")
    form = soup.find("form", {"id": re.compile(r"login|kc-form", re.I)}) or soup.find("form")
    if not form:
        # Check if PRADAN loaded a JS SPA or redirected unexpectedly
        msg = (
            "PRADAN did not expose a direct HTML login form (it may use JavaScript SSO or CAPTCHA). "
            "Sign in directly at the portal in your browser, then either paste your session cookie "
            "header or upload downloaded PDS4 bundles."
        )
        _SESSION_STATE["pradan"].update({
            "session": None,
            "authenticated": False,
            "username": username,
            "last_message": msg,
            "requires_browser_login": True,
        })
        return {
            "ok": False,
            "authenticated": False,
            "requires_browser_login": True,
            "portal_url": r0.url,
            "message": msg,
        }

    action = urljoin(r0.url, form.get("action") or r0.url)
    payload: dict[str, str] = {}
    user_field = None
    pass_field = None
    for inp in form.find_all("input"):
        name = inp.get("name")
        if not name:
            continue
        itype = (inp.get("type") or "text").lower()
        val = inp.get("value") or ""
        payload[name] = val
        if itype == "password" and not pass_field:
            pass_field = name
        elif itype in ("text", "email") and not user_field and any(k in name.lower() for k in ("user", "email", "login", "id", "name")):
            user_field = name

    if not user_field:
        user_field = "username"
    if not pass_field:
        pass_field = "password"
    payload[user_field] = username
    payload[pass_field] = password

    try:
        r1 = sess.post(action, data=payload, timeout=timeout, allow_redirects=True)
    except Exception as exc:
        msg = f"Login POST failed: {exc}"
        _SESSION_STATE["pradan"].update({"authenticated": False, "last_message": msg})
        return {"ok": False, "authenticated": False, "message": msg, "portal_url": r0.url}

    gate2 = _detect_captcha_or_mfa(r1.text)
    if gate2:
        _SESSION_STATE["pradan"].update({
            "session": None,
            "authenticated": False,
            "username": username,
            "last_message": gate2,
            "requires_browser_login": True,
        })
        return {
            "ok": False,
            "authenticated": False,
            "requires_browser_login": True,
            "portal_url": r1.url,
            "message": gate2,
        }

    low = r1.text.lower()
    still_on_login = ("type=\"password\"" in low or "type='password'" in low) and any(
        k in low for k in ("invalid username", "invalid password", "authentication failed", "sign in", "login")
    )
    has_auth_cookie = len(sess.cookies) > 0
    authenticated = r1.status_code == 200 and has_auth_cookie and not still_on_login

    if authenticated:
        masked_user = username if len(username) <= 3 else username[:2] + "***" + username[-2:]
        msg = f"Connected to ISRO PRADAN as {masked_user} (in-memory session active)."
        _SESSION_STATE["pradan"].update({
            "session": sess,
            "authenticated": True,
            "username": masked_user,
            "login_mode": "form_session",
            "last_login_at": _now_iso(),
            "portal_url": r1.url,
            "last_message": msg,
            "requires_browser_login": False,
        })
        return {"ok": True, "authenticated": True, "username": masked_user, "message": msg, "portal_url": r1.url}

    msg = "Login was not accepted by PRADAN (verify credentials, or check if CAPTCHA/SSO is required in browser)."
    _SESSION_STATE["pradan"].update({
        "session": None,
        "authenticated": False,
        "username": None,
        "last_message": msg,
        "requires_browser_login": True,
    })
    return {
        "ok": False,
        "authenticated": False,
        "requires_browser_login": True,
        "status_code": r1.status_code,
        "portal_url": r1.url,
        "message": msg,
    }


def attach_pradan_cookie(cookie_header: str, username_label: str = "browser-session", portal_url: str = PRADAN_CH2_URL) -> dict[str, Any]:
    """Attach an existing browser session cookie header to query PRADAN after browser login."""
    clean = cookie_header.strip()
    if not clean:
        return {"ok": False, "authenticated": False, "message": "Cookie header cannot be empty."}
    sess = requests.Session()
    sess.headers.update({"User-Agent": USER_AGENT, "Cookie": clean})

    # Verify session reachability lightly (does not bypass auth)
    note = "Browser session cookie attached in backend memory."
    reachable = False
    try:
        r = sess.get(portal_url, timeout=12, allow_redirects=True)
        reachable = r.status_code == 200
        if "type=\"password\"" in r.text.lower():
            note = "Cookie attached, though PRADAN still returned a login page (cookie may be expired or scoped to another subdomain)."
        elif reachable:
            note = "Browser session verified against PRADAN (HTTP 200)."
    except Exception as exc:
        note = f"Cookie attached in memory (portal probe warning: {exc})."

    _SESSION_STATE["pradan"].update({
        "session": sess,
        "authenticated": True,
        "username": username_label or "browser-session",
        "login_mode": "cookie_session",
        "last_login_at": _now_iso(),
        "portal_url": portal_url,
        "last_message": note,
        "requires_browser_login": False,
    })
    return {"ok": True, "authenticated": True, "reachable": reachable, "message": note}


def logout_pradan() -> dict[str, Any]:
    sess = _SESSION_STATE["pradan"].get("session")
    if sess is not None:
        try:
            sess.close()
        except Exception:
            pass
    _SESSION_STATE["pradan"].update({
        "session": None,
        "authenticated": False,
        "username": None,
        "login_mode": None,
        "last_login_at": None,
        "last_message": "Signed out. In-memory PRADAN session cleared.",
        "requires_browser_login": False,
    })
    return {"ok": True, "authenticated": False, "message": _SESSION_STATE["pradan"]["last_message"]}


def query_pradan_if_authenticated(lat: float, lon: float, radius_deg: float = 0.5, timeout: int = 12) -> dict[str, Any]:
    """Attempt a read-only authenticated lookup on PRADAN CH2 when a session is active.

    Always returns honest status + portal deep-link; never fabricates results.
    """
    st = _SESSION_STATE["pradan"]
    chmap_link = f"{CHMAP_URL}"
    if not st["authenticated"] or st["session"] is None:
        return {
            "source": "isro_pradan",
            "authenticated": False,
            "count": 0,
            "products": [],
            "portal_url": PRADAN_CH2_URL,
            "mapbrowse_url": chmap_link,
            "message": "Sign in with your ISRO PRADAN account (Accounts tab) or upload downloaded PDS4 bundles to include live Chandrayaan-2 scenes.",
        }

    sess: requests.Session = st["session"]
    t0 = time.perf_counter()
    try:
        # Probe CH2 browse endpoint with active user session cookies
        resp = sess.get(
            PRADAN_CH2_URL,
            params={
                "minlat": f"{max(-90.0, lat - radius_deg):.4f}",
                "maxlat": f"{min(90.0, lat + radius_deg):.4f}",
                "minlon": f"{lon - radius_deg:.4f}",
                "maxlon": f"{lon + radius_deg:.4f}",
            },
            timeout=timeout,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        if resp.status_code != 200:
            return {
                "source": "isro_pradan",
                "authenticated": True,
                "count": 0,
                "products": [],
                "elapsed_ms": elapsed_ms,
                "portal_url": PRADAN_CH2_URL,
                "mapbrowse_url": chmap_link,
                "message": f"PRADAN returned HTTP {resp.status_code}. Open PRADAN/CHMAP directly to download OHRC/TMC-2/IIRS products for this coordinate.",
            }
        # Extract any direct PDS4 product/bundle links matching OHRC/TMC/IIRS
        soup = BeautifulSoup(resp.text, "html.parser")
        found: list[dict[str, Any]] = []
        seen: set[str] = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            txt = (a.get_text() or "").strip()
            combo = f"{href} {txt}".upper()
            if any(k in combo for k in ("CH2_OHR", "CH2_TMC", "CH2_IIR", ".ZIP", "OHRC", "TMC2", "IIRS")) and any(
                ext in href.lower() for ext in (".zip", ".xml", ".img", ".qub", "download", "browse")
            ):
                full_url = urljoin(resp.url, href)
                if full_url in seen:
                    continue
                seen.add(full_url)
                inst = "OHRC" if "OHR" in combo else "TMC-2" if "TMC" in combo else "IIRS" if "IIR" in combo else "CH2"
                found.append({
                    "product_id": txt[:80] or full_url.rsplit("/", 1)[-1],
                    "instrument": inst,
                    "download_url": full_url,
                })
                if len(found) >= 12:
                    break
        msg = (
            f"Retrieved {len(found)} Chandrayaan-2 link(s) from authenticated PRADAN session."
            if found
            else "PRADAN session is active (HTTP 200), but no direct machine-readable product links matched this query endpoint. Use CHMAP Browse to filter by lat/lon and upload the downloaded .zip here."
        )
        return {
            "source": "isro_pradan",
            "authenticated": True,
            "count": len(found),
            "products": found,
            "elapsed_ms": elapsed_ms,
            "portal_url": PRADAN_CH2_URL,
            "mapbrowse_url": chmap_link,
            "message": msg,
        }
    except Exception as exc:
        return {
            "source": "isro_pradan",
            "authenticated": True,
            "count": 0,
            "products": [],
            "portal_url": PRADAN_CH2_URL,
            "mapbrowse_url": chmap_link,
            "message": f"Authenticated PRADAN query failed: {exc}",
        }
