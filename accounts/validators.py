from pathlib import Path

from django.core.exceptions import ValidationError
from PIL import Image


ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB


def validate_image_file(file_obj):
    """Validate uploaded image extension, size, and integrity."""
    if not file_obj:
        return

    ext = Path(file_obj.name).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError('Unsupported image format. Please upload JPG, PNG, or WebP.')

    if file_obj.size > MAX_IMAGE_SIZE_BYTES:
        raise ValidationError('Image file size must be 5 MB or smaller.')

    try:
        file_obj.seek(0)
        img = Image.open(file_obj)
        img.verify()
        file_obj.seek(0)
    except Exception as exc:
        raise ValidationError('Uploaded file is not a valid image.') from exc
