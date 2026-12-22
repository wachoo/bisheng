"""Parse large PDFs as bounded page chunks and merge the loader results."""

import copy
import os
from collections.abc import Callable
from typing import Any

import fitz
from langchain_core.documents import Document
from loguru import logger

from bisheng.knowledge.rag.pipeline.loader.base import BaseBishengLoader

# Complex pages take longer and use more memory upstream; keep each parse request
# well below the observed ~60-page failure point.
DEFAULT_PDF_PAGE_CHUNK_SIZE = 50


def get_pdf_page_count(file_path: str | None) -> int:
    if not file_path or not os.path.exists(file_path):
        return 0
    try:
        with fitz.open(file_path) as document:
            return document.page_count
    except Exception:
        logger.opt(exception=True).warning("Unable to inspect PDF page count for {}", file_path)
        return 0


class PdfAutoSplitLoader(BaseBishengLoader):
    """Split a long PDF into temporary page ranges, parse each with a fresh loader,
    and merge documents, bboxes and staged images back into one result.
    """

    def __init__(
        self,
        loader_factory: Callable[[str, str, Callable[[str], str], str], BaseBishengLoader],
        page_chunk_size: int = DEFAULT_PDF_PAGE_CHUNK_SIZE,
        *args,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.loader_factory = loader_factory
        self.page_chunk_size = max(1, page_chunk_size)
        self._content = ""
        self._metadata: dict[str, Any] | None = None
        self._bboxes: list[Any] = []
        self._pages: list[int] = []
        self._indexes: list[list[int]] = []
        self._types: list[Any] = []
        self._had_document = False

    def _chunk_image_builder(self, prefix: str) -> Callable[[str], str]:
        def build(filename: str) -> str:
            return self.build_image_url(f"{prefix}{filename}")

        return build

    def _merge_images(self, inner: BaseBishengLoader, prefix: str) -> None:
        inner_dir = inner.local_image_dir
        if not inner_dir or not os.path.isdir(inner_dir):
            return
        target_dir = self.ensure_local_image_dir()
        for name in os.listdir(inner_dir):
            source = os.path.join(inner_dir, name)
            if not os.path.isfile(source):
                continue
            os.replace(source, os.path.join(target_dir, f"{prefix}{name}"))

    def _merge_bbox_list(self, inner: BaseBishengLoader, page_offset: int) -> None:
        for item in inner.bbox_list or []:
            self.bbox_list.append(item.model_copy(update={"page": int(item.page) + page_offset}))

    def _merge_documents(self, docs: list[Document], page_offset: int) -> None:
        for doc in docs or []:
            self._had_document = True
            metadata = copy.deepcopy(doc.metadata or {})
            bboxes = metadata.pop("bboxes", []) or []
            pages = metadata.pop("pages", []) or []
            indexes = metadata.pop("indexes", []) or []
            types = metadata.pop("types", []) or []
            if self._metadata is None:
                self._metadata = metadata

            text = doc.page_content or ""
            if self._content and text:
                self._content += "\n"
            base_offset = len(self._content)
            self._content += text

            self._bboxes.extend(bboxes)
            self._types.extend(types)
            for page in pages:
                try:
                    self._pages.append(int(page) + page_offset)
                except (TypeError, ValueError):
                    self._pages.append(page_offset)
            for item in indexes:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    self._indexes.append([int(item[0]) + base_offset, int(item[1]) + base_offset])

    def load(self) -> list[Document]:
        self.ensure_local_image_dir()
        source = fitz.open(self.file_path)
        try:
            page_count = source.page_count
            chunk_count = (page_count + self.page_chunk_size - 1) // self.page_chunk_size
            logger.info(
                "PDF {} has {} pages; parsing in {} chunks of up to {} pages",
                self.file_name,
                page_count,
                chunk_count,
                self.page_chunk_size,
            )
            for index, start in enumerate(range(0, page_count, self.page_chunk_size)):
                end = min(start + self.page_chunk_size, page_count)
                prefix = f"p{index}_"
                chunk_path = os.path.join(self.tmp_dir, f"pdf_part_{index:04d}_{start + 1}_{end}.pdf")
                chunk_doc = fitz.open()
                try:
                    chunk_doc.insert_pdf(source, from_page=start, to_page=end - 1)
                    chunk_doc.save(chunk_path)
                finally:
                    chunk_doc.close()

                chunk_tmp_dir = os.path.join(self.tmp_dir, f"pdf_part_{index:04d}")
                os.makedirs(chunk_tmp_dir, exist_ok=True)
                inner = self.loader_factory(
                    chunk_path,
                    chunk_tmp_dir,
                    self._chunk_image_builder(prefix),
                    self.image_object_dir or self.ensure_local_image_dir(),
                )
                inner.file_name = self.file_name
                docs = inner.load()
                self._merge_documents(docs, start)
                self._merge_bbox_list(inner, start)
                self._merge_images(inner, prefix)
        finally:
            source.close()

        if not self._had_document:
            return []
        metadata = dict(self._metadata or self.file_metadata or {})
        metadata.update(
            {
                "bboxes": self._bboxes,
                "pages": self._pages,
                "indexes": self._indexes,
                "types": self._types,
            }
        )
        return [Document(page_content=self._content, metadata=metadata)]
