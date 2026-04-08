from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

# All recognised token types.
_TOKEN_TYPES = frozenset({"char", "bg", "voice", "outfit", "expr", "prop"})

# Tokens that require exactly one argument.
_SINGLE_ARG_TOKENS = frozenset({"char", "bg", "voice", "prop"})

# Tokens that require exactly two arguments.
_TWO_ARG_TOKENS = frozenset({"outfit", "expr"})

# Tokens that accept an optional second argument.
_OPTIONAL_SECOND_ARG = frozenset({"bg"})

# Master regex: @type(args) — does not allow nested parens.
_TOKEN_RE = re.compile(
    r"@(?P<type>[a-z]+)\((?P<args>[^)]*)\)",
    re.IGNORECASE,
)

# Detect malformed-looking tokens: @word( ... without a closing paren or wrong structure.
_LOOSE_RE = re.compile(r"@([a-z]+)\(", re.IGNORECASE)


class AssetToken(BaseModel):
    token_type: Literal["char", "bg", "voice", "outfit", "expr", "prop"]
    raw: str
    asset_id: str
    variant: str = ""
    position: int = 0


class ParseResult(BaseModel):
    tokens: list[AssetToken]
    cleaned_text: str
    errors: list[str]


class TokenParseError(Exception):
    def __init__(self, message: str, position: int = 0) -> None:
        super().__init__(message)
        self.position = position


class TokenParser:
    """Deterministic regex-based scanner for the asset token syntax.

    Supported syntax:
        @char(id)
        @bg(id)            or   @bg(id, variant_key)
        @voice(id)
        @outfit(char_id, outfit_name)
        @expr(char_id, expression_name)
        @prop(id)

    All ids are normalised to lowercase and stripped of surrounding whitespace.
    Unknown @-word(...) tokens produce errors; well-formed tokens are removed
    from the cleaned_text output so downstream prompt compilation receives only
    the human-readable narrative.
    """

    def parse(self, text: str) -> ParseResult:
        tokens: list[AssetToken] = []
        errors: list[str] = []
        spans_to_remove: list[tuple[int, int]] = []

        for m in _TOKEN_RE.finditer(text):
            raw = m.group(0)
            token_type_raw = m.group("type").lower()
            args_raw = m.group("args")
            start = m.start()

            if token_type_raw not in _TOKEN_TYPES:
                errors.append(
                    f"Unknown token type '@{token_type_raw}' at position {start}. "
                    f"Valid types: {', '.join(sorted(_TOKEN_TYPES))}."
                )
                spans_to_remove.append((m.start(), m.end()))
                continue

            args = [a.strip().lower() for a in args_raw.split(",")]
            args = [a for a in args if a]

            token_type = token_type_raw  # type: ignore[assignment]

            try:
                token = self._build_token(token_type, raw, args, start)
                tokens.append(token)
                spans_to_remove.append((m.start(), m.end()))
            except TokenParseError as exc:
                errors.append(str(exc))
                spans_to_remove.append((m.start(), m.end()))

        cleaned = self._remove_spans(text, spans_to_remove)

        # Detect any remaining @word( patterns that weren't matched — likely missing
        # closing parens or deeply nested — these indicate malformed tokens.
        for m in _LOOSE_RE.finditer(cleaned):
            errors.append(
                f"Possibly malformed token '@{m.group(1)}(' at position {m.start()} "
                "(no closing parenthesis found, or args span multiple lines)."
            )

        return ParseResult(
            tokens=tokens,
            cleaned_text=cleaned.strip(),
            errors=errors,
        )

    def _build_token(
        self,
        token_type: str,
        raw: str,
        args: list[str],
        position: int,
    ) -> AssetToken:
        if token_type in _TWO_ARG_TOKENS:
            if len(args) < 2:
                raise TokenParseError(
                    f"@{token_type}(...) requires exactly two arguments: "
                    f"(character_id, {token_type}_name). Got: '{raw}'",
                    position=position,
                )
            return AssetToken(
                token_type=token_type,  # type: ignore[arg-type]
                raw=raw,
                asset_id=args[0],
                variant=args[1],
                position=position,
            )

        if token_type in _OPTIONAL_SECOND_ARG:
            if len(args) < 1:
                raise TokenParseError(
                    f"@{token_type}(...) requires at least one argument (id). Got: '{raw}'",
                    position=position,
                )
            return AssetToken(
                token_type=token_type,  # type: ignore[arg-type]
                raw=raw,
                asset_id=args[0],
                variant=args[1] if len(args) >= 2 else "",
                position=position,
            )

        # Single-arg tokens.
        if len(args) < 1:
            raise TokenParseError(
                f"@{token_type}(...) requires exactly one argument (id). Got: '{raw}'",
                position=position,
            )
        if len(args) > 1:
            raise TokenParseError(
                f"@{token_type}(...) takes only one argument but got {len(args)}: '{raw}'",
                position=position,
            )
        return AssetToken(
            token_type=token_type,  # type: ignore[arg-type]
            raw=raw,
            asset_id=args[0],
            variant="",
            position=position,
        )

    def _remove_spans(self, text: str, spans: list[tuple[int, int]]) -> str:
        if not spans:
            return text
        result: list[str] = []
        prev = 0
        for start, end in sorted(spans):
            result.append(text[prev:start])
            prev = end
        result.append(text[prev:])
        # Collapse runs of whitespace left by removed tokens but preserve newlines.
        cleaned = re.sub(r"[ \t]{2,}", " ", "".join(result))
        return cleaned
