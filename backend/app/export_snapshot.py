"""Export public dashboard data for GitHub Pages."""
import argparse
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import ROOT
from app.database import utc_now
from app.main import app
from app.scheduler import run_due


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--collect", action="store_true")
    args = parser.parse_args()
    if args.collect:
        result = run_due()
        print(json.dumps(result))
        if result.get("status") not in {"created", "already_created", "not_due"}:
            raise SystemExit("Collection did not complete")
    client = TestClient(app)

    def get(path):
        response = client.get("/api/v1/" + path)
        response.raise_for_status()
        return response.json()

    articles = get("articles?limit=100")
    if not articles["items"]:
        raise SystemExit("No qualifying recent articles; keeping the previous deployment")
    stories = {}
    for article in articles["items"]:
        story_id = article.get("story_id")
        if story_id is not None and str(story_id) not in stories:
            stories[str(story_id)] = get(f"stories/{story_id}")
    snapshot = {
        "generated_at": utc_now().isoformat(),
        "health": get("health"),
        "sources": get("sources"),
        "articles": articles,
        "notifications": get("notifications"),
        "status": get("scheduler/status"),
        "stories": stories,
    }
    destination = ROOT / "frontend" / "public" / "snapshot.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    print(f"Exported {len(articles['items'])} articles to {destination}")


if __name__ == "__main__":
    main()
