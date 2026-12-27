"""Check the current database's original article links without storing page content."""
from sqlalchemy import select
from sqlalchemy.orm import Session
import httpx
from app.database import engine
from app.models import Article

with Session(engine) as session:
    links = list(session.scalars(select(Article.original_url)))
with httpx.Client(timeout=20, follow_redirects=True,
                  headers={"User-Agent": "Mozilla/5.0 SmartFarmingAssistant/1.0"}) as client:
    for link in links:
        try:
            with client.stream("GET", link) as response:
                print(response.status_code, link)
        except httpx.HTTPError as exc:
            print("Unavailable", link, str(exc))
