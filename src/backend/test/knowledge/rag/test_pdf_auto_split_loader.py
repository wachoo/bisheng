import os
from types import SimpleNamespace

import fitz
from langchain_core.documents import Document

from bisheng.knowledge.rag.base_file_pipeline import BaseFilePipeline
from bisheng.knowledge.rag.pipeline.loader.pdf_auto_split import PdfAutoSplitLoader
from bisheng.knowledge.rag.pipeline.types import TextBbox


def _write_pdf(path, pages):
    document = fitz.open()
    try:
        for index in range(pages):
            page = document.new_page()
            page.insert_text((72, 72), f"source page {index + 1}")
        document.save(path)
    finally:
        document.close()


class _FakeChunkLoader:
    def __init__(self, file_path, tmp_dir, image_url_builder):
        self.file_path = file_path
        self.tmp_dir = tmp_dir
        self.image_url_builder = image_url_builder
        self.file_name = os.path.basename(file_path)
        self.local_image_dir = None
        self.bbox_list = []

    def load(self):
        with fitz.open(self.file_path) as document:
            page_count = document.page_count
        image_dir = os.path.join(self.tmp_dir, "images")
        os.makedirs(image_dir, exist_ok=True)
        with open(os.path.join(image_dir, "shared.png"), "wb") as image:
            image.write(b"image")
        self.local_image_dir = image_dir

        image_marker = self.image_url_builder("shared.png")
        content = image_marker + "\n"
        offset = len(content)
        pieces, indexes, pages, bboxes, types = [], [], [], [], []
        for page_index in range(page_count):
            piece = f"page-{page_index}\n"
            pieces.append(piece)
            indexes.append([offset, offset + len(piece)])
            pages.append(page_index)
            bboxes.append([0, 0, 10, 10])
            types.append("text")
            offset += len(piece)
        content += "".join(pieces)
        self.bbox_list = [TextBbox(text="page-0\n", type="text", part_id="0", bbox=[0, 0, 10, 10], page=0)]
        return [
            Document(
                page_content=content,
                metadata={
                    "document_id": 7,
                    "bboxes": bboxes,
                    "pages": pages,
                    "indexes": indexes,
                    "types": types,
                },
            )
        ]


def test_auto_split_parses_chunks_and_offsets_metadata_and_images(tmp_path):
    pdf = tmp_path / "long.pdf"
    _write_pdf(str(pdf), 120)
    chunk_pages = []

    def factory(chunk_path, chunk_tmp_dir, image_url_builder, image_object_dir):
        with fitz.open(chunk_path) as chunk:
            chunk_pages.append(chunk.page_count)
        assert image_object_dir == "kb/1/images"
        return _FakeChunkLoader(chunk_path, chunk_tmp_dir, image_url_builder)

    wrapper = PdfAutoSplitLoader(
        loader_factory=factory,
        page_chunk_size=50,
        file_path=str(pdf),
        file_metadata={"document_id": 7},
        file_extension="pdf",
        tmp_dir=str(tmp_path / "work"),
        image_object_dir="kb/1/images",
        image_url_builder=lambda name: f"/images/{name}",
    )

    documents = wrapper.load()

    assert chunk_pages == [50, 50, 20]
    document = documents[0]
    assert document.metadata["pages"] == list(range(120))
    assert len(document.metadata["bboxes"]) == 120
    assert document.metadata["types"] == ["text"] * 120
    assert document.metadata["document_id"] == 7
    for start, end in document.metadata["indexes"]:
        assert document.page_content[start:end].startswith("page-")
    assert (
        document.page_content[document.metadata["indexes"][50][0] : document.metadata["indexes"][50][1]] == "page-0\n"
    )

    assert document.page_content.count("/images/p0_shared.png") == 1
    assert document.page_content.count("/images/p1_shared.png") == 1
    assert document.page_content.count("/images/p2_shared.png") == 1
    assert sorted(os.listdir(wrapper.local_image_dir)) == [
        "p0_shared.png",
        "p1_shared.png",
        "p2_shared.png",
    ]
    assert [item.page for item in wrapper.bbox_list] == [0, 50, 100]


class _DummyPipeline(BaseFilePipeline):
    @property
    def file_metadata(self) -> dict:
        return {}


def _pipeline(tmp_path, name):
    pipeline = _DummyPipeline(
        invoke_user_id=1,
        file_name=name,
        file_rule=SimpleNamespace(),
    )
    pipeline.local_file_path = str(tmp_path / name)
    pipeline.tmp_dir = str(tmp_path / "work")
    return pipeline


def test_pdf_loader_auto_splits_only_above_page_threshold(tmp_path):
    _write_pdf(str(tmp_path / "long.pdf"), 51)
    _write_pdf(str(tmp_path / "short.pdf"), 50)
    sentinel = object()

    long_pipeline = _pipeline(tmp_path, "long.pdf")
    long_pipeline._build_pdf_loader = lambda *args, **kwargs: sentinel
    assert isinstance(long_pipeline._init_pdf_loader(), PdfAutoSplitLoader)

    short_pipeline = _pipeline(tmp_path, "short.pdf")
    short_pipeline._build_pdf_loader = lambda *args, **kwargs: sentinel
    assert short_pipeline._init_pdf_loader() is sentinel
