from __future__ import annotations

import asyncio
import importlib.util
import json
import pathlib
import sys
import types
import unittest
from dataclasses import dataclass
from unittest.mock import patch

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


@dataclass
class StubPlain:
    text: str


@dataclass
class StubFace:
    id: int


@dataclass
class StubImage:
    url: str


@dataclass
class StubReply:
    id: str


@dataclass
class StubResult:
    chain: list


class StubEvent:
    def __init__(
        self,
        chain: list | None,
        platform_name: str | None = "aiocqhttp",
        *,
        include_get_platform_name: bool = True,
        platform_meta_name: str | None = None,
    ):
        self._result = StubResult(chain=list(chain)) if chain is not None else None
        self._platform_name = platform_name
        if not include_get_platform_name:
            self.get_platform_name = None
        if platform_meta_name is not None:
            self.platform_meta = types.SimpleNamespace(name=platform_meta_name)

    def get_result(self):
        return self._result

    def get_platform_name(self):
        return self._platform_name


def _install_astrbot_stubs() -> dict:
    """安装最小化的 astrbot 模块桩，使 main.py 无需依赖完整 AstrBot 即可导入测试。"""
    registered: dict = {}

    astrbot_pkg = types.ModuleType("astrbot")
    api_pkg = types.ModuleType("astrbot.api")
    comp_mod = types.ModuleType("astrbot.api.message_components")
    event_mod = types.ModuleType("astrbot.api.event")
    star_mod = types.ModuleType("astrbot.api.star")

    comp_mod.Plain = StubPlain
    comp_mod.Face = StubFace
    comp_mod.Image = StubImage
    comp_mod.Reply = StubReply

    class _Filter:
        @staticmethod
        def on_decorating_result():
            def decorator(fn):
                return fn

            return decorator

    event_mod.AstrMessageEvent = StubEvent
    event_mod.filter = _Filter

    class _Star:
        def __init__(self, context=None):
            self.context = context

    class _Context:
        pass

    def _register(name: str, author: str, desc: str, version: str):
        def decorator(cls):
            registered["name"] = name
            registered["author"] = author
            registered["desc"] = desc
            registered["version"] = version
            registered["cls"] = cls
            return cls

        return decorator

    star_mod.Context = _Context
    star_mod.Star = _Star
    star_mod.register = _register

    api_pkg.AstrBotConfig = dict
    api_pkg.message_components = comp_mod
    api_pkg.event = event_mod
    api_pkg.star = star_mod
    astrbot_pkg.api = api_pkg

    sys.modules["astrbot"] = astrbot_pkg
    sys.modules["astrbot.api"] = api_pkg
    sys.modules["astrbot.api.message_components"] = comp_mod
    sys.modules["astrbot.api.event"] = event_mod
    sys.modules["astrbot.api.star"] = star_mod
    return registered


