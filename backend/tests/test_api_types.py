"""The client's hand-written types in `frontend/src/api.ts` against the server's OpenAPI
schemas (LOR-11): a field the client reads that the server never sends is caught here, not
in the browser. No code generator; interfaces are matched to schemas by name."""

import re
from pathlib import Path

from app.main import app

API_TS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "api.ts"

# Client names that differ from the server's model, beyond the usual `Out` suffix.
RENAMED = {
    "BetaReview": "BetaOut",
    "BookNumbers": "BookStats",
    "BookSource": "Source",
    "Chapter": "ChapterFull",
    "ChapterNumbers": "ChapterStats",
    "ChatMessage": "MessageOut",
    "ChatStatus": "StatusOut",
    "ChatThread": "ThreadOut",
    "IllustrationMessage": "Message",
    "ImageInfo": "ImageOut",
    "ModelInfo": "ModelOut",
    "ModelSettings": "SettingsBody",
    "PlaceView": "View",
    "RefLine": "RefLineOut",
    "RefLineIn": "RefLine",
    "ReferenceSort": "SortResult",
    "RemarkPlace": "Place",
    "ReviewCheck": "CheckOut",
    "ReviewChecks": "ChecksOut",
    "ReviewRun": "app__api__review__RunOut",
    "ReviewRunBrief": "RunBrief",
    "Run": "app__api__analysis__RunOut",
    "SceneExportOptions": "ExportOptions",
    "SceneLine": "SceneLineOut",
    "SceneProposal": "ProposalOut",
    "SceneProposals": "ProposalsOut",
    "StylePreset": "StyleOut",
}


def _interfaces() -> dict[str, tuple[str, dict[str, bool]]]:
    """Interface -> (what it extends, {top-level field: optional})."""
    found = {}
    pattern = r"^export interface (\w+)(?: extends ([\w<>, ]+))? \{\n(.*?)^\}"
    for match in re.finditer(pattern, API_TS.read_text(encoding="utf-8"), re.DOTALL | re.MULTILINE):
        fields = {
            name: bool(opt) for name, opt in re.findall(r"^  (\w+)(\??):", match[3], re.MULTILINE)
        }
        found[match[1]] = (match[2] or "", fields)
    return found


def _fields(interfaces: dict, name: str) -> dict[str, bool]:
    """The interface's fields with those of the interfaces it extends."""
    base, own = interfaces[name]
    parent = re.sub(r"Required<(\w+)>", r"\1", base).strip()
    inherited = _fields(interfaces, parent) if parent in interfaces else {}
    return {**inherited, **own}


def _pairs():
    """(interface, schema, client fields, server properties) for each interface with a schema."""
    schemas = app.openapi()["components"]["schemas"]
    interfaces = _interfaces()
    for name in interfaces:
        for candidate in (RENAMED.get(name, name), name + "Out"):
            properties = schemas.get(candidate, {}).get("properties")
            if properties:
                yield name, candidate, _fields(interfaces, name), set(properties)
                break


def test_client_types_read_only_fields_the_server_sends():
    unknown = [
        f"{name} ({schema}).{field}"
        for name, schema, fields, properties in _pairs()
        for field in fields
        if field not in properties
    ]
    assert unknown == []


def test_most_client_types_are_checked():
    # Guards the matching itself: a renamed model should not quietly drop out of the check.
    # Not matched on 25.12.2026: ChatAnswer, Period, VersionAction (client-side shapes).
    schemas = app.openapi()["components"]["schemas"]
    interfaces = _interfaces()
    assert [k for k, v in RENAMED.items() if k not in interfaces or v not in schemas] == []
    assert len(list(_pairs())) >= 55
