from __future__ import annotations

import math
import random
import re

import astrbot.api.message_components as Comp
from astrbot.api import AstrBotConfig
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

# QQNT 官方表情索引（QFace 库 _index.v2.json）的 emojiId
FACE_MAP = {
    "得意": 4,
    "流泪": 5,
    "呲牙": 13,
    "偷笑": 20,
    "抓狂": 18,
    "骷髅": 37,
    "赞": 76,
    "点赞": 76,
    "可怜": 111,
    "魔鬼笑": 286,
    "大怨种": 344,
    "偷感": 427,
    "微笑": 14,
    "捂脸": 264,
    "冷汗": 96,
    "笑哭": 182,
}

# 长词在前，避免 "点赞" 被 "赞" 抢先匹配出残字
_FACE_NAMES_PATTERN = "|".join(
    re.escape(name) for name in sorted(FACE_MAP, key=len, reverse=True)
)
_FACE_TOKEN_PATTERN = (
    r"(?<![A-Za-z0-9._~:/\\-])/(?P<face>"
    + _FACE_NAMES_PATTERN
    + r")(?![A-Za-z0-9._~?#=&-]|/(?!"
    + _FACE_NAMES_PATTERN
    + r"))"
)
TOKEN_RE = re.compile(_FACE_TOKEN_PATTERN)

# 围栏代码块（``` 或 ~~~，含未闭合的截断代码块），块内不做表情替换且保留排版
FENCED_CODE_RE = re.compile(
    r"(?:^|(?<=\n))[ \t]*(?P<bt>`{3,})[^`\r\n]*\r?\n(?:.*?\n)?[ \t]*(?P=bt)[ \t]*\r?(?=\n|$)"
    r"|(?:^|(?<=\n))[ \t]*(?P<tl>~{3,})[^\r\n]*\r?\n(?:.*?\n)?[ \t]*(?P=tl)[ \t]*\r?(?=\n|$)"
    r"|(?:^|(?<=\n))[ \t]*(?:`{3,}[^`\r\n]*|~{3,}[^\r\n]*)\r?\n[\s\S]*\Z",
    re.DOTALL,
)

# 保护行内代码与 URL，其余文本按边界匹配 /表情
INLINE_SCAN_RE = re.compile(
    r"(?P<protected>"
    r"(?P<code_tick>`+)[^\r\n`]+?(?P=code_tick)"
    r"|(?:[A-Za-z][A-Za-z0-9+.-]*://|www\.)[^\s<>'\"()\[\]，。！？；：、（）【】《》“”‘’]+"
    r")|"
    + _FACE_TOKEN_PATTERN
)

# 显式结构化多行 Markdown（标题、列表、引用、表格），存在时保留换行排版
STRUCTURED_LINE_RE = re.compile(
    r"^[ \t]*(?:"
    r"#{1,6}[ \t]+\S"
    r"|[-*+][ \t]+\S"
    r"|\d+[.)][ \t]+\S"
    r"|>[ \t]+\S"
    r"|\|.*\|[ \t]*\r?$"
    r")",
    re.MULTILINE,
)

# QQNT Face ID 仅适用于 OneBot v11（aiocqhttp / NapCat / Lagrange 等）适配器
SUPPORTED_PLATFORMS = frozenset(
    {"aiocqhttp", "onebot", "onebot_v11", "napcat", "lagrange"}
)

DEFAULT_FACE_PERCENT = 25
DEFAULT_MERGE_SINGLE_LINE = True


def _extract_faces_from_line(line: str, faces: list) -> tuple[str, bool]:
    """扫描单行非代码文本，提取白名单 /表情 并返回清理后的行与是否发生了替换。"""
    matched = False

    def _replace(match: re.Match[str]) -> str:
        nonlocal matched
        face_name = match.group("face")
        if face_name is None:
            return match.group(0)
        matched = True
        faces.append(Comp.Face(id=FACE_MAP[face_name]))
        return ""

    cleaned = INLINE_SCAN_RE.sub(_replace, line)
    return cleaned, matched


def _extract_faces_from_segment(text: str, faces: list) -> tuple[str, bool]:
    """扫描纯文本片段：跳过围栏代码块、行内代码与 URL，返回清理后文本及是否含代码块。"""
    parts: list[str] = []
    has_fenced_code = False
    pos = 0

    def _process_plain_chunk(chunk: str) -> None:
        if not chunk:
            return
        for raw_line in chunk.splitlines(keepends=True):
            if raw_line.endswith("\r\n"):
                body, newline = raw_line[:-2], "\r\n"
            elif raw_line.endswith("\n"):
                body, newline = raw_line[:-1], "\n"
            else:
                body, newline = raw_line, ""

            cleaned_body, matched = _extract_faces_from_line(body, faces)
            if not matched:
                parts.append(raw_line)
                continue
            if not cleaned_body.strip():
                # 该行仅包含表情速记，整行移除，避免遗留多余空行
                continue
            indent_len = len(cleaned_body) - len(cleaned_body.lstrip(" \t"))
            indent = cleaned_body[:indent_len]
            rest = re.sub(r"[ \t]{2,}", " ", cleaned_body[indent_len:]).strip(" \t")
            parts.append(f"{indent}{rest}{newline}")

    for match in FENCED_CODE_RE.finditer(text):
        has_fenced_code = True
        _process_plain_chunk(text[pos : match.start()])
        parts.append(match.group(0))
        pos = match.end()

    _process_plain_chunk(text[pos:])
    return "".join(parts), has_fenced_code


