from __future__ import annotations

import logging
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image, ImageFilter

logger = logging.getLogger(__name__)

_ANALYSIS_SIZE = (256, 256)
_FACE_REGION_TOP = 0.05
_FACE_REGION_BOTTOM = 0.45
_FACE_REGION_LEFT = 0.25
_FACE_REGION_RIGHT = 0.75


def _load_image(path: str) -> Image.Image | None:
    try:
        return Image.open(path).convert("RGB")
    except Exception as exc:
        logger.warning("Cannot load image %s: %s", path, exc)
        return None


def _histogram_correlation(hist_a: np.ndarray, hist_b: np.ndarray) -> float:
    a = hist_a.astype(np.float64)
    b = hist_b.astype(np.float64)
    a_mean = a - a.mean()
    b_mean = b - b.mean()
    num = np.sum(a_mean * b_mean)
    denom = np.sqrt(np.sum(a_mean ** 2) * np.sum(b_mean ** 2))
    if denom < 1e-10:
        return 1.0 if np.allclose(a, b) else 0.0
    return float(np.clip(num / denom, 0.0, 1.0))


def _structural_similarity(img_a: Image.Image, img_b: Image.Image) -> float:
    """SSIM approximation using luminance, contrast, and structure comparison."""
    a = np.array(img_a.resize(_ANALYSIS_SIZE).convert("L"), dtype=np.float64)
    b = np.array(img_b.resize(_ANALYSIS_SIZE).convert("L"), dtype=np.float64)

    c1 = (0.01 * 255) ** 2
    c2 = (0.03 * 255) ** 2

    mu_a, mu_b = a.mean(), b.mean()
    sigma_a_sq = a.var()
    sigma_b_sq = b.var()
    sigma_ab = ((a - mu_a) * (b - mu_b)).mean()

    luminance = (2 * mu_a * mu_b + c1) / (mu_a ** 2 + mu_b ** 2 + c1)
    contrast = (2 * np.sqrt(sigma_a_sq) * np.sqrt(sigma_b_sq) + c2) / (sigma_a_sq + sigma_b_sq + c2)
    structure = (sigma_ab + c2 / 2) / (np.sqrt(sigma_a_sq) * np.sqrt(sigma_b_sq) + c2 / 2)

    return float(np.clip(luminance * contrast * structure, 0.0, 1.0))


def _color_histogram(img: Image.Image, bins: int = 64) -> np.ndarray:
    """Extract normalized color histogram in LAB-approximated space."""
    small = img.resize(_ANALYSIS_SIZE)
    arr = np.array(small, dtype=np.float64) / 255.0
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    l_channel = 0.2126 * r + 0.7152 * g + 0.0722 * b
    a_channel = r - g
    b_channel = (r + g) / 2 - b

    hist_l = np.histogram(l_channel, bins=bins, range=(0, 1))[0]
    hist_a = np.histogram(a_channel, bins=bins, range=(-1, 1))[0]
    hist_b = np.histogram(b_channel, bins=bins, range=(-1, 1))[0]

    combined = np.concatenate([hist_l, hist_a, hist_b]).astype(np.float64)
    total = combined.sum()
    if total > 0:
        combined /= total
    return combined


def _edge_map(img: Image.Image) -> np.ndarray:
    """Sobel-like edge detection for structural layout comparison."""
    gray = img.resize(_ANALYSIS_SIZE).convert("L")
    edges = gray.filter(ImageFilter.FIND_EDGES)
    return np.array(edges, dtype=np.float64) / 255.0


def _crop_face_region(img: Image.Image) -> Image.Image:
    w, h = img.size
    left = int(w * _FACE_REGION_LEFT)
    upper = int(h * _FACE_REGION_TOP)
    right = int(w * _FACE_REGION_RIGHT)
    lower = int(h * _FACE_REGION_BOTTOM)
    return img.crop((left, upper, right, lower))


