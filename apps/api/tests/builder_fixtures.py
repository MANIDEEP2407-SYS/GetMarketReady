"""A stand-in model for the Application Builder, and the small app it 'writes'."""

import dataclasses
import json

from conftest import FakeProvider

PROMPT = "A shared notes board: people add short notes and see everyone's notes."

PLAN = {
    "summary": "A one-page notes board served by Express, with a JSON API.",
    "features": [
        {"name": "Add a note", "description": "A person types a note and adds it to the board."},
        {"name": "See notes", "description": "Everyone sees every note, newest first."},
    ],
    "files": [
        {"path": "package.json", "purpose": "Dependencies and the start script"},
        {"path": "server.js", "purpose": "The Express server and API"},
        {"path": "public/index.html", "purpose": "The page"},
        {"path": "README.md", "purpose": "How to run it"},
    ],
    "run": "npm install && npm start",
}

SERVER = """const express = require("express");
const cors = require("cors");
const app = express();
app.use(cors({ origin: true, credentials: true }));
app.use(express.static("public"));
const notes = [];
app.get("/api/notes", (req, res) => res.json(notes));
app.post("/api/notes", express.json(), (req, res) => {
  notes.unshift(String(req.body.text).slice(0, 280));
  res.status(201).end();
});
app.listen(process.env.PORT || 3000);
"""

FILES = {
    "package.json": json.dumps(
        {
            "name": "notes-board",
            "scripts": {"start": "node server.js"},
            "dependencies": {"express": "4.21.2", "cors": "2.8.5"},
        },
        indent=2,
    ),
    "server.js": SERVER,
    "public/index.html": "<!doctype html><title>Notes</title><ul id=notes></ul>",
    "README.md": "# Notes board\n\nRun `npm install && npm start`.\n",
}


def generation(files=None, summary="Wrote the notes board.", delete=()):
    files = FILES if files is None else files
    return {
        "summary": summary,
        "files": [{"path": p, "content": c} for p, c in files.items()],
        "delete": list(delete),
    }


CHANGE = generation(
    {"public/index.html": "<!doctype html><title>Notes</title><h1>Notes</h1><ul id=notes></ul>"},
    summary="Added a heading.",
)


class BuilderProvider(FakeProvider):
    """Answers each builder step from its instructions; records every request."""

    def __init__(self, plan=PLAN, generate=None, change=CHANGE):
        super().__init__("{}")
        self.replies = {
            "Plan the application": plan,
            "Write every file": generation() if generate is None else generate,
            "Change the application's files": change,
        }

    def send(self, **request):
        reply = super().send(**request)
        for opening, answer in self.replies.items():
            if request["user"].startswith(opening):
                return dataclasses.replace(reply, text=json.dumps(answer))
        raise AssertionError("unexpected request")


def built_project(user, run_builder, provider=None):
    """A project with an approved plan and its first version. Returns its id."""
    provider = provider or BuilderProvider()
    project = user.post("/builder/projects", json={"name": "Notes", "prompt": PROMPT}).json()
    run_builder(project["id"], provider=provider)
    assert user.post(f"/builder/projects/{project['id']}/approve").status_code == 200
    run_builder(project["id"], provider=provider)
    return project["id"]
