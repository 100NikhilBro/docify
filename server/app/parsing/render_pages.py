import os

import pymupdf


def render_pdf_pages(pdf_path: str, output_dir: str) -> dict[str, str]:
    os.makedirs(output_dir, exist_ok=True)
    page_map = {}
    with pymupdf.open(pdf_path) as document:
        for page_num, page in enumerate(document, start=1):
            image_path = os.path.join(output_dir, f"page_{page_num}.png")
            # Save each raster before rendering the next page to bound memory use.
            page.get_pixmap(dpi=200).save(image_path)
            page_map[str(page_num)] = image_path

    return page_map
