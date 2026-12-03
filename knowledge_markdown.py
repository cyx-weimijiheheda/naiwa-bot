"""Web 知识卡片使用本地 Markdown 渲染，不执行资料中的 HTML。"""

from markdown_it import MarkdownIt

# js-default 明确关闭原始 HTML，并包含表格和删除线；无需 CDN 或前端脚本。
_MARKDOWN = MarkdownIt("js-default")


def render_knowledge_markdown(content: str) -> str:
    return _MARKDOWN.render(content)
