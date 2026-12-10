"""Автоответ на кодовое слово в Threads (RU): GitHub Actions каждые 10 минут.
Читает ответы к нашим постам за последние 3 дня; если в ответе есть кодовое слово из keywords.json,
публикует ответ под этим комментарием с текстом слова (ссылка на Telegram). Одному человеку на одно слово отвечаем один раз.
Нужен маркер Threads с правами threads_read_replies и threads_manage_replies (секреты TH_RU_ID, TH_RU_TOKEN).
Слова без ссылки (link пустой) пропускаются. Проверка без ответов: python3 autoreply.py --dry
"""
import json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
TH = "https://graph.threads.net/v1.0"
DRY = "--dry" in sys.argv
DAYS = 3


def call(method, url, params):
    data = urllib.parse.urlencode(params)
    req = urllib.request.Request(url + "?" + data) if method == "GET" else \
        urllib.request.Request(url, data=data.encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{e.code} {e.read().decode()[:300]}")


def norm(s):
    return re.sub(r"[^\wа-яё]+", " ", (s or "").lower().replace("ё", "е"))


def main():
    cfg = json.loads((ROOT / "keywords.json").read_text())
    acc = cfg.get("account", "th_ru").upper()
    uid, tok = os.environ.get(f"{acc}_ID"), os.environ.get(f"{acc}_TOKEN")
    if not (uid and tok):
        print("autoreply: нет ключей Threads, пропуск"); return
    words = {norm(w).strip(): v for w, v in cfg["words"].items() if v.get("link")}
    if not words:
        print("autoreply: нет слов со ссылкой, пропуск"); return
    sp = ROOT / "autoreply_state.json"
    state = json.loads(sp.read_text()) if sp.exists() else {"done": {}}
    me = call("GET", f"{TH}/me", {"fields": "username", "access_token": tok}).get("username")
    since = int((datetime.now(timezone.utc) - timedelta(days=DAYS)).timestamp())
    posts = call("GET", f"{TH}/{uid}/threads", {"fields": "id,timestamp", "since": since, "limit": 50, "access_token": tok}).get("data", [])
    sent = 0
    for p in posts:
        reps = call("GET", f"{TH}/{p['id']}/replies", {"fields": "id,text,username", "limit": 100, "access_token": tok}).get("data", [])
        for r in reps:
            user = r.get("username") or "?"
            if user == me:
                continue
            text = " " + norm(r.get("text")) + " "
            for w, v in words.items():
                key = f"{user}|{w}"
                if f" {w} " not in text or key in state["done"] or r["id"] in state["done"].values():
                    continue
                msg = v["reply"].replace("{link}", v["link"])
                print(f"→ @{user} «{w}» под постом {p['id']}")
                if not DRY:
                    try:
                        cid = call("POST", f"{TH}/me/threads", {"media_type": "TEXT", "text": msg, "reply_to_id": r["id"], "access_token": tok})["id"]
                        time.sleep(5)
                        call("POST", f"{TH}/me/threads_publish", {"creation_id": cid, "access_token": tok})
                        state["done"][key] = r["id"]
                        sent += 1
                    except Exception as e:
                        print(f"  ОШИБКА: {e}")
                break
    if sent:
        sp.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    print(f"autoreply: постов {len(posts)}, отправлено {sent}")


if __name__ == "__main__":
    main()
