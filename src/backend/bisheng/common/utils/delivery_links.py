"""Extract the links and images a chat reply renders outside code blocks."""

import re

from markdown import Markdown
from markdown.treeprocessors import Treeprocessor

_BARE_URL = re.compile(r"https?://[^\s<>\[\]()`，。；、！？”’]+", re.IGNORECASE)  # noqa: RUF001


class _VisibleLinks(Treeprocessor):
    def __init__(self, md):
        super().__init__(md)
        self.links: set[str] = set()

    def run(self, root):
        self._visit(root)

    def _visit(self, element):
        if element.tag in {"code", "pre"}:
            return
        if element.tag == "a":
            self.links.add(element.get("href", ""))
            self.links.update(image.get("src", "") for image in element.iter("img"))
            return
        if element.tag == "img":
            self.links.add(element.get("src", ""))
        self._add_bare_urls(element.text)
        for child in element:
            self._visit(child)
            self._add_bare_urls(child.tail)

    def _add_bare_urls(self, text):
        if text:
            self.links.update(url.rstrip(".,;:!?'") for url in _BARE_URL.findall(text))


def visible_delivery_urls(answer: str) -> set[str]:
    md = Markdown(extensions=["fenced_code"])
    links = _VisibleLinks(md)
    md.treeprocessors.register(links, "delivery_links", 1)
    md.convert(answer)
    return links.links
