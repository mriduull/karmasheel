# API message codes

The API answers in English. Beside each message meant for people it also sends a
**code** and the values used in the sentence, so that a client can word it in the
reader's language. The English text, field names, status codes and headers are
the same as before; clients that ignore the codes need no change.

All codes and their English text are in
[`backend/config/api_messages.json`](../backend/config/api_messages.json).

## Errors

An error body has one extra key, `localization`:

```json
{
  "password": ["This password is too short. It must contain at least 8 characters.", "Another rule."],
  "skill_input": {"1": ["Enter a skill containing at least one letter."]},
  "localization": [
    {"path": ["password", 0], "code": "password_too_short", "params": {"min_length": 8}},
    {"path": ["skill_input", "1", 0], "code": "skill_needs_letter", "params": {}}
  ]
}
```

`path` leads to the text in the same body. A text without an entry has no code.
The key is left out when nothing in the body has one.

## Recommendations and advice

| English text | Codes |
|---|---|
| `reasons` | `reason_codes`, same order and length |
| `warnings` | `warning_codes`, same order and length |
| `reason` of a missing skill in the Opportunity Advisory | `reason_code` |

With `ROAD_MATCHING_ENABLED`, `commute.state` and `ranking` are codes without a text of their own. Their texts
are the messages `commute_state_<state>` and `commute_ranking_<ranking>`.

## Values

- A skill is `{"id": 12, "name": "House Wiring"}`; `skills` is a list of them.
  `name` is the stored English name. `name_ne` is added when the skill has a
  Nepali display name; it is for showing only.
  `id` is left out when the name stands for several skills that share it.
- Numbers that must be shown exactly, such as distances, are strings (`"2.0"`).
- `count` chooses between the `one` and `other` sentence.
- `from_status` and `to_status` are the stored status codes.
- Values contain only what the English sentence already says, plus skill IDs
  and Nepali skill names.
  Never add a location, contact detail or exception text.

## In a client

Use the code if you know it and have all its values in the form above. Otherwise show the English
text from the server: never hide it, and never recognise a message by its
sentence. In this app, `serverText()` in `frontend/src/i18n/messages.ts` does this.

## Adding a message

1. Add the code and its English text to `api_messages.json`. Do not rename a code
   or give it another meaning; add a new one.
2. Use `message("code", value=...)` from `config/api_messages.py` where the plain
   sentence would go. For `Response({"detail": ...})`, use `coded_error()` from
   `config/api_errors.py`.
3. Add the same English text and a Nepali one to `server.ts` in
   `frontend/src/i18n/locales/en/` and `ne/`. Tests fail if they do not match.

Messages of Django, REST framework and Simple JWT get their code in
`LIBRARY_MESSAGES` (`config/api_errors.py`). A code is sent only if its English
text equals what the library wrote, so an upgrade that rewords a message causes
an English message, not a wrong one.

## Messages without a code

- Requests the app does not send: broken JSON, a wrong HTTP method, a value of
  the wrong JSON type, a badly written date and time, a malformed
  `Authorization` header.
- Unexpected server errors (500). They have no API message; the app shows its
  own general one.
- A configuration problem of the skill text service, passed on as it is written.
