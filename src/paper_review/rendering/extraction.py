"""Static Phase 2 extraction diagnostic renderer."""

import os
import shutil
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from paper_review.models import ExtractionRunRecord
from paper_review.storage.document_store import stable_path_slug


class ExtractionRenderer:
    """Render compact, escaped extraction diagnostics for direct file access."""

    def __init__(self, template_directory: Path, preview_characters: int) -> None:
        self.environment = Environment(
            loader=FileSystemLoader(template_directory),
            autoescape=select_autoescape(enabled_extensions=("html",)),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.template_directory = template_directory
        self.preview_characters = preview_characters

    def render(self, record: ExtractionRunRecord, report_directory: Path) -> Path:
        """Write index, CSS, and per-paper section previews."""
        papers = report_directory / "papers"
        assets = report_directory / "assets"
        papers.mkdir(parents=True, exist_ok=True)
        assets.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.template_directory / "style.css", assets / "style.css")
        entries: list[dict[str, object]] = []
        template = self.environment.get_template("extraction_paper.html")
        for item in record.successful:
            filename = f"{stable_path_slug(item.document.stable_id)}.html"
            document_link = os.path.relpath(item.document_path, papers)
            previews = [
                {"section": section, "preview": section.text[: self.preview_characters]}
                for section in item.document.sections
            ]
            (papers / filename).write_text(
                template.render(item=item, previews=previews, document_link=document_link),
                encoding="utf-8",
            )
            main_types = sorted(
                {
                    section.section_type.value
                    for section in item.document.sections
                    if section.section_type.value != "other"
                }
            )
            entries.append({"item": item, "filename": filename, "main_types": main_types})
        index = report_directory / "index.html"
        index.write_text(
            self.environment.get_template("extraction_index.html").render(
                record=record, entries=entries
            ),
            encoding="utf-8",
        )
        return index
