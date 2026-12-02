"""IG Reels + Threads RU на 05–13.12.2026 в schedule.json (формат Выкладка/<дата>/Подписи.txt на уровне дня).
python3 build_manifest_dec.py [--dry]
- Reels: Выкладка/<дата>/Instagram/«ЧЧ.ММ …mp4»; подпись = блок Подписи.txt дня, заголовок которого содержит «ЧЧ:ММ Instagram»
  (для 01.00: заголовок начинается с «01:00»). Истории 01.00 выходят на следующий день в 01:00; OVERRIDE меняет время.
- Служебные строки («Отвечать на комментарии…») из подписи убираются.
- Threads: 04 Threads/_посты_05-18.12.json (date, time, text, image), только 05–13.12.
"""
import json, re, sys
from datetime import date, timedelta
from pathlib import Path

from build_manifest_days import faststart, jpeg, sid

ROOT = Path(__file__).parent
PROMO = ROOT.parent
TAG = "05-13.12"
D0, D1 = "2026-12-05", "2026-12-13"
OVERRIDE = {("2026-12-13", "01.00"): "2026-12-13T23:59"}  # 목욕탕: по просьбе пользователя 03.12
HEAD = re.compile(r"^\d{2}:\d{2}\s.*·\s.+$")
SERVICE = ("Отвечать на комментарии",)


def blocks(txt):
    out, cur = [], None
    for line in txt.splitlines():
        if HEAD.match(line.strip()):
            cur = {"title": line.strip(), "lines": []}
            out.append(cur)
        elif cur is not None and not line.strip().startswith(SERVICE):
            cur["lines"].append(line)
    for b in out:
        b["caption"] = "\n".join(b["lines"]).strip()
    return out


def build_ig(bad):
    items = []
    for day in sorted((PROMO / "Выкладка").glob("2026-12-*")):
        if not (day.is_dir() and D0 <= day.name <= D1):
            continue
        bl = blocks((day / "Подписи.txt").read_text(encoding="utf-8"))
        for v in sorted((day / "Instagram").glob("[0-9][0-9].[0-9][0-9] *.mp4")):
            hm = v.name[:5]
            key = "01:00" if hm == "01.00" else f"{hm.replace('.', ':')} Instagram"
            m = [b for b in bl if (b["title"].startswith(key) if hm == "01.00" else key in b["title"])]
            if len(m) != 1 or not m[0]["caption"]:
                print(f"ОШИБКА {day.name} {v.name}: блоков {len(m)}"); bad.append(v.name); continue
            if (day.name, hm) in OVERRIDE:
                t = OVERRIDE[(day.name, hm)]
            elif hm == "01.00":
                t = f"{date.fromisoformat(day.name) + timedelta(days=1)}T01:00"
            else:
                t = f"{day.name}T{hm.replace('.', ':')}"
            name = v.stem[6:]
            iid = f"d{day.name}-ig_ru-{hm.replace('.', '')}-{sid(name)}"
            rel = f"media/{TAG}/{iid}"
            if "--dry" not in sys.argv:
                faststart(v, ROOT / rel / "video.mp4")
            it = {"id": iid, "account": "ig_ru", "type": "reel", "time": t, "title": name,
                  "caption": m[0]["caption"], "media": [f"{rel}/video.mp4"]}
            cov = day / "Instagram" / f"{hm} Обложка {name}.png"
            if cov.exists():
                if "--dry" not in sys.argv:
                    jpeg(cov, ROOT / rel / "cover.jpg")
                it["cover"] = f"{rel}/cover.jpg"
            items.append(it)
    return items


def build_th():
    out = []
    for i, p in enumerate(json.loads((PROMO / "04 Threads" / "_посты_05-18.12.json").read_text(encoding="utf-8")), 1):
        if not (D0 <= p["date"] <= D1):
            continue
        iid = f"d{p['date']}-th_ru-{p['time'].replace(':', '')}-n{i:02d}"
        it = {"id": iid, "account": "th_ru", "type": "text", "time": f"{p['date']}T{p['time']}", "caption": p["text"]}
        if p.get("image"):
            rel = f"media/{TAG}/{iid}/01.jpg"
            if "--dry" not in sys.argv:
                jpeg(PROMO / p["image"], ROOT / rel)
            it.update(type="image", media=[rel])
        out.append(it)
    return out


def main():
    bad = []
    new = build_ig(bad) + build_th()
    for n in sorted(new, key=lambda x: x["time"]):
        print(f"{n['time']} {n['account']:5} {n['type']:5} {'cover' if n.get('cover') else '     '} "
              f"{(n.get('title') or n['caption'].splitlines()[0])[:45]!r} | {n['caption'][-60:]!r}")
    print(f"\nreels {sum(n['account']=='ig_ru' for n in new)}, threads {sum(n['account']=='th_ru' for n in new)}, ошибок {len(bad)}")
    if bad:
        sys.exit(1)
    if "--dry" in sys.argv:
        return
    sp = ROOT / "schedule.json"
    old = json.loads(sp.read_text(encoding="utf-8"))
    ids = {n["id"] for n in new}
    sched = sorted([o for o in old if o["id"] not in ids] + new, key=lambda x: x["time"])
    sp.write_text(json.dumps(sched, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"в schedule.json всего {len(sched)}")


if __name__ == "__main__":
    main()
