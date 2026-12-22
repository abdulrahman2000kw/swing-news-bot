"""
بوت أخبار The SWING ARROW — مصادر رسمية فقط
==================================================
المصادر:
  • FRED (بنك الاحتياطي الفيدرالي في سانت لويس): مواعيد ونتائج البيانات الرسمية
    من مكتب العمل BLS ومكتب التحليل الاقتصادي BEA ووزارة التجارة
  • الاحتياطي الفيدرالي federalreserve.gov: مواعيد اجتماعات FOMC، والبيانات الصحفية والقرارات
  • هيئة تداول السلع CFTC: تقرير COT

الأوضاع:
  watch  : كل 5 دقايق. تنبيه قبل الخبر، ونتيجة الخبر أول ما تنزل، وقرارات الفيدرالي
  daily  : الصبح. أخبار اليوم القوية
  weekly : السبت. ملخص الأسبوع كامل (نتايج، فائدة وعوائد ودولار ونفط، COT، أخبار الأسبوع الجاي)
  cot    : ملخص COT بروحه
  test   : رسالة تجربة
  getid  : يطبع رقم القروب

المتغيرات (GitHub Secrets):
  TELEGRAM_BOT_TOKEN  توكن البوت
  TELEGRAM_CHAT_ID    رقم القروب
  FRED_API_KEY        مفتاح FRED المجاني
  TELEGRAM_THREAD_ID  اختياري: رقم القسم (فاضي = General)
  ADMIN_CHAT_ID       اختياري: رقمك على الخاص عشان يوصلك تنبيه إذا صار خطأ
"""

import datetime as dt
import html
import json
import os
import sys
import time
import traceback
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

KW = ZoneInfo("Asia/Kuwait")
NY = ZoneInfo("America/New_York")

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
THREAD_ID = os.environ.get("TELEGRAM_THREAD_ID", "")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", "")
FRED_KEY = os.environ.get("FRED_API_KEY", "")

STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json")
UA = {"User-Agent": "Mozilla/5.0 (SwingArrowNewsBot)"}

FRED_API = "https://api.stlouisfed.org/fred"
COT_URL = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"  # Legacy - Futures Only
FED_RSS = "https://www.federalreserve.gov/feeds/press_monetary.xml"

# ---------------- الأخبار الرسمية عالية التأثير ----------------
# رقم الإصدار في FRED، والوقت بتوقيت نيويورك (كلها 8:30 الصبح)
RELEASES = {
    10: {"name": "التضخم CPI", "top": True, "src": "مكتب العمل الأمريكي BLS"},
    50: {"name": "الوظائف NFP والبطالة", "top": True, "src": "مكتب العمل الأمريكي BLS"},
    54: {"name": "مؤشر PCE (المفضل للفيدرالي)", "top": True, "src": "مكتب التحليل الاقتصادي BEA"},
    46: {"name": "أسعار المنتجين PPI", "top": False, "src": "مكتب العمل الأمريكي BLS"},
    53: {"name": "الناتج المحلي GDP", "top": False, "src": "مكتب التحليل الاقتصادي BEA"},
    9: {"name": "مبيعات التجزئة", "top": False, "src": "وزارة التجارة الأمريكية"},
}
RELEASE_TIME = (8, 30)

# مواعيد 2027 الرسمية من جدول البيت الأبيض (OMB) لمؤشرات الاقتصاد الفيدرالية الرئيسية
# المصدر: whitehouse.gov/wp-content/uploads/2026/10/FY2027-PFEI.pdf (مطابقة لتقويم BLS و BEA)
# FRED ما ينشر مواعيد مستقبلية لهالبيانات، فهذي المرجع الأساسي
# ⚠️ حدّثها كل سنة
_SCHED_2027 = {
    50: [8, 5, 5, 2, 7, 4, 2, 6, 3, 8, 5, 3],              # الوظائف NFP
    10: [13, 11, 10, 13, 12, 10, 14, 11, 14, 14, 10, 10],  # CPI
    46: [14, 12, 12, 14, 13, 11, 15, 10, 10, 15, 12, 15],  # PPI
    54: [28, 25, 31, 29, 27, 25, 29, 25, 30, 28, 24, 22],  # PCE
    9: [15, 17, 16, 16, 14, 16, 16, 16, 16, 15, 16, 15],   # مبيعات التجزئة
}
OFFICIAL_SCHEDULE = {rid: [f"2027-{m:02d}-{d:02d}" for m, d in enumerate(days, 1)] for rid, days in _SCHED_2027.items()}
OFFICIAL_SCHEDULE[53] = ["2027-01-28", "2027-04-29", "2027-07-29", "2027-10-28"]  # GDP التقدير الأولي

