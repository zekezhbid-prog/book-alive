"""The client's hand-written types in `frontend/src/api.ts` against the server's OpenAPI
schemas (LOR-11, LOR-74): a field the client reads that the server never sends, a simple
field of another type, a field one side may leave out and a new server field the client does
not know are caught here, not in the browser. No code generator; interfaces are matched to
schemas by name."""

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

# Request fields the server takes in more forms than the client sends.
WIDER_ON_SERVER = {("ImproveRequest", "merge_with")}

# Server fields the client leaves out on purpose; a new one goes to `api.ts` or here.
UNUSED_BY_CLIENT = {
    ("Run", "mode"),
    # No longer asked in the export window: the server's defaults count (05.12, item 155).
    ("SceneExportOptions", "effects"),
    ("SceneExportOptions", "images_per_clip"),
    ("SceneExportOptions", "note"),
    ("SceneExportOptions", "palette"),
}


def _interfaces() -> dict[str, tuple[str, dict[str, tuple[bool, str]]]]:
    """Interface -> (what it extends, {top-level field: (optional, type as written)})."""
    found = {}
    pattern = r"^export interface (\w+)(?: extends ([\w<>, ]+))? \{\n(.*?)^\}"
    for match in re.finditer(pattern, API_TS.read_text(encoding="utf-8"), re.DOTALL | re.MULTILINE):
        fields = {
            name: (bool(opt), type_.split("//")[0].strip())
            for name, opt, type_ in re.findall(r"^  (\w+)(\??): *(.*)$", match[3], re.MULTILINE)
        }
        found[match[1]] = (match[2] or "", fields)
    return found


def _fields(interfaces: dict, name: str) -> dict[str, tuple[bool, str]]:
    """The interface's fields with those of the interfaces it extends."""
    base, own = interfaces[name]
    parent = re.sub(r"Required<(\w+)>", r"\1", base).strip()
    inherited = _fields(interfaces, parent) if parent in interfaces else {}
    if base.startswith("Required<"):
        inherited = {field: (False, type_) for field, (_, type_) in inherited.items()}
    return {**inherited, **own}


def _pairs():
    """(interface, schema name, client fields, schema) for each interface with a schema."""
    schemas = app.openapi()["components"]["schemas"]
    interfaces = _interfaces()
    for name in interfaces:
        for candidate in (RENAMED.get(name, name), name + "Out"):
            if schemas.get(candidate, {}).get("properties"):
                yield name, candidate, _fields(interfaces, name), schemas[candidate]
                break


def _aliases() -> dict[str, str]:
    """`export type Name = ...` on one line -> what it stands for."""
    text = API_TS.read_text(encoding="utf-8")
    return dict(re.findall(r"^export type (\w+) = (.+)$", text, re.MULTILINE))


def _client_kind(written: str, aliases: dict[str, str]) -> frozenset[str]:
    """The simple types a field may hold ("string", "number", "boolean", "null", "array");
    empty when it is an object or anything else not compared."""
    kinds = set()
    for part in (p.strip() for p in written.split(" | ")):
        if part.endswith("[]"):
            kinds.add("array")
        elif part in ("string", "number", "boolean", "null"):
            kinds.add(part)
        elif part.startswith("'"):
            kinds.add("string")
        elif part in aliases and (inner := _client_kind(aliases[part], aliases)):
            kinds |= inner
        else:
            return frozenset()
    return frozenset(kinds)


def _server_kind(prop: dict) -> frozenset[str]:
    """The same for a property of an OpenAPI schema."""
    kinds = set()
    for option in prop.get("anyOf", [prop]):
        kind = option.get("type")
        if kind is None or kind == "object":
            return frozenset()
        kinds.add("number" if kind == "integer" else kind)
    return frozenset(kinds)


def test_client_types_read_only_fields_the_server_sends():
    unknown = [
        f"{name} ({schema}).{field}"
        for name, schema, fields, body in _pairs()
        for field in fields
        if field not in body["properties"]
    ]
    assert unknown == []


def test_simple_fields_have_the_same_type_on_both_sides():
    aliases = _aliases()
    differ = []
    for name, schema, fields, body in _pairs():
        for field, (_, written) in fields.items():
            client = _client_kind(written, aliases)
            server = _server_kind(body["properties"].get(field, {}))
            if client and server and client != server and (name, field) not in WIDER_ON_SERVER:
                differ.append(f"{name} ({schema}).{field}: {sorted(client)} != {sorted(server)}")
    assert differ == []


def test_a_field_the_server_requires_is_not_optional_in_the_client():
    # The other way round is no error: a field with a default is always sent in an answer
    # and may be left out of a request; one that may be null is caught by its type.
    optional = [
        f"{name} ({schema}).{field}"
        for name, schema, fields, body in _pairs()
        for field, (may_miss, _) in fields.items()
        if may_miss and field in body.get("required", [])
    ]
    assert optional == []


def test_new_server_fields_are_known_to_the_client():
    new = {
        (name, field)
        for name, _, fields, body in _pairs()
        for field in body["properties"]
        if field not in fields
    }
    assert new == UNUSED_BY_CLIENT


def test_types_are_read_from_both_sides():
    # Guards the comparison itself: a type it cannot read is skipped, not reported.
    aliases = {"Kind": "'a' | 'b'"}
    assert _client_kind("Kind | null", aliases) == {"string", "null"}
    assert _client_kind("string[]", aliases) == {"array"}
    assert _client_kind("Fact", aliases) == frozenset()
    assert _server_kind({"type": "integer"}) == {"number"}
    assert _server_kind({"anyOf": [{"type": "string"}, {"type": "null"}]}) == {"string", "null"}
    assert _server_kind({"$ref": "#/components/schemas/Fact"}) == frozenset()


def test_most_client_types_are_checked():
    # Guards the matching itself: a renamed model should not quietly drop out of the check.
    # Not matched on 25.12.2026: ChatAnswer, Period, VersionAction (client-side shapes).
    schemas = app.openapi()["components"]["schemas"]
    interfaces = _interfaces()
    assert [k for k, v in RENAMED.items() if k not in interfaces or v not in schemas] == []
    assert len(list(_pairs())) >= 55