def _load_plugin_module():
    registered = _install_astrbot_stubs()
    spec = importlib.util.spec_from_file_location(
        "face_convert_main", REPO_ROOT / "main.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, registered


PLUGIN_MOD, REGISTERED_META = _load_plugin_module()
FaceConvertPlugin = PLUGIN_MOD.FaceConvertPlugin


class FaceConvertPluginTests(unittest.TestCase):
    def _run(
        self,
        chain: list | None,
        *,
        config: dict | None = None,
        platform_name: str | None = "aiocqhttp",
        rand_value: float = 0.0,
        include_get_platform_name: bool = True,
        platform_meta_name: str | None = None,
    ) -> list | None:
        plugin = FaceConvertPlugin(context=None, config=config if config is not None else {})
        event = StubEvent(
            chain,
            platform_name=platform_name,
            include_get_platform_name=include_get_platform_name,
            platform_meta_name=platform_meta_name,
        )
        with patch.object(PLUGIN_MOD.random, "random", return_value=rand_value):
            asyncio.run(plugin.convert_faces(event))
        result = event.get_result()
        return None if result is None else result.chain

    # --- P0: 纯表情回复永不被吞 ---

    def test_pure_face_text_never_empty_even_when_roll_misses(self):
        chain = self._run([StubPlain("/得意")], config={"face_probability_percent": 25}, rand_value=0.99)
        self.assertEqual(chain, [StubFace(id=4)])

    def test_pure_face_text_never_empty_even_at_zero_percent(self):
        chain = self._run([StubPlain("/笑哭 /偷笑")], config={"face_probability_percent": 0}, rand_value=0.0)
        self.assertEqual(chain, [StubFace(id=182)])

    def test_pure_face_component_never_empty_at_zero_percent(self):
        chain = self._run([StubFace(id=13)], config={"face_probability_percent": 0}, rand_value=0.99)
        self.assertEqual(chain, [StubFace(id=13)])

    def test_pure_face_with_surrounding_newlines_keeps_first_face(self):
        chain = self._run([StubPlain("  \n/得意\n  ")], config={"face_probability_percent": 0})
        self.assertEqual(chain, [StubFace(id=4)])

    def test_pure_whitespace_without_faces_does_not_clear_chain(self):
        chain = self._run([StubPlain("   \n  ")])
        self.assertEqual(chain, [StubPlain("   \n  ")])

    # --- 普通文本与概率转换、长词优先 ---

    def test_text_with_face_hit_and_miss(self):
        hit = self._run([StubPlain("牛的时雨\n/得意")], config={"face_probability_percent": 25}, rand_value=0.10)
        self.assertEqual(hit, [StubPlain("牛的时雨"), StubFace(id=4)])

        miss = self._run([StubPlain("牛的时雨\n/得意")], config={"face_probability_percent": 25}, rand_value=0.25)
        self.assertEqual(miss, [StubPlain("牛的时雨")])

    def test_zero_and_hundred_percent_with_text(self):
        never = self._run([StubPlain("太强了 /点赞")], config={"face_probability_percent": 0}, rand_value=0.0)
        self.assertEqual(never, [StubPlain("太强了")])

        always = self._run([StubPlain("太强了 /点赞")], config={"face_probability_percent": 100}, rand_value=0.999999)
        self.assertEqual(always, [StubPlain("太强了"), StubFace(id=76)])

    def test_longest_match_first_dianzan_vs_zan(self):
        dianzan = self._run([StubPlain("给你/点赞")], config={"face_probability_percent": 100})
        self.assertEqual(dianzan, [StubPlain("给你"), StubFace(id=76)])

        zan = self._run([StubPlain("真/赞！")], config={"face_probability_percent": 100})
        self.assertEqual(zan, [StubPlain("真！"), StubFace(id=76)])

    def test_consecutive_faces_and_existing_face_order(self):
        chain = self._run([StubPlain("笑死/偷笑/呲牙")], config={"face_probability_percent": 100})
        self.assertEqual(chain, [StubPlain("笑死"), StubFace(id=20)])

        chain_with_existing = self._run(
            [StubFace(id=13), StubPlain("哈哈 /得意")],
            config={"face_probability_percent": 100},
        )
        self.assertEqual(chain_with_existing, [StubPlain("哈哈"), StubFace(id=13)])

    def test_plain_text_without_faces_never_adds_face(self):
        chain = self._run([StubPlain("第一句\n第二句")], config={"face_probability_percent": 100})
        self.assertEqual(chain, [StubPlain("第一句 第二句")])

    # --- P0: URL / 文件路径 / 行内代码保护 ---

    def test_urls_with_face_words_are_preserved(self):
        samples = [
            "看这个 https://example.com/点赞",
            "百科 http://zh.wikipedia.org/wiki/微笑?ref=1#top",
            "链接 www.example.com/赞/123",
            "直链 example.com/点赞 看看",
            "Markdown [点我](https://example.com/微笑)",
        ]
        for text in samples:
            with self.subTest(text=text):
                chain = self._run([StubPlain(text)], config={"face_probability_percent": 100})
                self.assertEqual(chain, [StubPlain(text)])

    def test_file_paths_with_face_words_are_preserved(self):
        samples = [
            "路径 /usr/local/微笑/config.yaml",
            "文件 ./点赞.png",
            "上级 ../微笑",
            "本地 C:/Users/微笑/doc.txt",
            "代码在 src/赞 目录下",
            "接口 /赞?id=1",
            "目录 /点赞/sub",
        ]
        for text in samples:
            with self.subTest(text=text):
                chain = self._run([StubPlain(text)], config={"face_probability_percent": 100})
                self.assertEqual(chain, [StubPlain(text)])

    def test_url_and_real_face_in_same_message(self):
        text = "看这个 https://example.com/点赞 笑死 /得意"
        chain = self._run([StubPlain(text)], config={"face_probability_percent": 100})
        self.assertEqual(chain, [StubPlain("看这个 https://example.com/点赞 笑死"), StubFace(id=4)])

    def test_inline_code_protects_face_token(self):
        text = "用 `/得意` 可以触发表情 /偷笑"
        chain = self._run([StubPlain(text)], config={"face_probability_percent": 100})
        self.assertEqual(chain, [StubPlain("用 `/得意` 可以触发表情"), StubFace(id=20)])

    # --- P0: 代码块与结构化多行排版保护 ---

    def test_fenced_code_block_preserves_newlines_and_internal_face_tokens(self):
        text = (
            "给你个示例：\n"
            "```python\n"
            "def hello():\n"
            '    return "/微笑"\n'
            "```\n"
            "/得意"
        )
        expected = (
            "给你个示例：\n"
            "```python\n"
            "def hello():\n"
            '    return "/微笑"\n'
            "```"
        )
        chain = self._run([StubPlain(text)], config={"face_probability_percent": 100})
        self.assertEqual(chain, [StubPlain(expected), StubFace(id=4)])

    def test_crlf_fenced_code_block_is_preserved(self):
        text = '```python\r\nprint("/微笑")\r\n```\r\n/得意'
        expected = '```python\r\nprint("/微笑")\r\n```'
        chain = self._run([StubPlain(text)], config={"face_probability_percent": 100})
        self.assertEqual(chain, [StubPlain(expected), StubFace(id=4)])

    def test_tilde_and_unclosed_fenced_code_blocks_are_protected(self):
        tilde_text = "~~~\nprint('/赞')\n~~~\n好用 /笑哭"
        chain = self._run([StubPlain(tilde_text)], config={"face_probability_percent": 100})
        self.assertEqual(chain, [StubPlain("~~~\nprint('/赞')\n~~~\n好用"), StubFace(id=182)])

        unclosed = "```python\nx = '/微笑'\ny = 2"
        chain2 = self._run([StubPlain(unclosed)], config={"face_probability_percent": 100})
        self.assertEqual(chain2, [StubPlain(unclosed)])

    def test_split_plain_components_preserve_code_block(self):
        chain = self._run(
            [StubPlain("```python\n"), StubPlain('print("/微笑")\n```')],
            config={"face_probability_percent": 100},
        )
        self.assertEqual(chain, [StubPlain('```python\nprint("/微笑")\n```')])

    def test_structured_markdown_preserves_multiline(self):
        cases = [
            (
                "步骤如下：\n1. 打开设置\n2. 保存配置\n/点赞",
                "步骤如下：\n1. 打开设置\n2. 保存配置",
                76,
            ),
            (
                "- 苹果\n- 香蕉 /得意",
                "- 苹果\n- 香蕉",
                4,
            ),
            (
                "# 标题\n正文内容 /偷笑",
                "# 标题\n正文内容",
                20,
            ),
            (
                "> 引用说明\n补充一句 /微笑",
                "> 引用说明\n补充一句",
                14,
            ),
            (
                "| 名称 | 值 |\n| --- | --- |\n| a | 1 |\n/赞",
                "| 名称 | 值 |\n| --- | --- |\n| a | 1 |",
                76,
            ),
        ]
        for raw, expected, face_id in cases:
            with self.subTest(raw=raw):
                chain = self._run([StubPlain(raw)], config={"face_probability_percent": 100})
                self.assertEqual(chain, [StubPlain(expected), StubFace(id=face_id)])

    def test_merge_single_line_can_be_disabled_by_config(self):
        text = "第一行\n第二行\n/得意"
        chain = self._run(
            [StubPlain(text)],
            config={"face_probability_percent": 100, "merge_single_line": False},
        )
        self.assertEqual(chain, [StubPlain("第一行\n第二行"), StubFace(id=4)])

    # --- P1: 非 QQ 平台兼容性 ---

    def test_supported_onebot_platforms_are_processed(self):
        for platform in ("aiocqhttp", "AIOCQHTTP", "onebot", "onebot_v11", "napcat", "lagrange"):
            with self.subTest(platform=platform):
                chain = self._run(
                    [StubPlain("牛的\n/得意")],
                    config={"face_probability_percent": 100},
                    platform_name=platform,
                )
                self.assertEqual(chain, [StubPlain("牛的"), StubFace(id=4)])

    def test_non_qq_platforms_are_skipped_untouched(self):
        original = [StubPlain("牛的\n/得意")]
        for platform in ("webchat", "telegram", "discord", "lark", "dingtalk", "qq_official", "qq_official_webhook"):
            with self.subTest(platform=platform):
                chain = self._run(
                    original,
                    config={"face_probability_percent": 100},
                    platform_name=platform,
                )
                self.assertEqual(chain, original)

    def test_missing_or_empty_platform_falls_back_conservatively(self):
        chain_empty = self._run(
            [StubPlain("牛的 /得意")],
            config={"face_probability_percent": 100},
            platform_name="",
        )
        self.assertEqual(chain_empty, [StubPlain("牛的"), StubFace(id=4)])

        chain_no_method = self._run(
            [StubPlain("牛的 /得意")],
            config={"face_probability_percent": 100},
            include_get_platform_name=False,
        )
        self.assertEqual(chain_no_method, [StubPlain("牛的"), StubFace(id=4)])

        chain_meta_non_qq = self._run(
            [StubPlain("牛的 /得意")],
            config={"face_probability_percent": 100},
            include_get_platform_name=False,
            platform_meta_name="telegram",
        )
        self.assertEqual(chain_meta_non_qq, [StubPlain("牛的 /得意")])

    # --- 非文字组件放行 ---

    def test_other_components_pass_through_untouched(self):
        with_image = [StubPlain("看图 /得意"), StubImage(url="https://example.com/a.png")]
        self.assertEqual(self._run(with_image, config={"face_probability_percent": 100}), with_image)

        with_reply = [StubReply(id="1001"), StubPlain("回复你 /笑哭")]
        self.assertEqual(self._run(with_reply, config={"face_probability_percent": 100}), with_reply)

    def test_none_or_empty_result_chain_is_safe(self):
        self.assertIsNone(self._run(None))
        self.assertEqual(self._run([]), [])

    # --- 配置异常值安全回退 ---

    def test_invalid_probability_config_values_fallback_or_clamp(self):
        for bad_value in (float("nan"), float("inf"), float("-inf"), "abc", None, {}, []):
            with self.subTest(bad_value=bad_value):
                plugin = FaceConvertPlugin(context=None, config={"face_probability_percent": bad_value})
                self.assertAlmostEqual(plugin._face_probability(), 0.25)

        plugin_low = FaceConvertPlugin(context=None, config={"face_probability_percent": -50})
        self.assertEqual(plugin_low._face_probability(), 0.0)

        plugin_high = FaceConvertPlugin(context=None, config={"face_probability_percent": 250})
        self.assertEqual(plugin_high._face_probability(), 1.0)

        plugin_none_cfg = FaceConvertPlugin(context=None, config=None)
        self.assertAlmostEqual(plugin_none_cfg._face_probability(), 0.25)
        self.assertTrue(plugin_none_cfg._merge_single_line())

    def test_merge_single_line_config_coercion(self):
        self.assertFalse(FaceConvertPlugin(None, {"merge_single_line": "false"})._merge_single_line())
        self.assertFalse(FaceConvertPlugin(None, {"merge_single_line": 0})._merge_single_line())
        self.assertTrue(FaceConvertPlugin(None, {"merge_single_line": "true"})._merge_single_line())
        self.assertTrue(FaceConvertPlugin(None, {"merge_single_line": "invalid"})._merge_single_line())
        self.assertTrue(FaceConvertPlugin(None, {"merge_single_line": float("nan")})._merge_single_line())

    # --- 元数据与配置 schema 一致性 ---

    def test_metadata_and_schema_consistency(self):
        schema = json.loads((REPO_ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
        self.assertIn("face_probability_percent", schema)
        self.assertIn("merge_single_line", schema)

        meta_lines = (REPO_ROOT / "metadata.yaml").read_text(encoding="utf-8").splitlines()
        meta = {}
        for line in meta_lines:
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()

        self.assertEqual(REGISTERED_META["name"], meta["name"])
        self.assertEqual(REGISTERED_META["author"], meta["author"])
        self.assertEqual(f"v{REGISTERED_META['version']}", meta["version"])


if __name__ == "__main__":
    unittest.main()
