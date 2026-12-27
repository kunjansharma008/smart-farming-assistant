"""Local, explainable NLP for article ranking, story grouping and summaries."""
import math
import re
from collections import Counter, defaultdict
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import engine, utc_now
from app.models import Article, Story
from app.collectors.pipeline import INDIA, AGRI, TOPICS

VERSION = "1.0"
MIN_RELEVANCE = 55
STOP = set("""a an the and or of to in on for from by at as with is are was were be been
has have had will would could may amid over into after says said its their this that
it new more than about india indian agriculture agricultural farming farmers farmer
news govt government report reports""".split())
NOISE = re.compile(r"\b(farmhouse\w*|farm house|celebrity|bollywood|real estate|cricket|horoscope)\b", re.I)
SPECIFIC = re.compile(r"\b(wheat|rice|paddy|sowing|millet\w*|cotton|pulse\w*|oilseed\w*|"
                      r"mandi|msp|irrigation|fertili[sz]er\w*|monsoon|pm.kisan|pmfby|"
                      r"crop insurance|soil health|procurement|dairy)\b", re.I)


def tokens(text):
    words = re.findall(r"[\w]+", (text or "").casefold(), flags=re.UNICODE)
    result = []
    for word in words:
        if len(word) < 3 or word in STOP or word.isdigit():
            continue
        # Conservative plural normalization keeps names and crop terms distinct.
        if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
            word = word[:-1]
        result.append(word)
    return result


def relevance(title, excerpt):
    body = excerpt or ""
    full = title + " " + body
    reasons = []
    score = 0
    if INDIA.search(title):
        score += 30
        reasons.append("India in headline")
    elif INDIA.search(body):
        score += 18
        reasons.append("India in feed excerpt")
    if AGRI.search(title):
        score += 30
        reasons.append("Agriculture in headline")
    elif AGRI.search(body):
        score += 16
        reasons.append("Agriculture in feed excerpt")
    if SPECIFIC.search(full):
        score += 15
        reasons.append("Specific farming topic")
    if any(re.search(p, full, re.I) for p in TOPICS.values()):
        score += 10
        reasons.append("Relevant topic signal")
    if INDIA.search(title) and AGRI.search(title):
        score += 15
        reasons.append("Both signals in headline")
    if NOISE.search(title):
        score -= 30
        reasons.append("Unrelated headline signal")
    score = max(0, min(100, score))
    return score, "; ".join(reasons) or "No strong farming signals"


def cosine(a, b):
    if not a or not b:
        return 0.0
    numerator = sum(v * b.get(k, 0) for k, v in a.items())
    denominator = math.sqrt(sum(v*v for v in a.values()) * sum(v*v for v in b.values()))
    return numerator / denominator if denominator else 0.0


def tfidf(texts):
    counts = [Counter(tokens(text)) for text in texts]
    frequencies = Counter(term for count in counts for term in count)
    n = len(counts)
    return [{term: (1 + math.log(freq)) * (1 + math.log((n + 1) / (frequencies[term] + 1)))
             for term, freq in count.items()} for count in counts]


def story_similarity(a, b, va, vb):
    if not a.published_at or not b.published_at or abs(a.published_at - b.published_at) > timedelta(hours=48):
        return 0
    shared = set(va) & set(vb)
    if len(shared) < 3:
        return 0
    union = set(va) | set(vb)
    jaccard = len(shared) / len(union)
    return round(100 * (0.75 * cosine(va, vb) + 0.25 * jaccard))


def summarize(title, excerpt, max_words=25):
    """TextRank over publisher-provided feed excerpts, with a short output limit."""
    text = " ".join((excerpt or "").split())
    if not text:
        return None, "unavailable"
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z₹])", text) if s.strip()]
    # Limit graph size for predictable local processing.
    sentences = sentences[:16]
    if not sentences:
        return None, "unavailable"
    vectors = tfidf(sentences)
    n = len(sentences)
    edges = [[0.0 if i == j else cosine(vectors[i], vectors[j]) for j in range(n)] for i in range(n)]
    totals = [sum(row) for row in edges]
    ranks = [1.0 / n] * n
    for _ in range(25):
        dangling = sum(ranks[i] for i in range(n) if not totals[i]) / n
        ranks = [0.15 / n + 0.85 * (dangling + sum(
            ranks[j] * edges[j][i] / totals[j] for j in range(n) if totals[j])) for i in range(n)]
    title_words = Counter(tokens(title))
    # Prefer a salient sentence that also relates to the headline.
    order = sorted(range(n), key=lambda i: (ranks[i] + 0.15 * cosine(Counter(tokens(sentences[i])), title_words), -i), reverse=True)
    selected = sentences[order[0]].split()
    if len(selected) > max_words:
        return " ".join(selected[:max_words]).rstrip(" ,;:") + "…", "feed_excerpt"
    return " ".join(selected), "feed_excerpt"


def process_articles(db_engine=engine):
    with Session(db_engine) as session:
        articles = list(session.scalars(select(Article).order_by(Article.published_at, Article.id)))
        vectors = tfidf([a.title for a in articles])
        stories = {s.story_key: s for s in session.scalars(select(Story))}
        # Index anchor headlines by shared terms to avoid comparing unrelated stories.
        anchors = []
        term_anchors = defaultdict(set)
        result = dict(processed=0, high=0, medium=0, low=0, grouped_articles=0,
                      summaries=0, unavailable_summaries=0)
        stamp = utc_now()
        for index, article in enumerate(articles):
            score, reason = relevance(article.title, (article.analysis_excerpt or article.summary or "")
                                      + " " + (article.relevance_context or ""))
            article.relevance_score = score
            article.relevance_reason = reason
            article.ai_summary, article.summary_basis = summarize(
                article.title, article.analysis_excerpt or article.summary)
            article.summary_method = "textrank-extractive-v1" if article.ai_summary else None
            article.processed_at = stamp
            article.processing_version = VERSION
            result["processed"] += 1
            result["high" if score >= 75 else "medium" if score >= MIN_RELEVANCE else "low"] += 1
            result["summaries" if article.ai_summary else "unavailable_summaries"] += 1
            possible = set().union(*(term_anchors[t] for t in vectors[index])) if vectors[index] else set()
            matches = [(story_similarity(article, anchors[j][0], vectors[index], anchors[j][1]), j)
                       for j in sorted(possible)]
            best_score, best_index = max(matches, default=(0, -1))
            if best_score >= 62:
                article.story_id = anchors[best_index][2]
                article.story_match_score = best_score
                result["grouped_articles"] += 1
            else:
                key = article.canonical_url_hash
                story = stories.get(key)
                if story is None:
                    story = Story(story_key=key, title=article.title)
                    session.add(story)
                    session.flush()
                    stories[key] = story
                article.story_id = story.id
                article.story_match_score = None
                anchor_index = len(anchors)
                anchors.append((article, vectors[index], story.id))
                for term in vectors[index]:
                    term_anchors[term].add(anchor_index)
        session.commit()
        return result


if __name__ == "__main__":
    import json
    print(json.dumps(process_articles(), indent=2))