# مواعيد قرار الفائدة (اليوم الثاني من الاجتماع) من موقع الفيدرالي — الجدول المعدّل 12/11/2026
# اجتماع 26-27 أكتوبر 2027 مخصص لنقاش الاستراتيجية وما فيه قرار
# ⚠️ حدّث هالقائمة كل سنة من: federalreserve.gov/monetarypolicy/fomccalendars.htm
FOMC_DECISIONS = [
    "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09",
    "2027-07-28", "2027-09-15", "2027-11-17", "2028-01-26",
]

# ---------------- COT ----------------
COT_MARKETS = {
    "088691": "🥇 الذهب XAUUSD",
    "084691": "🥈 الفضة XAGUSD",
    "067651": "🛢️ النفط WTI",
    "099741": "🇪🇺 اليورو EURUSD",
}

AR_DAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
             "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


# =====================================================================
# أدوات عامة
# =====================================================================
def http_get(url, params=None, tries=3):
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def tg(method, data):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}", data=body)
    with urllib.request.urlopen(req, timeout=30) as r:
        res = json.loads(r.read())
    if not res.get("ok"):
        raise RuntimeError(res)
    return res


def send(text, chat_id=None, thread=True):
    chat_id = chat_id or CHAT_ID
    if not TOKEN or not chat_id:
        print("----- (ما فيه توكن، هذي معاينة) -----\n" + text)
        return
    # تلجرام يقبل 4096 حرف بالرسالة، نقسم على الفقرات
    parts, cur = [], ""
    for block in text.split("\n\n"):
        if len(cur) + len(block) + 2 > 3900:
            parts.append(cur)
            cur = block
        else:
            cur = f"{cur}\n\n{block}" if cur else block
    parts.append(cur)
    for p in parts:
        data = {"chat_id": chat_id, "text": p, "parse_mode": "HTML", "disable_web_page_preview": "true"}
        if thread and THREAD_ID and chat_id == CHAT_ID:
            data["message_thread_id"] = THREAD_ID
        tg("sendMessage", data)
        time.sleep(1)


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1, sort_keys=True)


def esc(s):
    return html.escape(str(s or ""))


