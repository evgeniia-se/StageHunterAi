"""Synthetic source fixtures using the same adapters as real collection."""
import httpx

from app.collectors.ashby import Ashby
from app.collectors.base import JsonClient, Source
from app.collectors.greenhouse import Greenhouse
from app.collectors.lever import Lever
from app.config import Board


def mock_response(request: httpx.Request) -> httpx.Response:
    if request.url.host == "boards-api.greenhouse.io":
        return httpx.Response(200, json={
            "meta": {"total": 3},
            "jobs": [
                {"id": 101, "title": "Stage — Data Analyst", "location": {"name": "Paris, France"},
                 "content": "&lt;p&gt;Python et SQL pour un projet fictif d'inclusion numérique.&lt;/p&gt;",
                 "absolute_url": "https://example.invalid/demo/data-101", "updated_at": "2026-01-02T09:00:00Z"},
                {"id": 102, "title": "Backend Developer CDI", "location": {"name": "Paris"},
                 "content": "<p>Permanent role.</p>", "absolute_url": "https://example.invalid/demo/backend-102"},
                {"id": 103, "title": "Software Engineer Intern", "location": {"name": "London"},
                 "content": "<p>Internship outside France.</p>", "absolute_url": "https://example.invalid/demo/london-103"},
            ],
        })
    if request.url.host == "api.lever.co":
        return httpx.Response(200, json=[
            {"id": "demo-201", "text": "Stage — AI Automation",
             "categories": {"location": "Ivry-sur-Seine", "commitment": "Internship"},
             "descriptionPlain": "Automatisation de processus dans une association fictive.",
             "hostedUrl": "https://example.invalid/demo/ai-201"},
            {"id": "demo-202", "text": "Stage — Business Analyst",
             "categories": {"location": "", "commitment": "Internship"},
             "descriptionPlain": "Localisation à confirmer.",
             "hostedUrl": "https://example.invalid/demo/ba-202"},
        ])
    if request.url.host == "api.ashbyhq.com":
        return httpx.Response(200, json={"apiVersion": "1", "jobs": [
            {"title": "AI Engineer Intern", "location": "Paris", "isListed": True,
             "employmentType": "Intern", "descriptionPlain": "Fictional healthcare research project.",
             "jobUrl": "https://jobs.ashbyhq.com/demo-ashby/11111111-1111-4111-8111-111111111111"},
            {"title": "Alternance Data Analyst", "location": "Paris", "isListed": True,
             "employmentType": "Intern", "descriptionPlain": "Fictional apprenticeship, not an internship.",
             "jobUrl": "https://jobs.ashbyhq.com/demo-ashby/22222222-2222-4222-8222-222222222222"},
            {"title": "Hidden fictional job", "isListed": False},
        ]})
    return httpx.Response(404)


def demo_sources(client: httpx.Client) -> list[Source]:
    http = JsonClient(client, sleep=lambda _: None)
    return [
        Greenhouse(Board(provider="greenhouse", slug="demo-gh", company="Example Inclusion Lab [DEMO]"), http),
        Lever(Board(provider="lever", slug="demo-lever", company="Example Association [DEMO]"), http),
        Ashby(Board(provider="ashby", slug="demo-ashby", company="Example Health Lab [DEMO]"), http),
    ]
