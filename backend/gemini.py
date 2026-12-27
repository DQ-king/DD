"""Google Gemini Developer API. Keys are sent only in a header to Google's fixed host."""

import re

MODELS = "https://generativelanguage.googleapis.com/v1beta/models"
_NAME = re.compile(r"gemini-[a-zA-Z0-9][a-zA-Z0-9._-]{0,141}")


def model_id(value: str) -> str:
    name = value.strip().removeprefix("models/")
    if not _NAME.fullmatch(name):
        raise ValueError("Gemini 模型 ID 应为 gemini- 开头的名称")
    return name


def headers(key):
    return {"x-goog-api-key": key.get_secret_value()}


def supported_id(row):
    if not isinstance(row, dict):
        return None
    methods = row.get("supportedGenerationMethods")
    name = row.get("name")
    if not isinstance(methods, list) or "generateContent" not in methods:
        return None
    if not isinstance(name, str) or not name.startswith("models/"):
        return None
    try:
        ident = model_id(name)
    except ValueError:
        return None
    # Other modalities also advertise generateContent but cannot return Seal's JSON.
    if re.search(r"-(?:tts|image|native-audio|live|embedding|robotics)(?:-|$)", ident):
        return None
    return ident


def list_models(client, key):
    ids = set()
    tokens = set()
    params = {"pageSize": 1000}
    for _ in range(10):
        response = client.get(MODELS, params=params, headers=headers(key))
        response.raise_for_status()
        page = response.json()
        if not isinstance(page, dict) or not isinstance(page.get("models"), list):
            raise TypeError
        ids.update(name for row in page["models"] if (name := supported_id(row)))
        token = page.get("nextPageToken")
        if not token:
            if not ids:
                raise ValueError
            return sorted(ids)[:1000]
        if not isinstance(token, str) or len(token) > 8192 or token in tokens:
            raise ValueError
        tokens.add(token)
        params["pageToken"] = token
    raise ValueError


def payload(instruction, text, schema, limit):
    # Only advertise the schema subset supported by the provider. All validators run locally.
    contract = schema.model_json_schema()
    for prop in contract["properties"].values():
        if "items" in prop:
            prop["items"].pop("minLength", None)
            prop["items"].pop("maxLength", None)
    return {
        "systemInstruction": {"parts": [{"text": instruction}]},
        "contents": [{"role": "user", "parts": [{"text": text}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": contract,
            # Gemini's output budget includes reasoning tokens.
            "maxOutputTokens": limit + 1024,
        },
    }


def parse(data):
    if data.get("promptFeedback", {}).get("blockReason"):
        raise ValueError
    candidates = data["candidates"]
    if len(candidates) != 1 or candidates[0]["finishReason"] != "STOP":
        raise ValueError
    parts = candidates[0]["content"]["parts"]
    if not isinstance(parts, list):
        raise TypeError
    text = "".join(part["text"] for part in parts if not part.get("thought"))
    stats = data.get("usageMetadata") or {}
    usage = None
    if isinstance(stats, dict):
        counts = (
            stats.get("promptTokenCount"),
            stats.get("candidatesTokenCount"),
            stats.get("thoughtsTokenCount", 0),
        )
        if all(type(n) is int and 0 <= n < 10**10 for n in counts):
            usage = counts[0], counts[1] + counts[2]
    return text, usage