def num(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return 0


def fmt(n):
    return f"{n:+,}"


def now_kw():
    return dt.datetime.now(KW)


def arrow(cur, prev):
    if prev is None or cur == prev:
        return "➖"
    return "🔺" if cur > prev else "🔻"


# =====================================================================
# FRED: المواعيد والنتائج الرسمية
# =====================================================================
def fred(path, **params):
    if not FRED_KEY:
        raise RuntimeError("FRED_API_KEY مو موجود")
    params.update(api_key=FRED_KEY, file_type="json")
    return json.loads(http_get(f"{FRED_API}/{path}", params))


def obs(series, n=15):
    """آخر n قراءات (الأحدث أول)"""
    data = fred("series/observations", series_id=series, sort_order="desc", limit=n)
    out = []
    for o in data.get("observations", []):
        if o["value"] not in (".", ""):
            out.append((o["date"], float(o["value"])))
    return out


def _shift(date_str, months):
    d = dt.date.fromisoformat(date_str)
    m = d.month - 1 + months
    return dt.date(d.year + m // 12, m % 12 + 1, 1).isoformat()


def _change(series, back):
    """التغير % عن قبل `back` شهر — بالتاريخ، عشان لو فيه شهر ناقص (مثل إغلاق الحكومة) ما يغلط"""
    o = obs(series, 30)
    v = dict(o)
    d0 = o[0][0]

    def ch(a, b):
        return (v[a] / v[b] - 1) * 100 if a in v and b in v else None

    d1 = _shift(d0, -1)
    return d0, ch(d0, _shift(d0, -back)), ch(d1, _shift(d1, -back))


def mm(series):
    return _change(series, 1)


def yy(series):
    return _change(series, 12)


def line(label, cur, prev, unit="%", dec=1):
    if cur is None:
        return f"• {label}: غير متوفر"
    if prev is None:
        return f"• {label}: <b>{cur:.{dec}f}{unit}</b>"
    return f"• {label}: <b>{cur:.{dec}f}{unit}</b> {arrow(round(cur, dec), round(prev, dec))} (السابق {prev:.{dec}f}{unit})"


def period_name(date_str, quarterly=False):
    d = dt.date.fromisoformat(date_str)
    if quarterly:
        return f"الربع {(d.month - 1) // 3 + 1} {d.year}"
    return f"{AR_MONTHS[d.month - 1]} {d.year}"


def release_result(rid):
    """يرجع (تاريخ آخر قراءة, الأسطر)"""
    if rid == 10:
        d, a, b = yy("CPIAUCSL")
        _, c, e = mm("CPIAUCSL")
        _, f, g = yy("CPILFESL")
        _, h, i = mm("CPILFESL")
        lines = [line("التضخم السنوي", a, b), line("التضخم الشهري", c, e),
                 line("التضخم الأساسي السنوي", f, g), line("التضخم الأساسي الشهري", h, i)]
        return d, period_name(d), lines
    if rid == 50:
        p = obs("PAYEMS", 4)
        u = obs("UNRATE", 3)
        d, w, w0 = mm("CES0500000003")
        jobs, jobs0 = p[0][1] - p[1][1], p[1][1] - p[2][1]
        lines = [f"• الوظائف الجديدة NFP: <b>{jobs:+,.0f} ألف</b> {arrow(jobs, jobs0)} (السابق {jobs0:+,.0f} ألف)",
                 line("معدل البطالة", u[0][1], u[1][1]),
                 line("متوسط الأجور بالساعة (شهري)", w, w0)]
        return p[0][0], period_name(p[0][0]), lines
    if rid == 54:
        d, a, b = yy("PCEPILFE")
        _, c, e = mm("PCEPILFE")
        _, f, g = yy("PCEPI")
        lines = [line("PCE الأساسي السنوي", a, b), line("PCE الأساسي الشهري", c, e),
                 line("PCE العام السنوي", f, g)]
        return d, period_name(d), lines
    if rid == 46:
        d, a, b = yy("PPIFIS")
        _, c, e = mm("PPIFIS")
        return d, period_name(d), [line("أسعار المنتجين السنوي", a, b), line("أسعار المنتجين الشهري", c, e)]
    if rid == 53:
        o = obs("A191RL1Q225SBEA", 2)
        return o[0][0], period_name(o[0][0], True), [line("نمو الناتج المحلي (سنوي مُعدّل)", o[0][1], o[1][1])]
    if rid == 9:
        d, a, b = mm("RSAFS")
        return d, period_name(d), [line("مبيعات التجزئة الشهري", a, b)]
    raise ValueError(rid)


def release_dates(state, rid):
    """مواعيد الإصدار الرسمية من FRED (تنحفظ يوم واحد عشان نخفف الطلبات)"""
    cache = state.setdefault("dates_cache", {})
    today = now_kw().date().isoformat()
    c = cache.get(str(rid))
    if c and c.get("on") == today and c.get("v") == 2:
        return c["dates"]
    start = (now_kw().date() - dt.timedelta(days=10)).isoformat()
    try:
        data = fred("release/dates", release_id=rid, realtime_start=start, realtime_end="9999-12-31",
                    include_release_dates_with_no_data="true", sort_order="asc", limit=40)
        found = {d["date"] for d in data.get("release_dates", [])}
    except Exception as ex:
        print(f"FRED release/dates {rid}: {ex}")
        found = set()
    dates = sorted(found | {d for d in OFFICIAL_SCHEDULE.get(rid, []) if d >= start})
    cache[str(rid)] = {"on": today, "dates": dates, "v": 2}
    return dates


def calendar(state):
    """كل الأحداث القوية كقائمة مرتبة بتوقيت الكويت"""
    events = []
    for rid, info in RELEASES.items():
        try:
            dates = release_dates(state, rid)
        except Exception as ex:
            print(f"تعذر جلب مواعيد {info['name']}: {ex}")
            continue
        for d in dates:
            t = dt.datetime.combine(dt.date.fromisoformat(d), dt.time(*RELEASE_TIME), NY).astimezone(KW)
            events.append({"key": f"r{rid}|{d}", "rid": rid, "t": t, "top": info["top"],
                           "name": info["name"], "src": info["src"]})
    for d in FOMC_DECISIONS:
        day = dt.date.fromisoformat(d)
        t = dt.datetime.combine(day, dt.time(14, 0), NY).astimezone(KW)
        t2 = dt.datetime.combine(day, dt.time(14, 30), NY).astimezone(KW)
        events.append({"key": f"fomc|{d}", "t": t, "top": True, "name": "قرار الفائدة + بيان الفيدرالي FOMC",
                       "src": "الاحتياطي الفيدرالي"})
        events.append({"key": f"pc|{d}", "t": t2, "top": True, "name": "المؤتمر الصحفي لرئيس الفيدرالي",
                       "src": "الاحتياطي الفيدرالي"})
    events.sort(key=lambda e: e["t"])
    return events


def event_line(e, with_day=False):
    icon = "🔥" if e["top"] else "🔴"
    when = f"{AR_DAYS[e['t'].weekday()]} {e['t']:%d/%m} " if with_day else ""
    return f"{icon} {when}<b>{e['t']:%H:%M}</b>  {esc(e['name'])}"


# =====================================================================
# الفيدرالي RSS
# =====================================================================
def parse_feed(raw):
    root = ET.fromstring(raw)
    atom = "{http://www.w3.org/2005/Atom}"
    items = [(it.findtext("title", "").strip(), it.findtext("link", "").strip()) for it in root.iter("item")]
    for it in root.iter(atom + "entry"):
        link_el = it.find(atom + "link")
        items.append((it.findtext(atom + "title", "").strip(), (link_el.get("href", "") if link_el is not None else "").strip()))
    return items


def fed_news(state):
    items = parse_feed(http_get(FED_RSS))
    first_run = "fed_seen" not in state
    seen = set(state.get("fed_seen", []))
    new = [(t, l) for t, l in items if l and l not in seen]
    if not first_run:
        for title, link in reversed(new[:5]):
            send(f"🏦 <b>الاحتياطي الفيدرالي — بيان رسمي</b>\n\n{esc(title)}\n{esc(link)}")
            log_week(state, f"🏦 {title}")
    state["fed_seen"] = ([l for _, l in items] + list(seen))[:100]


def log_week(state, text):
    log = state.setdefault("week_log", [])
    log.append({"t": now_kw().isoformat(), "text": text})
    cutoff = (now_kw() - dt.timedelta(days=14)).isoformat()
    state["week_log"] = [x for x in log if x["t"] >= cutoff]


# =====================================================================
# watch: كل 5 دقايق
# =====================================================================
def watch():
    state = load_state()
    errors = []
    now = now_kw()

    try:
        events = calendar(state)
    except Exception as ex:
        events = []
        errors.append(f"التقويم: {ex}")

    # 1) تنبيه قبل الخبر (35 دقيقة أو أقل)
    reminded = state.setdefault("reminded", [])
    due = [e for e in events if 0 < (e["t"] - now).total_seconds() / 60 <= 35 and e["key"] not in reminded]
    if due:
        mins = int((due[0]["t"] - now).total_seconds() / 60)
        send(f"⏰ <b>تنبيه: خبر قوي بعد {mins} دقيقة</b>\n\n" + "\n".join(event_line(e) for e in due)
             + "\n\n⚠️ تجنب الدخول قبل الخبر بربع ساعة وبعده بربع ساعة.")
        reminded.extend(e["key"] for e in due)
    state["reminded"] = reminded[-300:]

    # 2) نتيجة الخبر أول ما تنزل رسمياً (يفحص لين 6 ساعات بعد الموعد)
    last = state.setdefault("last_obs", {})
    for e in events:
        if "rid" not in e:
            continue
        since = (now - e["t"]).total_seconds() / 3600
        rid = str(e["rid"])
        if rid not in last:  # أول تشغيل: نحفظ آخر قراءة بدون إرسال
            try:
                last[rid] = release_result(e["rid"])[0]
            except Exception as ex:
                errors.append(f"{e['name']}: {ex}")
            continue
        if not 0 <= since <= 6 or state.get("done", {}).get(e["key"]):
            continue
        try:
            d, period, lines = release_result(e["rid"])
        except Exception as ex:
            errors.append(f"{e['name']}: {ex}")
            continue
        if d != last[rid]:
            icon = "🔥" if e["top"] else "🔴"
            send(f"{icon} <b>صدرت النتيجة: {esc(e['name'])}</b>\n<i>الفترة: {period} • المصدر: {e['src']}</i>\n\n"
                 + "\n".join(lines))
            last[rid] = d
            state.setdefault("done", {})[e["key"]] = True
            log_week(state, f"{icon} <b>{e['name']}</b> ({period})\n" + "\n".join(lines))
    # نظافة
    keep = {e["key"] for e in events}
    state["done"] = {k: v for k, v in state.get("done", {}).items() if k in keep}

    # 3) بيانات الفيدرالي
    try:
        fed_news(state)
    except Exception as ex:
        errors.append(f"الفيدرالي: {ex}")

    save_state(state)
    report_errors(state, errors)


def report_errors(state, errors):
    """ينبهك على الخاص إذا نفس المشكلة استمرت (مو من أول مرة)"""
    if not errors:
        state.pop("err_count", None)
        save_state(state)
        return
    print("\n".join(errors))
    state["err_count"] = state.get("err_count", 0) + 1
    if state["err_count"] == 6 and ADMIN_CHAT_ID:  # تقريباً نص ساعة متواصلة
        send("⚠️ <b>بوت الأخبار يواجه مشكلة</b>\n\n" + esc("\n".join(errors))[:1500], chat_id=ADMIN_CHAT_ID, thread=False)
    save_state(state)


# =====================================================================
# daily: الصبح
# =====================================================================
def daily():
    state = load_state()
    today = now_kw().date()
    events = [e for e in calendar(state) if e["t"].date() == today]
    save_state(state)
    head = f"📰 <b>أخبار اليوم القوية — {AR_DAYS[today.weekday()]} {today:%d/%m}</b>\n<i>بتوقيت الكويت • مصادر رسمية</i>"
    if not events:
        send(head + "\n\n✅ ما فيه أخبار أمريكية قوية اليوم.")
        return
    send(head + "\n\n" + "\n".join(event_line(e) for e in events)
         + "\n\n🔥 = تضخم / فائدة / وظائف (الأقوى تأثيراً)\n⏰ بيوصلك تنبيه قبل كل خبر، والنتيجة أول ما تنزل.")


# =====================================================================
# COT
# =====================================================================
def bar(idx):
    filled = round(idx / 10)
    return "▰" * filled + "▱" * (10 - filled)


def cot_text():
    codes = ",".join(f"'{c}'" for c in COT_MARKETS)
    rows = json.loads(http_get(COT_URL, {
        "$where": f"cftc_contract_market_code in ({codes})",
        "$order": "report_date_as_yyyy_mm_dd DESC",
        "$limit": 60 * len(COT_MARKETS),
    }))
    if not rows:
        return "⚠️ ما قدرت أجيب تقرير COT هالأسبوع."
    history = {}
    for r in rows:
        history.setdefault(r["cftc_contract_market_code"], []).append(r)

    blocks, latest = [], None
    for code, name in COT_MARKETS.items():
        h = history.get(code)
        if not h:
            continue
        h.sort(key=lambda r: r["report_date_as_yyyy_mm_dd"], reverse=True)
        nets = [num(r.get("noncomm_positions_long_all")) - num(r.get("noncomm_positions_short_all")) for r in h[:52]]
        r = h[0]
        latest = latest or r["report_date_as_yyyy_mm_dd"][:10]
        net = nets[0]
        change = num(r.get("change_in_noncomm_long_all")) - num(r.get("change_in_noncomm_short_all"))
        oi = num(r.get("open_interest_all")) or 1
        lo, hi = min(nets), max(nets)
        idx = round((net - lo) / (hi - lo) * 100) if hi != lo else 50
        trend4 = net - nets[4] if len(nets) > 4 else 0
        bias = "🟢 شراء" if net > 0 else "🔴 بيع"
        arr = "⬆️" if change > 0 else ("⬇️" if change < 0 else "➖")
        lines = [
            f"<b>{name}</b>",
            f"   الاتجاه: {bias} | الصافي: <b>{fmt(net)}</b> ({net / oi:+.1%} من العقود المفتوحة)",
            f"   هالأسبوع: {arr} {fmt(change)} | آخر 4 أسابيع: {fmt(trend4)}",
            f"   مؤشر COT (سنة): <b>{idx}/100</b> {bar(idx)}",
        ]
        if len(nets) > 1 and (net > 0) != (nets[1] > 0):
            lines.append("   🚨 <b>انقلاب!</b> المؤسسات غيّرت اتجاهها هالأسبوع")
        if idx >= 85:
            lines.append("   ⚠️ صافي المراكز قريب من أعلى مستوى له بالسنة (تشبع شراء محتمل)")
        elif idx <= 15:
            lines.append("   ⚠️ صافي المراكز قريب من أدنى مستوى له بالسنة (تشبع بيع محتمل)")
        blocks.append("\n".join(lines))

    d = dt.date.fromisoformat(latest)
    return (
        f"📊 <b>تقرير COT</b>\n<i>مراكز المضاربين الكبار — بيانات الثلاثاء {d:%d/%m/%Y} • المصدر: CFTC</i>\n\n"
        + "\n\n".join(blocks)
        + "\n\n💡 مؤشر COT فوق 80 = المؤسسات مشترية بقوة، تحت 20 = بايعة بقوة. "
          "عند الأطراف احتمال الانعكاس أعلى. COT يعطيك الاتجاه الكبير، مو توقيت دخول."
    )


def cot():
    send(cot_text())


# =====================================================================
# weekly: ملخص الأسبوع (السبت)
# =====================================================================
def weekly_line(series, label, unit="%", dec=2, lookback=5):
    o = obs(series, lookback + 2)
    cur, prev = o[0][1], o[min(lookback, len(o) - 1)][1]
    diff = cur - prev
    return f"• {label}: <b>{cur:.{dec}f}{unit}</b> ({arrow(cur, prev)} {diff:+.{dec}f} بالأسبوع)"


def weekly():
    state = load_state()
    now = now_kw()
    week_start = (now - dt.timedelta(days=7)).isoformat()
    sections = [f"🗞️ <b>ملخص الأسبوع — {now:%d/%m/%Y}</b>\n<i>The SWING ARROW • مصادر رسمية فقط</i>"]

    # 1) نتايج الأسبوع
    log = [x for x in state.get("week_log", []) if x["t"] >= week_start]
    if log:
        sections.append("📅 <b>اللي صار هالأسبوع</b>\n\n" + "\n\n".join(x["text"] if x["text"].startswith(("🔥", "🔴"))
                                                                    else esc(x["text"]) for x in log))
    else:
        sections.append("📅 <b>اللي صار هالأسبوع</b>\n• ما نزلت أخبار أمريكية قوية هالأسبوع.")

    # 2) الفائدة والعوائد والدولار والنفط
    rates = ["🏦 <b>الفائدة والأسواق</b>"]
    try:
        lo, hi = obs("DFEDTARL", 1)[0][1], obs("DFEDTARU", 1)[0][1]
        rates.append(f"• فائدة الفيدرالي: <b>{lo:.2f}% – {hi:.2f}%</b>")
    except Exception as ex:
        rates.append(f"• تعذر جلب الفائدة ({esc(ex)})")
    for series, label, unit, dec, lb in [
        ("DGS10", "عائد السندات الأمريكية 10 سنوات", "%", 2, 5),
        ("DFII10", "العائد الحقيقي 10 سنوات (يأثر على الذهب)", "%", 2, 5),
        ("DTWEXBGS", "مؤشر الدولار الواسع (الفيدرالي)", "", 2, 1),
        ("DCOILWTICO", "سعر نفط WTI ($)", "", 2, 5),
    ]:
        try:
            rates.append(weekly_line(series, label, unit, dec, lb))
        except Exception as ex:
            rates.append(f"• تعذر جلب {label} ({esc(ex)})")
    rates.append("<i>المصدر: FRED / الاحتياطي الفيدرالي، وزارة الخزانة، إدارة معلومات الطاقة</i>")
    sections.append("\n".join(rates))

    # 3) COT
    try:
        sections.append(cot_text())
    except Exception as ex:
        sections.append(f"📊 تعذر جلب تقرير COT ({esc(ex)})")

    # 4) الأسبوع الجاي
    try:
        nxt = [e for e in calendar(state) if now < e["t"] <= now + dt.timedelta(days=8)]
        if nxt:
            sections.append("🗓️ <b>أخبار الأسبوع الجاي القوية</b> <i>(بتوقيت الكويت)</i>\n\n"
                            + "\n".join(event_line(e, with_day=True) for e in nxt))
        else:
            sections.append("🗓️ <b>الأسبوع الجاي</b>\n• ما فيه أخبار أمريكية قوية مجدولة.")
    except Exception as ex:
        sections.append(f"🗓️ تعذر جلب مواعيد الأسبوع الجاي ({esc(ex)})")

    save_state(state)
    # كل قسم برسالة عشان تكون مرتبة
    send(sections[0] + "\n\n" + sections[1])
    for s in sections[2:]:
        send(s)


# =====================================================================
# إعداد وتجربة
# =====================================================================
def getid():
    data = json.loads(http_get(f"https://api.telegram.org/bot{TOKEN}/getUpdates"))
    found = False
    for u in data.get("result", []):
        msg = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
        chat = msg.get("chat", {})
        if chat:
            found = True
            print(f"chat_id={chat.get('id')}  type={chat.get('type')}  title={chat.get('title')}  "
                  f"thread_id={msg.get('message_thread_id', '-')}")
    if not found:
        print("ما لقيت رسائل. أرسل /start في القروب (وعلى الخاص للبوت) وبعدين شغّل getid مرة ثانية.")


def test():
    send("✅ <b>بوت أخبار The SWING ARROW شغّال</b>\n\n"
         "بيوصلكم هنا تلقائياً من مصادر رسمية فقط:\n"
         "• 📰 الصبح: أخبار اليوم القوية\n"
         "• ⏰ تنبيه قبل كل خبر قوي\n"
         "• 🔥 نتيجة CPI و NFP و PCE وغيرها أول ما تنزل\n"
         "• 🏦 قرارات وبيانات الفيدرالي\n"
         "• 🗞️ السبت: ملخص الأسبوع كامل مع COT للذهب والفضة والنفط واليورو")


MODES = {"watch": watch, "daily": daily, "weekly": weekly, "cot": cot, "getid": getid, "test": test}

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "test"
    try:
        MODES[mode]()
    except Exception:
        err = traceback.format_exc()
        print(err)
        if ADMIN_CHAT_ID and mode in ("daily", "weekly"):
            send(f"⚠️ <b>تعذر إرسال {mode}</b>\n\n<code>{esc(err[-1500:])}</code>", chat_id=ADMIN_CHAT_ID, thread=False)
        sys.exit(1)