def _join_preserved_segments(segments: list[str]) -> str:
    """拼接被原有 Comp.Face 分隔的多段纯文本，避免丢失词间空格或产生多余空白。"""
    out = ""
    for seg in segments:
        if not seg:
            continue
        if not out:
            out = seg
        elif out[-1].isspace() or seg[0].isspace():
            out += seg
        else:
            out += " " + seg
    return out


@register(
    "astrbot_plugin_face_convert",
    "KirishimaRin",
    "合并单行回复，按后台设置的概率保留最多一个 QQ 表情",
    "1.3.0",
)
class FaceConvertPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        self.config = config if config is not None else {}

    def _face_probability(self) -> float:
        try:
            percent = float(
                self.config.get("face_probability_percent", DEFAULT_FACE_PERCENT)
            )
        except (TypeError, ValueError, OverflowError):
            return DEFAULT_FACE_PERCENT / 100
        if not math.isfinite(percent):
            return DEFAULT_FACE_PERCENT / 100
        return max(0.0, min(100.0, percent)) / 100

    def _merge_single_line(self) -> bool:
        value = self.config.get("merge_single_line", DEFAULT_MERGE_SINGLE_LINE)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"false", "0", "no", "off"}:
                return False
            if lowered in {"true", "1", "yes", "on"}:
                return True
            return DEFAULT_MERGE_SINGLE_LINE
        if isinstance(value, (int, float)):
            if math.isfinite(value):
                return bool(value)
            return DEFAULT_MERGE_SINGLE_LINE
        return DEFAULT_MERGE_SINGLE_LINE

    def _is_supported_platform(self, event: AstrMessageEvent) -> bool:
        platform_name = None
        get_platform_name = getattr(event, "get_platform_name", None)
        if callable(get_platform_name):
            try:
                platform_name = get_platform_name()
            except Exception:
                platform_name = None
        if not platform_name:
            platform_meta = getattr(event, "platform_meta", None)
            platform_name = getattr(platform_meta, "name", None)
        if not platform_name:
            return True
        return str(platform_name).strip().lower() in SUPPORTED_PLATFORMS

    @filter.on_decorating_result()
    async def convert_faces(self, event: AstrMessageEvent):
        result = event.get_result()
        if result is None or not getattr(result, "chain", None):
            return
        if not self._is_supported_platform(event):
            return

        # 媒体、引用、工具结果沿用原消息结构，只处理纯文字/QQ 表情回复。
        for comp in result.chain:
            if not isinstance(comp, (Comp.Plain, Comp.Face)):
                return

        # 合并相邻 Plain，避免跨片段的代码块或 URL 被截断，同时保留与 Face 的相对顺序。
        merged_items: list[tuple[str, object]] = []
        for comp in result.chain:
            if isinstance(comp, Comp.Face):
                merged_items.append(("face", comp))
            else:
                plain_text = comp.text or ""
                if merged_items and merged_items[-1][0] == "plain":
                    merged_items[-1] = ("plain", f"{merged_items[-1][1]}{plain_text}")
                else:
                    merged_items.append(("plain", plain_text))

        cleaned_texts: list[str] = []
        faces: list = []
        has_fenced_code = False

        for kind, payload in merged_items:
            if kind == "face":
                faces.append(payload)
                continue
            cleaned_seg, seg_has_code = _extract_faces_from_segment(str(payload), faces)
            has_fenced_code = has_fenced_code or seg_has_code
            cleaned_texts.append(cleaned_seg)

        preserved_text = _join_preserved_segments(cleaned_texts).strip("\r\n")
        if not preserved_text.strip():
            text = ""
        else:
            keep_multiline = (
                not self._merge_single_line()
                or has_fenced_code
                or (
                    "\n" in preserved_text
                    and bool(STRUCTURED_LINE_RE.search(preserved_text))
                )
            )
            if keep_multiline:
                text = preserved_text.rstrip()
            else:
                text = " ".join(preserved_text.split()).strip()

        new_chain: list = [Comp.Plain(text)] if text else []
        # 若去掉表情后无正文，则保底保留 1 个表情，绝不输出空消息链。
        if faces and (not text or random.random() < self._face_probability()):
            new_chain.append(faces[0])
        if not new_chain:
            return

        result.chain.clear()
        result.chain.extend(new_chain)
