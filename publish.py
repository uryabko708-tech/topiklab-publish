"""Публикация TOPIKLAB в Instagram и Threads через официальные API Meta.
Запускается GitHub Actions каждые 10 минут: публикует пункты schedule.json, чьё время наступило
(не старше 3 часов), и записывает результат в state.json.

Аккаунты (ключ "account"): ig_ru, ig_en, th_ru, th_en, fb_vi (страница Facebook, маркер страницы EAA…). Для каждого в секретах репозитория:
  <ACCOUNT>_ID и <ACCOUNT>_TOKEN, например IG_RU_ID, IG_RU_TOKEN.
Переменная MEDIA_BASE: адрес GitHub Pages, где лежит папка media (например https://user.github.io/topiklab-publish).
Типы: reel (видео), carousel (2–10 картинок JPEG), text (Threads), image (одна картинка).
Локальная проверка без публикации: python3 publish.py --dry
"""
import json, os, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
KST = timezone(timedelta(hours=9))
IG = "https://graph.instagram.com/v23.0"
TH = "https://graph.threads.net/v1.0"
FB = "https://graph.facebook.com/v23.0"
DRY = "--dry" in sys.argv
WINDOW = timedelta(hours=8)  # GitHub cron бывает раз в 3–7 ч; Мак-триггер (launchd) даёт точное время, когда Мак не спит


def call(method, url, params):
    data = urllib.parse.urlencode(params).encode()
    if method == "GET":
        req = urllib.request.Request(url + "?" + data.decode())
    else:
        req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{e.code} {e.read().decode()[:400]}")


def creds(acc):
    a = acc.upper()
    return os.environ[f"{a}_ID"], os.environ[f"{a}_TOKEN"]


def media_url(path):
    base = os.environ["MEDIA_BASE"].rstrip("/")
    return base + "/" + urllib.parse.quote(path)


def ig_base(tok):
    """IGAA… (вход через Instagram) → graph.instagram.com; EAA… (системный пользователь) → graph.facebook.com."""
    return "https://graph.facebook.com/v23.0" if tok.startswith("EAA") else IG


def ig_wait(cid, tok, limit=600):
    t0 = time.time()
    while time.time() - t0 < limit:
        s = call("GET", f"{ig_base(tok)}/{cid}", {"fields": "status_code,status", "access_token": tok})
        if s.get("status_code") == "FINISHED":
            return
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"контейнер {cid}: {s}")
        time.sleep(10)
    raise RuntimeError(f"контейнер {cid}: не дождались обработки")


def post_ig(item):
    uid, tok = creds(item["account"])
    cap = item.get("caption", "")
    IGB = ig_base(tok)
    if item["type"] == "reel":
        p = {"media_type": "REELS", "video_url": media_url(item["media"][0]), "caption": cap,
             "share_to_feed": "true", "access_token": tok}
        if item.get("cover"):
            p["cover_url"] = media_url(item["cover"])
        cid = call("POST", f"{IGB}/{uid}/media", p)["id"]
        ig_wait(cid, tok)
    elif item["type"] == "carousel":
        kids = []
        for m in item["media"][:10]:
            k = call("POST", f"{IGB}/{uid}/media", {"image_url": media_url(m), "is_carousel_item": "true", "access_token": tok})["id"]
            kids.append(k)
        for k in kids:
            ig_wait(k, tok, 180)
        cid = call("POST", f"{IGB}/{uid}/media", {"media_type": "CAROUSEL", "children": ",".join(kids), "caption": cap, "access_token": tok})["id"]
        ig_wait(cid, tok, 180)
    elif item["type"] == "image":
        cid = call("POST", f"{IGB}/{uid}/media", {"image_url": media_url(item["media"][0]), "caption": cap, "access_token": tok})["id"]
        ig_wait(cid, tok, 180)
    else:
        raise RuntimeError(f"тип {item['type']} не поддерживается в Instagram")
    return call("POST", f"{IGB}/{uid}/media_publish", {"creation_id": cid, "access_token": tok})["id"]


def post_th(item):
    uid, tok = creds(item["account"])
    p = {"media_type": "TEXT", "text": item.get("caption", ""), "access_token": tok}
    if item["type"] == "reel":
        p.update(media_type="VIDEO", video_url=media_url(item["media"][0]))
    elif item["type"] == "image":
        p.update(media_type="IMAGE", image_url=media_url(item["media"][0]))
    if item.get("topic"):
        p["topic_tag"] = item["topic"]
    try:
        cid = call("POST", f"{TH}/{uid}/threads", p)["id"]
    except RuntimeError as e:
        if "topic_tag" not in p:
            raise
        print(f"  тема не принята ({e}), публикую без темы")
        p.pop("topic_tag")
        cid = call("POST", f"{TH}/{uid}/threads", p)["id"]
    time.sleep(30 if item["type"] != "text" else 8)  # Meta советует подождать обработку; текст без паузы давал «Media Not Found» (10.12, 12.12)
    for k in range(4):
        try:
            return call("POST", f"{TH}/{uid}/threads_publish", {"creation_id": cid, "access_token": tok})["id"]
        except RuntimeError as e:
            if "4279009" not in str(e) or k == 3:
                raise
            time.sleep(15)


