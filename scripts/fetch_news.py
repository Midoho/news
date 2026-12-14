import json
import os
import re
import time
from calendar import timegm
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse

import feedparser
import requests
from bs4 import BeautifulSoup

# 日本標準時
JST = timezone(timedelta(hours=9))

# 収集するフィード一覧（好きなURLを追加・削除できます）
FEEDS = [
    # --- Bambu Lab・3Dプリンタ ---
    {
        "source": "Bambu Lab 公式ブログ",
        "category": "Bambu Lab / 3Dプリンタ",
        "url": "https://blog.bambulab.com/rss/",
    },
    {
        "source": "Qiita (#BambuLab)",
        "category": "Bambu Lab / 3Dプリンタ",
        "url": "https://qiita.com/tags/BambuLab/feed",
    },
    {
        "source": "Qiita (#3Dプリンタ)",
        "category": "Bambu Lab / 3Dプリンタ",
        "url": "https://qiita.com/tags/3D%E3%83%97%E3%83%AA%E3%83%B3%E3%82%BF/feed",
    },
    {
        "source": "はてブ (Bambu Lab)",
        "category": "Bambu Lab / 3Dプリンタ",
        "url": "https://b.hatena.ne.jp/search/text?q=Bambu+Lab&mode=rss",
    },
    {
        "source": "Reddit (r/BambuLab)",
        "category": "Bambu Lab / 3Dプリンタ",
        "url": "https://www.reddit.com/r/BambuLab/hot/.rss?limit=15",
    },
    # --- 電子工作・ロボット・マイコン ---
    {
        "source": "Qiita AC (電子工作)",
        "category": "電子工作・ロボット",
        "url": "https://qiita.com/advent-calendar/2026/electronic-work/feed",
    },
    {
        "source": "Qiita AC (Arduino)",
        "category": "電子工作・ロボット",
        "url": "https://qiita.com/advent-calendar/2026/arduino/feed",
    },
    {
        "source": "Qiita (#電子工作)",
        "category": "電子工作・ロボット",
        "url": "https://qiita.com/tags/%E9%9B%BB%E5%AD%90%E5%B7%A5%E4%BD%9C/feed",
    },
    {
        "source": "Qiita (#ROS2)",
        "category": "電子工作・ロボット",
        "url": "https://qiita.com/tags/ROS2/feed",
    },
    {
        "source": "Zenn (IoT)",
        "category": "電子工作・ロボット",
        "url": "https://zenn.dev/topics/iot/feed",
    },
    # --- Python・アルゴリズム ---
    {
        "source": "Qiita AC (Python)",
        "category": "Python・開発",
        "url": "https://qiita.com/advent-calendar/2026/python/feed",
    },
    {
        "source": "Zenn (Python)",
        "category": "Python・開発",
        "url": "https://zenn.dev/topics/python/feed",
    },
    # --- セキュリティ・OSS ---
    {
        "source": "Qiita AC (セキュリティ)",
        "category": "セキュリティ・OSS",
        "url": "https://qiita.com/advent-calendar/2026/security/feed",
    },
    {
        "source": "Qiita AC (セキュリティニュース)",
        "category": "セキュリティ・OSS",
        "url": "https://qiita.com/advent-calendar/2026/todays_securitynews/feed",
    },
    {
        "source": "Zenn (Security)",
        "category": "セキュリティ・OSS",
        "url": "https://zenn.dev/topics/security/feed",
    },
]

# 自動抽出してバッジ表示したい注目キーワード
TRACKED_KEYWORDS = [
    "Bambu Lab", "Bambu", "AMS", "PLA", "ABS", "3Dプリンタ", "Fusion",
    "Arduino", "ESP32", "ROS", "ROS2", "マイコン", "電子工作", "ロボット",
    "Python", "Docker", "Linux", "セキュリティ", "脆弱性", "LLM", "AI",
]

HEADERS = {
    "User-Agent": "PersonalTechDashboardBot/1.0 (+https://github.com)"
}
MAX_ITEMS_PER_FEED = 15
MAX_TOTAL_ITEMS = 150
DAYS_LIMIT = 45  # 直近45日以内の記事に絞る


def clean_summary(raw_html: str, max_len: int = 140) -> str:
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text)
    if len(text) > max_len:
        return text[:max_len].rstrip() + "…"
    return text


def parse_published(entry) -> datetime:
    for key in ("published_parsed", "updated_parsed"):
        ts = entry.get(key)
        if ts:
            return datetime.fromtimestamp(timegm(ts), tz=timezone.utc).astimezone(JST)
    return datetime.now(JST)


def extract_keywords(title: str, summary: str, entry) -> list[str]:
    found = []
    haystack = f"{title} {summary}".lower()
    for kw in TRACKED_KEYWORDS:
        if kw.lower() in haystack and kw not in found:
            found.append(kw)

    # フィード側のタグも最大3件まで補助的に追加
    for tag in entry.get("tags", [])[:3]:
        term = (tag.get("term") or "").strip()
        if term and len(term) <= 20 and term not in found:
            found.append(term)

    return found[:5]


def is_valid_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


def fetch_all():
    articles = []
    seen_urls = set()
    cutoff = datetime.now(JST) - timedelta(days=DAYS_LIMIT)
    errors = []

    for feed_cfg in FEEDS:
        url = feed_cfg["url"]
        print(f"Fetching: {feed_cfg['source']} ({url})")
        try:
            resp = requests.get(url, headers=HEADERS, timeout=15)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)

            count = 0
            for entry in parsed.entries:
                if count >= MAX_ITEMS_PER_FEED:
                    break

                link = (entry.get("link") or "").strip()
                if not is_valid_url(link) or link in seen_urls:
                    continue

                pub_dt = parse_published(entry)
                if pub_dt < cutoff:
                    continue

                title = (entry.get("title") or "無題").strip()
                raw_summary = entry.get("summary") or entry.get("description") or ""
                summary = clean_summary(raw_summary)
                keywords = extract_keywords(title, summary, entry)

                seen_urls.add(link)
                articles.append({
                    "id": link,
                    "title": title,
                    "url": link,
                    "source": feed_cfg["source"],
                    "category": feed_cfg["category"],
                    "published_at": pub_dt.isoformat(),
                    "published_date": pub_dt.strftime("%Y-%m-%d"),
                    "summary": summary,
                    "keywords": keywords,
                })
                count += 1

            print(f"  -> {count}件取得")
        except Exception as e:
            msg = f"{feed_cfg['source']}: {e}"
            print(f"  [WARN] スキップ: {msg}")
            errors.append(msg)

        time.sleep(0.8)  # サーバー負荷を避けるための待機

    # 新しい順にソートして上限件数に丸める
    articles.sort(key=lambda x: x["published_at"], reverse=True)
    articles = articles[:MAX_TOTAL_ITEMS]

    os.makedirs("data", exist_ok=True)
    output = {
        "updated_at": datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
        "total_count": len(articles),
        "errors": errors,
        "articles": articles,
    }

    output_path = os.path.join("data", "articles.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Done! 合計 {len(articles)} 件を {output_path} に保存しました。")


if __name__ == "__main__":
    fetch_all()
