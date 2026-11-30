#!/usr/bin/env python3
"""Writes frontend/tests/fixtures/research_project.json using the REAL evidence engine (nexora.research.evidence.build_report) on fixed sample sources, so the UI test
renders the exact structure the backend produces. (The live web search itself needs internet and is not part of this fixture.)"""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT))
from nexora.research import evidence
sources = [
    {"id": 1, "title": "Annual programme report", "url": "https://example.org/report", "provider": "duckduckgo-html", "retrieved_at": "2026-11-27 10:00:00", "published": "2026-03-01", "snippet": "Programme serves schools.",
     "text": "The programme served 120 schools in 2025. Participation grew every year since launch. Teachers rated the training highly."},
    {"id": 2, "title": "Regional statistics office", "url": "https://stats.example.net/schools", "provider": "duckduckgo-html", "retrieved_at": "2026-11-27 10:00:05", "snippet": "School numbers.",
     "text": "The programme served 95 schools in 2025 according to the regional office. Training quality scores were not published."},
    {"id": 3, "title": "News snippet only", "url": "https://news.example.com/item", "provider": "duckduckgo-html", "retrieved_at": "2026-11-27 10:00:07", "snippet": "A snippet that was never fetched as a full page.", "text": "", "error": "HTTP 403 from the site"},
]
plan = {"provider": "duckduckgo-html", "queries": ["how many schools did the programme serve", "programme schools 2025"]}
synthesis = "The programme served 120 schools in 2025. Teachers rated the training highly. The programme won a national prize. Venus has a thick atmosphere of carbon dioxide."
report = evidence.build_report("How many schools did the programme serve?", plan, sources, synthesis)
project = {"id": 1, "question": "How many schools did the programme serve?", "status": "completed", "error": None, "report": report, "created": "2026-11-27 10:00:00", "updated": "2026-11-27 10:00:10"}
out = ROOT / "frontend" / "tests" / "fixtures" / "research_project.json"; out.parent.mkdir(parents=True, exist_ok=True); out.write_text(json.dumps(project, indent=1)); print("wrote", out)
labels = [f["label"] for f in report["findings"]]; print("finding labels:", labels, "| conflicts:", len(report["conflicts"]))
assert "direct_evidence" in labels and "unsupported" in labels and report["conflicts"], "fixture must exercise evidence, unsupported and conflict rendering"