def fb_upload(vid, tok, url):
    """Reels: загрузка по ссылке на rupload.facebook.com (файл берётся с GitHub Pages)."""
    req = urllib.request.Request(f"https://rupload.facebook.com/video-upload/v23.0/{vid}", data=b"", method="POST",
                                 headers={"Authorization": f"OAuth {tok}", "file_url": url})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"upload {e.code} {e.read().decode()[:400]}")


def post_fb(item):
    pid, tok = creds(item["account"])
    cap = item.get("caption", "")
    if item["type"] == "reel":
        vid = call("POST", f"{FB}/{pid}/video_reels", {"upload_phase": "start", "access_token": tok})["video_id"]
        up = fb_upload(vid, tok, media_url(item["media"][0]))
        if not up.get("success"):
            raise RuntimeError(f"upload: {up}")
        for _ in range(30):  # ждём, пока Facebook скачает файл
            st = call("GET", f"{FB}/{vid}", {"fields": "status", "access_token": tok}).get("status", {})
            ph = st.get("uploading_phase", {}).get("status")
            if ph == "complete":
                break
            if ph == "error" or st.get("video_status") == "error":
                raise RuntimeError(f"видео {vid}: {st}")
            time.sleep(10)
        r = call("POST", f"{FB}/{pid}/video_reels", {"upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
                                                     "description": cap, "access_token": tok})
        if not r.get("success"):
            raise RuntimeError(f"finish: {r}")
        return vid
    if item["type"] == "image":
        return call("POST", f"{FB}/{pid}/photos", {"url": media_url(item["media"][0]), "caption": cap, "access_token": tok})["id"]
    if item["type"] == "text":
        return call("POST", f"{FB}/{pid}/feed", {"message": cap, "access_token": tok})["id"]
    raise RuntimeError(f"тип {item['type']} не поддерживается в Facebook")


def check():
    """Проверка ключей без публикации: имя аккаунта и лимит публикаций (нужно право на публикацию)."""
    for acc in ("ig_ru", "ig_en", "th_ru", "th_en", "fb_vi"):
        try:
            uid, tok = creds(acc)
        except KeyError:
            print(f"{acc}: нет ключей"); continue
        try:
            if acc.startswith("fb"):
                u = call("GET", f"{FB}/{uid}", {"fields": "name", "access_token": tok}).get("name")
                lim = call("GET", f"{FB}/{uid}/video_reels", {"limit": 1, "fields": "id", "access_token": tok})
            elif acc.startswith("ig"):
                b = ig_base(tok)
                u = call("GET", f"{b}/{uid}", {"fields": "username", "access_token": tok}).get("username")
                lim = call("GET", f"{b}/{uid}/content_publishing_limit", {"fields": "quota_usage,config", "access_token": tok})
            else:
                u = call("GET", f"{TH}/{uid}", {"fields": "username", "access_token": tok}).get("username")
                lim = call("GET", f"{TH}/{uid}/threads_publishing_limit", {"fields": "quota_usage,config", "access_token": tok})
            print(f"{acc}: OK @{u}, лимит {json.dumps(lim.get('data', lim))[:160]}")
        except Exception as e:
            print(f"{acc}: ОШИБКА {e}")
    m = urllib.request.urlopen(media_url(json.loads((ROOT / "schedule.json").read_text())[0]["media"][0]), timeout=30)
    print("медиа на Pages:", m.status, m.headers.get("Content-Type"))


def main():
    if "--check" in sys.argv:
        return check()
    sched = json.loads((ROOT / "schedule.json").read_text())
    sp = ROOT / "state.json"
    state = json.loads(sp.read_text()) if sp.exists() else {}
    now = datetime.now(timezone.utc)
    changed = False
    for it in sched:
        key = it["id"]
        if state.get(key, {}).get("ok") or it.get("hold"):
            continue  # hold: ролик ещё правится, не публиковать
        at = datetime.fromisoformat(it["time"]).replace(tzinfo=KST)
        if DRY:
            print(f"{at:%d.%m %H:%M} {it['account']:5} {it['type']:8} {key}  media={len(it.get('media', []))}")
            continue
        if at > now or now - at > WINDOW:
            continue
        a = it["account"].upper()
        if not (os.environ.get(f"{a}_ID") and os.environ.get(f"{a}_TOKEN") and os.environ.get("MEDIA_BASE")):
            print(f"пропуск {key}: нет ключей для {a}, жду (попытка не считается)")
            continue
        tries = state.get(key, {}).get("tries", 0)
        if tries >= 3:
            continue
        print(f"→ {key} ({it['account']}, {it['type']}, {at:%d.%m %H:%M} KST)")
        try:
            a0 = it["account"][:2]
            pid = post_ig(it) if a0 == "ig" else post_fb(it) if a0 == "fb" else post_th(it)
            state[key] = {"ok": True, "post_id": pid, "at": now.isoformat()}
            print(f"  опубликовано: {pid}")
        except Exception as e:  # пишем ошибку и пробуем ещё раз при следующем запуске (до 3 раз)
            state[key] = {"ok": False, "tries": tries + 1, "error": str(e)[:500], "at": now.isoformat()}
            print(f"  ОШИБКА: {e}")
        changed = True
    if changed:
        sp.write_text(json.dumps(state, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
