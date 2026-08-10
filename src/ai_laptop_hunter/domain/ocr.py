"""OCR output with per-line confidence and no assumed content."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class OcrLine:
    """One text line recognized from a source image."""

    text: str
    confidence: float


@dataclass(frozen=True, slots=True)
class OcrDocument:
    """Text recognised from one or more images."""

    lines: tuple[OcrLine, ...]

    @property
    def text(self) -> str:
        """Return source order text for the evidence-first analyzer."""
        return "\n".join(line.text for line in self.lines)
