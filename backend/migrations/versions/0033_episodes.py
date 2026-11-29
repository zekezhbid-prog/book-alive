"""episodes: a chapter holds episodes, an episode holds scenes in order

Every scene becomes an episode of one scene. A scene broken down into several blocks (0032)
becomes an episode with one scene per block, as the owner decided on 29.11.2026: the first
scene keeps the prompt, the dialogue and the references.

Revision ID: 0033
Revises: 0032
Create Date: 2026-11-30 03:00:00

"""

import json
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: str | Sequence[str] | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _render(block: dict) -> str:
    """One block as text, as `scenes.service.render_subscenes` writes a single block."""
    rows = [block["heading"]] if block.get("heading") else []
    if block.get("action"):
        rows.append(block["action"])
    for line in block.get("lines", []):
        who = ", ".join(p for p in (line.get("who", ""), line.get("how", "")) if p)
        rows.append(f'{who}: "{line["text"]}"' if who else f'"{line["text"]}"')
    if block.get("goal"):
        rows.append(block["goal"])
    return "\n".join(rows)


def _list(value) -> list:
    if isinstance(value, str):
        return json.loads(value or "[]")
    return list(value or [])


def upgrade() -> None:
    op.create_table(
        "episodes",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "project_id",
            sa.String(32),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("chapter_id", sa.String(32), nullable=False),
        sa.Column("title", sa.String(300), nullable=False, server_default=""),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("reference_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_episodes_project_id", "episodes", ["project_id"])
    op.create_index("ix_episodes_chapter_id", "episodes", ["chapter_id"])
    op.add_column(
        "scenes",
        sa.Column(
            "episode_id",
            sa.String(32),
            sa.ForeignKey("episodes.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.add_column("scenes", sa.Column("position", sa.Integer(), nullable=False, server_default="0"))
    op.create_index("ix_scenes_episode_id", "scenes", ["episode_id"])

    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            "SELECT id, project_id, chapter_id, chapter_hash, title, summary, origin, "
            "subscenes, created_at FROM scenes"
        )
    ).mappings()
    for row in list(rows):
        episode = uuid.uuid4().hex
        connection.execute(
            sa.text(
                "INSERT INTO episodes (id, project_id, chapter_id, title, summary, "
                "reference_ids, created_at) VALUES (:id, :project, :chapter, :title, "
                ":summary, '[]', :created)"
            ),
            {
                "id": episode,
                "project": row["project_id"],
                "chapter": row["chapter_id"],
                "title": row["title"],
                "summary": row["summary"],
                "created": row["created_at"],
            },
        )
        connection.execute(
            sa.text("UPDATE scenes SET episode_id = :episode, position = 0 WHERE id = :id"),
            {"episode": episode, "id": row["id"]},
        )
        blocks = _list(row["subscenes"])
        if len(blocks) < 2:
            continue
        for n, block in enumerate(blocks):
            values = {
                "paragraph_from": block["from"],
                "paragraph_to": block["to"],
                "title": (block.get("heading") or f"{row['title']} {n + 1}")[:300],
                "summary": _render(block),
                "subscenes": json.dumps([block], ensure_ascii=False),
                "entity_ids": json.dumps(block.get("entity_ids", []), ensure_ascii=False),
            }
            if n == 0:
                connection.execute(
                    sa.text(
                        "UPDATE scenes SET paragraph_from = :paragraph_from, "
                        "paragraph_to = :paragraph_to, title = :title, summary = :summary, "
                        "subscenes = CAST(:subscenes AS JSON) WHERE id = :id"
                    ),
                    {**{k: v for k, v in values.items() if k != "entity_ids"}, "id": row["id"]},
                )
                continue
            connection.execute(
                sa.text(
                    "INSERT INTO scenes (id, project_id, chapter_id, chapter_hash, "
                    "paragraph_from, paragraph_to, title, summary, vivid, origin, entity_ids, "
                    "prompt, reference_ids, chat, subscenes, created_at, episode_id, position) "
                    "VALUES (:id, :project, :chapter, :hash, :paragraph_from, :paragraph_to, "
                    ":title, :summary, false, :origin, CAST(:entity_ids AS JSON), '', '[]', "
                    "'[]', CAST(:subscenes AS JSON), :created, :episode, :position)"
                ),
                {
                    **values,
                    "id": uuid.uuid4().hex,
                    "project": row["project_id"],
                    "chapter": row["chapter_id"],
                    "hash": row["chapter_hash"],
                    "origin": row["origin"],
                    "created": row["created_at"],
                    "episode": episode,
                    "position": n,
                },
            )


def downgrade() -> None:
    # The scenes made of blocks stay as scenes of their own.
    op.drop_index("ix_scenes_episode_id", "scenes")
    op.drop_column("scenes", "position")
    op.drop_column("scenes", "episode_id")
    op.drop_index("ix_episodes_chapter_id", "episodes")
    op.drop_index("ix_episodes_project_id", "episodes")
    op.drop_table("episodes")
