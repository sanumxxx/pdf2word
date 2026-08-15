"""run marker on a pdf."""

from pathlib import Path


def run_ocr(pdf_path: Path, page_range: str | None) -> tuple[str, dict]:
    from marker.config.parser import ConfigParser
    from marker.converters.pdf import PdfConverter
    from marker.models import create_model_dict
    from marker.output import text_from_rendered

    config = {
        "output_format": "markdown",
        # re-ocr lines when the pdf text layer is broken or incomplete
        "format_lines": True,
    }
    if page_range:
        config["page_range"] = page_range

    parser = ConfigParser(config)
    converter = PdfConverter(
        config=parser.generate_config_dict(),
        artifact_dict=create_model_dict(),
        processor_list=parser.get_processors(),
        renderer=parser.get_renderer(),
        llm_service=parser.get_llm_service(),
    )
    rendered = converter(str(pdf_path))
    markdown, _, images = text_from_rendered(rendered)
    return markdown, images