class DriftDetector:
    """Visual drift detection using PIL-based SSIM, histogram correlation,
    and edge structure comparison."""

    def __init__(self, threshold: float = 0.3):
        self.threshold = threshold

    def check_visual_similarity(self, frame_a: str, frame_b: str) -> float:
        """SSIM-based visual similarity between two frames. Returns 0-1 (1 = identical)."""
        if not Path(frame_a).exists() or not Path(frame_b).exists():
            logger.warning("Cannot check similarity, file(s) missing: %s, %s", frame_a, frame_b)
            return 0.0

        img_a = _load_image(frame_a)
        img_b = _load_image(frame_b)
        if img_a is None or img_b is None:
            return 0.0

        ssim_score = _structural_similarity(img_a, img_b)

        hist_a = _color_histogram(img_a)
        hist_b = _color_histogram(img_b)
        hist_score = _histogram_correlation(hist_a, hist_b)

        return 0.6 * ssim_score + 0.4 * hist_score

    def check_character_identity(self, frame_path: str, character_ref_paths: list[str]) -> float:
        """Compare face-region histograms between generated frame and character references."""
        frame_img = _load_image(frame_path)
        if frame_img is None or not character_ref_paths:
            return 0.0

        frame_face = _crop_face_region(frame_img)
        frame_hist = _color_histogram(frame_face)

        scores = []
        for ref_path in character_ref_paths:
            ref_img = _load_image(ref_path)
            if ref_img is None:
                continue
            ref_face = _crop_face_region(ref_img)
            ref_hist = _color_histogram(ref_face)
            scores.append(_histogram_correlation(frame_hist, ref_hist))

        return sum(scores) / len(scores) if scores else 0.0

    def check_style_consistency(self, frame_path: str, style_ref_paths: list[str]) -> float:
        """Color palette distribution comparison using LAB histograms."""
        frame_img = _load_image(frame_path)
        if frame_img is None or not style_ref_paths:
            return 0.0

        frame_hist = _color_histogram(frame_img)
        scores = []
        for ref_path in style_ref_paths:
            ref_img = _load_image(ref_path)
            if ref_img is None:
                continue
            ref_hist = _color_histogram(ref_img)
            scores.append(_histogram_correlation(frame_hist, ref_hist))

        return sum(scores) / len(scores) if scores else 0.0

    def compute_phash_similarity(self, frame_a: str, frame_b: str) -> float:
        """Perceptual hash similarity (0–1, 1 = identical) using imagehash.phash Hamming distance."""
        if not Path(frame_a).exists() or not Path(frame_b).exists():
            logger.warning("Cannot compute phash, file(s) missing: %s, %s", frame_a, frame_b)
            return 0.0
        img_a = _load_image(frame_a)
        img_b = _load_image(frame_b)
        if img_a is None or img_b is None:
            return 0.0
        h1 = imagehash.phash(img_a)
        h2 = imagehash.phash(img_b)
        dist = h1 - h2
        max_bits = 64.0
        return float(np.clip(1.0 - dist / max_bits, 0.0, 1.0))

    def check_environment_consistency(self, frame_a: str, frame_b: str) -> float:
        """Edge-based structural layout comparison for background drift."""
        img_a = _load_image(frame_a)
        img_b = _load_image(frame_b)
        if img_a is None or img_b is None:
            return 0.0

        edges_a = _edge_map(img_a)
        edges_b = _edge_map(img_b)

        flat_a = edges_a.flatten()
        flat_b = edges_b.flatten()
        return float(_histogram_correlation(flat_a, flat_b))

    def detect_drift(
        self,
        current_frame: str,
        reference_frame: str,
        character_refs: list[str] | None = None,
        style_refs: list[str] | None = None,
    ) -> dict[str, float]:
        scores: dict[str, float] = {}

        scores["visual_similarity"] = self.check_visual_similarity(current_frame, reference_frame)
        scores["environment_consistency"] = self.check_environment_consistency(current_frame, reference_frame)

        if character_refs:
            scores["character_identity"] = self.check_character_identity(current_frame, character_refs)

        if style_refs:
            scores["style_consistency"] = self.check_style_consistency(current_frame, style_refs)

        overall = sum(scores.values()) / max(len(scores), 1)
        scores["overall_drift"] = round(1.0 - overall, 3)

        return scores

    def needs_refresh(self, drift_scores: dict[str, float]) -> bool:
        return drift_scores.get("overall_drift", 0) > self.threshold

    def get_warnings(self, drift_scores: dict[str, float]) -> list[str]:
        warnings: list[str] = []
        if drift_scores.get("visual_similarity", 1) < 0.5:
            warnings.append("visual_similarity_low")
        if drift_scores.get("character_identity", 1) < 0.6:
            warnings.append("character_identity_mismatch")
        if drift_scores.get("style_consistency", 1) < 0.6:
            warnings.append("style_drift_detected")
        if drift_scores.get("environment_consistency", 1) < 0.5:
            warnings.append("environment_drift_detected")
        return warnings


class CLIPDriftDetector(DriftDetector):
    """Enhanced drift detection using CLIP embeddings when available."""

    def __init__(self, threshold: float = 0.3):
        super().__init__(threshold)
        self._clip_model = None
        self._clip_processor = None
        self._clip_device = None
        self._clip_available = False
        self._init_clip()

    def _init_clip(self) -> None:
        try:
            import torch
            from transformers import CLIPModel, CLIPProcessor
        except ImportError as exc:
            logger.info("CLIP dependencies not available: %s", exc)
            self._clip_available = False
            return
        try:
            model_id = "openai/clip-vit-base-patch32"
            self._clip_processor = CLIPProcessor.from_pretrained(model_id)
            self._clip_model = CLIPModel.from_pretrained(model_id)
            self._clip_model.eval()
            self._clip_device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
            self._clip_model.to(self._clip_device)
            self._clip_available = True
            logger.info("CLIP ViT loaded for drift detection")
        except Exception as exc:
            logger.warning("Failed to initialize CLIP: %s", exc)
            self._clip_model = None
            self._clip_processor = None
            self._clip_available = False

    def _clip_cosine_similarity(self, frame_a: str, frame_b: str) -> float:
        import torch

        img_a = _load_image(frame_a)
        img_b = _load_image(frame_b)
        if img_a is None or img_b is None:
            return 0.0
        assert self._clip_processor is not None and self._clip_model is not None
        proc_out = self._clip_processor(images=[img_a, img_b], return_tensors="pt", padding=True)
        pixel_values = proc_out["pixel_values"].to(self._clip_device)
        with torch.no_grad():
            emb = self._clip_model.get_image_features(pixel_values=pixel_values)
            emb = emb / emb.norm(dim=-1, keepdim=True)
        sim = (emb[0] @ emb[1]).item()
        return float(np.clip((sim + 1.0) / 2.0, 0.0, 1.0))

    def check_visual_similarity(self, frame_a: str, frame_b: str) -> float:
        if self._clip_available and self._clip_model is not None and self._clip_processor is not None:
            if not Path(frame_a).exists() or not Path(frame_b).exists():
                logger.warning("Cannot check CLIP similarity, file(s) missing: %s, %s", frame_a, frame_b)
                return 0.0
            try:
                return self._clip_cosine_similarity(frame_a, frame_b)
            except Exception as exc:
                logger.warning("CLIP visual similarity failed, using PIL fallback: %s", exc)
        return super().check_visual_similarity(frame_a, frame_b)
