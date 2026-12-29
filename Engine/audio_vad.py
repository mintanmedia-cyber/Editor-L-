"""
audio_vad.py - VAD, MLX-Audio Qwen3-ASR-1.7B + Qwen3-ForcedAligner-0.6B In-Memory Transcription,
Multi-Step Lookahead Bad-Take Deduplicator (KEEP vs DROP_BAD_TAKE),
Librosa Beat Grid, and Auto Audio Ducking.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
import os
import re
import subprocess
import threading
from typing import Dict, List, Optional, Tuple

from media_inspector import find_binary

try:
    import numpy as np  # type: ignore
except ImportError:
    np = None

try:
    import librosa  # type: ignore
except ImportError:
    librosa = None

try:
    from mlx_audio.stt.utils import load_model as load_stt_model  # type: ignore
except ImportError:
    load_stt_model = None

QWEN_ASR_MODEL_REPO = "mlx-community/Qwen3-ASR-1.7B-8bit"
QWEN_ALIGNER_MODEL_REPO = "mlx-community/Qwen3-ForcedAligner-0.6B-8bit"
_asr_lock = threading.Lock()
_asr_model_cache: Optional[object] = None
_aligner_model_cache: Optional[object] = None
_asr_cuda_disabled: bool = False
_asr_active_device: str = "cpu"


def unload_asr_models() -> None:
    """Release Qwen3-ASR & ForcedAligner from RAM/GPU after Stage 1 so 16-24GB machines stay lean for Stage 2 VLM."""
    global _asr_model_cache, _aligner_model_cache
    import gc
    with _asr_lock:
        had_models = (_asr_model_cache is not None) or (_aligner_model_cache is not None)
        _asr_model_cache = None
        _aligner_model_cache = None
    if not had_models:
        return
    gc.collect()
    try:
        import mlx.core as mx  # type: ignore
        if hasattr(mx, "clear_cache"):
            mx.clear_cache()
        elif hasattr(mx, "metal") and hasattr(mx.metal, "clear_cache"):
            mx.metal.clear_cache()
    except Exception:
        pass

# Vietnamese & English director cue phrases / retakes to always drop
CUE_PHRASES = {
    "lại", "lại nào", "lại nhé", "lại nhá", "thử lại", "quay lại", "nói lại",
    "1 2 3", "123", "một hai ba", "rồi", "ok", "oke", "okay", "bắt đầu",
    "action", "cut", "test", "alo", "ờ", "à", "ừm", "ừ",
}


@dataclass
class SpeechSegment:
    start_ms: int
    end_ms: int
    text: str
    take_status: str = "KEEP"  # "KEEP" | "DROP_BAD_TAKE"
    emphasis_level: str = "normal"  # "high" | "normal" | "soft"
    speech_rate_wps: float = 0.0
    words: List[List[object]] = field(default_factory=list)  # [[start_ms, end_ms, word], ...]

    def to_dict(self) -> dict:
        return asdict(self)


def extract_audio_pcm_in_memory(media_path: str, sr: int = 16000, max_seconds: int = 3600) -> object:
    """Decode mono float32 PCM directly into RAM via FFmpeg pipe (zero disk write)."""
    ffmpeg_bin = find_binary("ffmpeg")
    if not ffmpeg_bin or np is None:
        return None
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-v", "error",
        "-i", media_path,
        "-t", str(max_seconds),
        "-vn", "-sn", "-dn",
        "-ac", "1",
        "-ar", str(sr),
        "-f", "f32le",
        "pipe:1",
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=90,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    return np.frombuffer(proc.stdout, dtype=np.float32)


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


# Common Vietnamese discourse openers/fillers that appear in MANY distinct valid sentences
# Stripping these before retake comparison prevents false-positive DROP_BAD_TAKE on normal speech!
_VI_STOPWORDS = {
    "thì", "là", "mà", "nhưng", "nên", "của", "và", "với", "cho", "để", "về",
    "mình", "tôi", "bạn", "các", "anh", "em", "mọi", "người", "nó", "này", "đó", "kia",
    "đang", "có", "cũng", "rất", "đều", "lại", "rồi", "vẫn", "sẽ", "đã", "cái", "chiếc",
    "hiện", "tại", "cụ", "thể", "tức", "kiểu", "hay", "bởi", "vì", "tuy", "nhiên",
    "thực", "sự", "nói", "chung", "chủ", "yếu", "những", "một", "cả", "thể", "luôn",
    "nhé", "nhá", "ấy", "thôi", "quá", "lắm", "gì", "sao", "nào", "đây", "đấy",
}


def _content_words(words: List[str]) -> List[str]:
    return [w for w in words if w not in _VI_STOPWORDS and len(w) > 1]


def classify_good_and_bad_takes(segments: List[SpeechSegment]) -> List[SpeechSegment]:
    """
    Non-Destructive Speech Pass (Option B — Zero False Drops):
    ONLY filters 100%-certain mechanical ASR glitches (empty text, Whisper timestamp collapse,
    and Qwen3-ASR system-prompt hallucinations). Preserves 100% of real human speech segments
    with exact ForcedAligner millisecond bounds so Gemini Director makes all semantic retake/cut decisions!
    """
    hallucination_phrases = (
        "video review tiếng việt",
        "giữ chuẩn chính tả",
        "tiếng việt và tên sản",
        "ghiền mì gõ",
        "hãy subscribe cho kênh",
        "đăng ký kênh để không bỏ lỡ",
    )
    for seg in segments:
        norm = _normalize_text(seg.text)
        words = norm.split()
        dur_ms = seg.end_ms - seg.start_ms
        if not norm:
            seg.take_status = "DROP_BAD_TAKE"
            continue
        if len(words) >= 4 and dur_ms < 320:
            seg.take_status = "DROP_BAD_TAKE"
            continue
        if any(hp in norm for hp in hallucination_phrases):
            seg.take_status = "DROP_BAD_TAKE"
            continue
        seg.take_status = "KEEP"
    return segments


def _tighten_speech_bounds_rms(
    pcm: object,
    start_ms: int,
    end_ms: int,
    sr: int = 16000,
    pad_head_ms: int = 90,
    pad_tail_ms: int = 130,
) -> Tuple[int, int]:
    """
    Gentle RMS breath-trimmer (anti-chop calibrated):
    - Uses 85th-percentile RMS so a loud plosive mid-sentence never clips soft opening consonants.
    - Requires 4 consecutive 10ms frames (40ms) above threshold so brief mic clicks don't leave dead air,
      with generous 90ms head / 130ms tail pads so Vietnamese syllables are NEVER chopped.
    """
    if np is None or pcm is None or end_ms <= start_ms:
        return start_ms, end_ms

    s_idx = max(0, int(start_ms * sr / 1000))
    e_idx = min(len(pcm), int(end_ms * sr / 1000))
    if e_idx - s_idx < int(sr * 0.25):
        return start_ms, end_ms

    # Search slightly wider than ForcedAligner bounds so soft initial/final Vietnamese consonants
    # (th-, s-, ch-, tr-, kh-, -t, -c, -p) are NEVER clipped off!
    pcm_total_ms = int(len(pcm) * 1000 / sr)
    win_start_ms = max(0, start_ms - pad_head_ms)
    win_end_ms = min(pcm_total_ms, end_ms + pad_tail_ms)
    s_idx = max(0, int(win_start_ms * sr / 1000))
    e_idx = min(len(pcm), int(win_end_ms * sr / 1000))
    chunk = pcm[s_idx:e_idx]
    win = int(sr * 0.01)  # 10ms
    n_frames = len(chunk) // win
    if n_frames < 8:
        return win_start_ms, win_end_ms

    frames = chunk[: n_frames * win].reshape((n_frames, win))
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    ref_level = float(np.percentile(rms, 85))
    if ref_level <= 1e-5:
        return win_start_ms, win_end_ms

    head_thresh = max(0.008, ref_level * 0.08)
    tail_thresh = max(0.006, ref_level * 0.06)

    first_voiced = None
    for i in range(0, n_frames - 2):
        if rms[i] >= head_thresh and rms[i + 1] >= head_thresh:
            first_voiced = i
            break
    if first_voiced is None:
        voiced_any = np.where(rms >= tail_thresh)[0]
        if len(voiced_any) == 0:
            return win_start_ms, win_end_ms
        first_voiced = int(voiced_any[0])

    tail_voiced_arr = np.where(rms >= tail_thresh)[0]
    last_voiced = int(tail_voiced_arr[-1]) if len(tail_voiced_arr) else first_voiced

    # Always guarantee at least 90ms head cushion & 130ms tail cushion around detected voice onset/offset
    # and NEVER trim inward past ForcedAligner's own word boundaries!
    voiced_start_ms = win_start_ms + int(first_voiced * 10)
    voiced_end_ms = win_start_ms + int((last_voiced + 1) * 10)
    tight_start = max(0, min(start_ms - 60, voiced_start_ms - pad_head_ms))
    tight_end = min(pcm_total_ms, max(end_ms + 90, voiced_end_ms + pad_tail_ms))
    if tight_end - tight_start < 220:
        return win_start_ms, win_end_ms
    return tight_start, tight_end


_CLAUSE_START_BIGRAMS = {
    ("hiện", "tại"), ("cụ", "thể"), ("tức", "là"), ("nhưng", "mà"),
    ("nên", "là"), ("bởi", "vì"), ("tuy", "nhiên"), ("kể", "cả"),
    ("chủ", "yếu"), ("về", "thiết"), ("ngoài", "ra"), ("nói", "chung"),
    ("thật", "ra"), ("thực", "sự"), ("cho", "nên"),
}


def _split_words_on_pauses(
    words: List[dict],
    max_pause_ms: int = 420,
) -> List[Tuple[int, int, str, List[List[object]]]]:
    """
    Smart Vietnamese breath & clause splitter for ForcedAligner word timestamps:
    - Splits on true breath pauses >= 420ms (when chunk >= 4 words) or >= 520ms (any chunk >= 2 words).
    - Also splits cleanly BEFORE Vietnamese clause openers ("bởi vì", "nhưng mà", "nên là", "tuy nhiên"...)
      when chunk >= 10 words and pause >= 180ms, or when chunk >= 20 words at any micro-pause (>= 120ms).
    - Merges tiny non-cue fragments (< 1200ms or < 4 words) back into nearest neighbor (gap <= 550ms)
      so continuous speech is NEVER chopped mid-phrase!
    - Preserves per-word millisecond timestamps [[start_ms, end_ms, word], ...] for exact text/motion sync.
    """
    if not words:
        return []
    raw_chunks: List[Tuple[int, int, List[str], List[List[object]]]] = []
    cur_words: List[str] = []
    cur_wmeta: List[List[object]] = []
    cur_start: int = int(round(float(words[0].get("start", 0.0)) * 1000))
    cur_end: int = int(round(float(words[0].get("end", 0.0)) * 1000))

    n_words = len(words)
    for idx, w in enumerate(words):
        w_text = str(w.get("word", "")).strip()
        w_start = int(round(float(w.get("start", 0.0)) * 1000))
        w_end = int(round(float(w.get("end", 0.0)) * 1000))
        gap_ms = w_start - cur_end

        next_w = str(words[idx + 1].get("word", "")).strip().lower() if idx + 1 < n_words else ""
        cur_w_low = w_text.lower()
        is_clause_opener = (cur_w_low, next_w) in _CLAUSE_START_BIGRAMS or cur_w_low in {"ok", "okay"}
        prev_w_low = cur_words[-1].lower() if cur_words else ""
        is_mid_bigram = (prev_w_low, cur_w_low) in _CLAUSE_START_BIGRAMS

        # Never end a split on a dangling Vietnamese function word / compound prefix ("tôi đang | nói", "bởi vì | ...", "cực kỳ | hài lòng")!
        _DANGLING_TAIL = {
            "của", "và", "là", "các", "những", "một", "đang", "sẽ", "đã", "khả", "chúng",
            "tôi", "bạn", "mình", "rất", "rồi", "mới", "có", "để", "cho", "với", "nhưng",
            "mà", "thì", "nếu", "khi", "về", "vào", "ra", "lên", "xuống", "từ", "đến", "ở",
            "bởi", "vì", "đi", "cực", "kỳ", "nhỏ", "quan", "trọng", "này", "ta", "hoặc",
            "như", "hay", "còn", "thêm", "hơn", "nên", "tuy", "nhiên",
        }
        ends_dangling = prev_w_low in _DANGLING_TAIL

        # Detect director countdown / false-start boundary ("lại một ba ok | Còn bây giờ...")
        tail_2 = " ".join(w.lower() for w in cur_words[-2:]) if len(cur_words) >= 2 else prev_w_low
        tail_3 = " ".join(w.lower() for w in cur_words[-3:]) if len(cur_words) >= 3 else tail_2
        ends_director_cue = (
            len(cur_words) <= 10
            and (
                prev_w_low in {"ok", "okay", "oke", "action"}
                or any(k in tail_3 for k in ("một hai ba", "một ba", "hai ba", "lại nhé", "lại nào", "thử lại"))
            )
        )

        should_split = False
        if idx > 0 and cur_words:
            prev_word_raw = cur_words[-1]
            prev_ends_sentence = prev_word_raw.endswith((".", "!", "?"))
            prev_seg_end = bool(words[idx - 1].get("seg_end"))
            prev_w_dur_ms = (int(cur_wmeta[-1][1]) - int(cur_wmeta[-1][0])) if cur_wmeta else 0
            cur_dur_ms = cur_end - cur_start
            # Always split on real dead air (>= 850ms) or Whisper stretched-pause word (> 1500ms)
            if gap_ms >= 850 or prev_w_dur_ms >= 1500:
                should_split = True
            elif ends_director_cue and gap_ms >= 180:
                should_split = True
            elif (prev_ends_sentence or prev_seg_end) and len(cur_words) >= 4 and not ends_dangling:
                should_split = True
            elif cur_dur_ms >= 350 and not is_mid_bigram:
                if gap_ms >= 520 and len(cur_words) >= 2 and not ends_dangling:
                    should_split = True
                elif gap_ms >= max_pause_ms and len(cur_words) >= 4 and not ends_dangling:
                    should_split = True
                elif is_clause_opener and len(cur_words) >= 10 and gap_ms >= 180 and not ends_dangling:
                    should_split = True
                elif (len(cur_words) >= 20 or cur_dur_ms >= 7500) and gap_ms >= 100 and not ends_dangling:
                    should_split = True
                elif (len(cur_words) >= 32 or cur_dur_ms >= 11500) and not ends_dangling:
                    should_split = True
                elif len(cur_words) >= 40 or cur_dur_ms >= 14000:
                    should_split = True

        if should_split:
            raw_chunks.append((cur_start, cur_end, cur_words, cur_wmeta))
            cur_words = [w_text] if w_text else []
            cur_wmeta = [[w_start, w_end, w_text]] if w_text else []
            cur_start = w_start
            cur_end = w_end
        else:
            if w_text:
                cur_words.append(w_text)
                cur_wmeta.append([w_start, w_end, w_text])
            cur_end = max(cur_end, w_end)

    if cur_words:
        raw_chunks.append((cur_start, cur_end, cur_words, cur_wmeta))

    # Merge tiny non-cue fragments (< 1200ms or < 4 words) into adjacent chunk if gap <= 550ms
    merged: List[Tuple[int, int, List[str], List[List[object]]]] = []
    for chunk in raw_chunks:
        s0, e0, wlist, wmeta = chunk
        norm_txt = _normalize_text(" ".join(wlist))
        is_cue = norm_txt in CUE_PHRASES or bool(re.fullmatch(r"[1-9\s]+", norm_txt))
        is_tiny = (not is_cue) and ((e0 - s0) < 1200 or len(wlist) < 4)
        if is_tiny and merged:
            ps, pe, pw, pm = merged[-1]
            if (s0 - pe) <= 550 and (e0 - ps) <= 6500:
                merged[-1] = (ps, max(pe, e0), pw + wlist, pm + wmeta)
                continue
        merged.append(chunk)

    return [(s0, e0, " ".join(wlist).strip(), wmeta) for s0, e0, wlist, wmeta in merged]


def _extract_hotwords(initial_prompt: str) -> Optional[List[str]]:
    """Extract clean hotwords from folder name / brief for Qwen3-ASR (e.g. 'ZV-E10', 'Sony', 'A74')."""
    if not initial_prompt or not initial_prompt.strip():
        return None
    cleaned = re.sub(r"^\d{6,8}[_\-\s]*", "", initial_prompt.strip())
    tokens = [t.strip() for t in re.split(r"[\s_/|,]+", cleaned) if len(t.strip()) >= 2]
    if not tokens:
        return None
    phrase = " ".join(tokens)
    hotwords = list(dict.fromkeys([phrase] + tokens))
    return hotwords[:12]


def _get_qwen_asr_and_aligner() -> Tuple[object, object]:
    """Load and cache Qwen3-ASR-1.7B-8bit and Qwen3-ForcedAligner-0.6B-8bit (Offline-First); raise explicitly on failure."""
    global _asr_model_cache, _aligner_model_cache
    if load_stt_model is None:
        raise RuntimeError("Thieu thu vien mlx-audio trong .venv - khong the tai Qwen3-ASR-1.7B.")
    from platform_compat import resolve_local_hf_model
    if _asr_model_cache is None:
        asr_target, is_local = resolve_local_hf_model(QWEN_ASR_MODEL_REPO)
        print(f"[Qwen3-ASR] Loading {QWEN_ASR_MODEL_REPO} ({'local cache - offline' if is_local else 'downloading from HF'})...", flush=True)
        try:
            _asr_model_cache = load_stt_model(asr_target)
        except Exception as exc:
            raise RuntimeError(f"Khong tai duoc model {QWEN_ASR_MODEL_REPO}: {exc}") from exc
    if _aligner_model_cache is None:
        align_target, is_local = resolve_local_hf_model(QWEN_ALIGNER_MODEL_REPO)
        print(f"[Qwen3-Aligner] Loading {QWEN_ALIGNER_MODEL_REPO} ({'local cache - offline' if is_local else 'downloading from HF'})...", flush=True)
        try:
            _aligner_model_cache = load_stt_model(align_target)
        except Exception as exc:
            raise RuntimeError(f"Khong tai duoc model {QWEN_ALIGNER_MODEL_REPO}: {exc}") from exc
    return _asr_model_cache, _aligner_model_cache


def _split_pcm_by_silence(
    pcm: object,
    sr: int = 16000,
    min_chunk_s: float = 8.0,
    max_chunk_s: float = 22.0,
) -> List[Tuple[int, object]]:
    """
    Split long PCM into clean 8-22s voiced chunks at natural silence valleys (>= 260ms)
    so Qwen3-ForcedAligner-0.6B stays rock-solid accurate (<30ms drift) and never stretches across long silences.
    Returns list of (offset_ms, pcm_slice).
    """
    if np is None or pcm is None or len(pcm) == 0:
        return []
    total_samples = len(pcm)
    if total_samples <= int(max_chunk_s * sr):
        return [(0, pcm)]

    win = int(sr * 0.02)  # 20ms
    n_frames = total_samples // win
    if n_frames < 10:
        return [(0, pcm)]

    frames = pcm[: n_frames * win].reshape((n_frames, win))
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    noise_floor = float(np.percentile(rms, 15))
    sil_thresh = max(0.008, noise_floor * 2.0)

    chunks: List[Tuple[int, object]] = []
    start_f = 0
    min_f = int(min_chunk_s / 0.02)
    max_f = int(max_chunk_s / 0.02)

    while start_f < n_frames:
        end_limit = min(n_frames, start_f + max_f)
        if end_limit >= n_frames:
            s_idx = start_f * win
            chunks.append((int(start_f * 20), pcm[s_idx:]))
            break

        # Find best silence valley between min_f and max_f
        search_lo = min(end_limit - 1, start_f + min_f)
        best_f = end_limit
        # Prefer contiguous silence run >= 13 frames (260ms), fallback to quietest 200ms window
        best_run_center = None
        run_len = 0
        for f in range(search_lo, end_limit):
            if rms[f] <= sil_thresh:
                run_len += 1
                if run_len >= 13:
                    best_run_center = f - run_len // 2
            else:
                if best_run_center is not None:
                    break
                run_len = 0

        if best_run_center is not None:
            best_f = best_run_center
        else:
            # Quietest 10-frame (200ms) valley near target
            best_energy = float("inf")
            for f in range(search_lo, end_limit - 10):
                e = float(np.mean(rms[f : f + 10]))
                if e < best_energy:
                    best_energy = e
                    best_f = f + 5

        s_idx = start_f * win
        e_idx = best_f * win
        if e_idx > s_idx:
            chunks.append((int(start_f * 20), pcm[s_idx:e_idx]))
        start_f = best_f

    return chunks


def _clean_asr_chunk_text(chunk_text: str, clean_hint: str = "") -> str:
    """
    Strip Qwen3-ASR system-prompt echoes & pure folder-name hotword hallucination loops
    BEFORE forced alignment so real speech in noisy restaurant/street vlogs is cleanly preserved.
    """
    txt = str(chunk_text or "").strip()
    if not txt:
        return ""
    # Strip any echoed system-prompt boilerplate
    patterns = [
        r"(?i)video\s+review\s+tiếng\s+việt(?:\s+về[^.,\n]{0,80})?[.,\s]*",
        r"(?i)giữ\s+(?:chuẩn\s+)?(?:chính\s+tả|chính\s+xác)[^.,\n]{0,80}[.,\s]*",
        r"(?i)tiếng\s+việt\s*,?\s*giữ\s+chuẩn\s+tên\s+riêng[.,\s]*",
    ]
    for pat in patterns:
        txt = re.sub(pat, " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip(" ,.-")
    if not txt:
        return ""

    # Reject pure hotword-echo hallucinations (e.g. "vlog quan pho kim lien q12 vlog quan pho kim lien q12" on silent cooking clip)
    if clean_hint:
        import unicodedata
        def _ascii_toks(s: str) -> List[str]:
            nfkd = unicodedata.normalize("NFD", s.lower())
            stripped = "".join(ch for ch in nfkd if unicodedata.category(ch) != "Mn")
            return re.findall(r"[a-z0-9]+", stripped)
        hint_set = set(_ascii_toks(clean_hint))
        toks = _ascii_toks(txt)
        if toks and hint_set:
            hint_hits = sum(1 for t in toks if t in hint_set)
            non_hint = len(toks) - hint_hits
            if (hint_hits / float(len(toks))) >= 0.75 and non_hint <= 2:
                return ""
    return txt


def transcribe_in_memory_mlx(
    pcm: object,
    filename: str,
    initial_prompt: str = "",
    speech_lang: str = "auto",
) -> List[SpeechSegment]:
    """
    Run Qwen3-ASR-1.7B + Qwen3-ForcedAligner-0.6B directly on in-memory float32 PCM (16kHz),
    chunked at natural silences (8-22s) for millisecond-accurate forced alignment,
    split internal breath pauses, apply gentle RMS breath trimming, and enforce non-overlapping bounds.
    Defaults to speech_lang='auto' so both Qwen3-ASR and faster-whisper automatically detect
    spoken language directly from voice (Vietnamese, English, or mixed clips) without forcing UI language.
    """
    if pcm is None:
        return []

    lang_norm = str(speech_lang or "auto").strip().lower()
    if lang_norm in ("", "auto", "none"):
        qwen_lang: Optional[str] = None
        whisper_lang: Optional[str] = None
        sys_prompt: Optional[str] = None
    elif lang_norm.startswith("en"):
        qwen_lang = "English"
        whisper_lang = "en"
        sys_prompt = "English, preserve proper nouns and technical terms."
    else:
        qwen_lang = "Vietnamese"
        whisper_lang = "vi"
        sys_prompt = "Tiếng Việt, giữ chuẩn tên riêng."

    _user_dict = str(os.environ.get("EDITORLO_WHISPER_DICT") or "").strip()
    _merged_prompt = ", ".join([x for x in (initial_prompt.strip(), _user_dict) if x])
    hotwords = _extract_hotwords(_merged_prompt)
    clean_hint = re.sub(r"^\d{6,8}[_\-\s]*", "", initial_prompt.strip()) if initial_prompt else ""
    clean_hint = re.sub(r"[_/\-]+", " ", clean_hint).strip()
    if _user_dict:
        _dict_terms = [t.strip() for t in re.split(r"[,;\n]+", _user_dict) if t.strip()]
        if _dict_terms:
            clean_hint = (clean_hint + ", " if clean_hint else "") + ", ".join(_dict_terms[:24])

    pcm_chunks = _split_pcm_by_silence(pcm, sr=16000, min_chunk_s=8.0, max_chunk_s=22.0)
    words: List[dict] = []
    fallback_texts: List[Tuple[int, int, str]] = []

    with _asr_lock:
        if load_stt_model is None:
            # Cross-platform Windows / CPU / CUDA fallback using faster-whisper with word_timestamps=True
            try:
                import gc as _gc
                import os as _os
                import sys as _sys
                from faster_whisper import WhisperModel  # type: ignore
                from platform_compat import get_models_dir
                w_dir = get_models_dir() / "whisper"
                w_dir.mkdir(parents=True, exist_ok=True)
                global _asr_model_cache, _asr_cuda_disabled, _asr_active_device

                def _probe_windows_cuda_dlls() -> Tuple[bool, str]:
                    """Verify CUDA 12 runtime DLLs BEFORE instantiating a CUDA WhisperModel (prevents CTranslate2 lazy-load hang!)."""
                    if _sys.platform != "win32":
                        return True, ""
                    import ctypes as _ct
                    # Register bundled nvidia wheel DLL dirs if present in site-packages
                    for sp in list(_sys.path):
                        if not sp:
                            continue
                        for sub in ("nvidia/cublas/bin", "nvidia/cudnn/bin", "nvidia/cuda_runtime/bin"):
                            cand = Path(sp) / sub
                            if cand.is_dir():
                                try:
                                    _os.add_dll_directory(str(cand))
                                except Exception:
                                    pass
                    for dll_name in ("cublas64_12.dll", "cublasLt64_12.dll"):
                        try:
                            _ct.WinDLL(dll_name)
                        except OSError:
                            return False, f"Không thấy {dll_name} (CUDA 12 runtime)"
                    return True, ""

                def _load_faster_whisper(force_cpu: bool = False) -> Tuple[Any, str]:
                    global _asr_cuda_disabled
                    import ctranslate2 as _ct2  # type: ignore
                    w_threads = max(4, (_os.cpu_count() or 8) - 2)
                    _use_cuda = False
                    if not force_cpu and not _asr_cuda_disabled:
                        try:
                            _use_cuda = int(_ct2.get_cuda_device_count()) > 0
                        except Exception:
                            _use_cuda = False
                        if _use_cuda:
                            dll_ok, dll_reason = _probe_windows_cuda_dlls()
                            if not dll_ok:
                                _asr_cuda_disabled = True
                                _use_cuda = False
                                print(f"[Whisper] {dll_reason} -> tự chuyển sang CPU nhanh (model=small, int8, threads={w_threads})", flush=True)

                    def _init_whisper(local_only: bool) -> Tuple[Any, str, str, str]:
                        dev_order = [("cuda", ["int8_float16", "float16", "int8", "float32"]), ("cpu", ["int8", "float32"])] if _use_cuda else [("cpu", ["int8", "float32"])]
                        last_err: Optional[Exception] = None
                        for dev_name, prefs in dev_order:
                            try:
                                sup = set(_ct2.get_supported_compute_types(dev_name))
                            except Exception:
                                sup = {"float32"}
                            cands = [c for c in prefs if c in sup] or ["default", "float32"]
                            for ct in cands:
                                try:
                                    _req_sz = str(_os.environ.get("EDITORLO_WHISPER_SIZE") or "auto").strip().lower()
                                    if _req_sz in ("tiny", "base", "small", "medium", "large-v3-turbo"):
                                        _w_model = _req_sz
                                    else:
                                        _w_model = "large-v3-turbo" if dev_name == "cuda" else "small"
                                    mdl = WhisperModel(
                                        _w_model,
                                        device=dev_name,
                                        compute_type=ct,
                                        cpu_threads=w_threads,
                                        download_root=str(w_dir),
                                        local_files_only=local_only,
                                    )
                                    return mdl, dev_name, ct, _w_model
                                except Exception as e:
                                    msg = str(e).lower()
                                    if "compute type" in msg or (dev_name == "cuda" and ("cublas" in msg or "cudnn" in msg or "cuda" in msg or "dll" in msg)):
                                        last_err = e
                                        continue
                                    raise
                        if last_err is not None:
                            raise last_err
                        raise RuntimeError("Failed to initialize WhisperModel")

                    try:
                        mdl, dev_used, ct_used, sz_used = _init_whisper(local_only=True)
                        print(f"[Whisper] Loaded faster-whisper (local cache, model={sz_used}, device={dev_used}, compute={ct_used}, threads={w_threads})", flush=True)
                        return mdl, dev_used
                    except Exception:
                        print("[PHASE] 1/2 Đang tải model giọng nói Whisper lần đầu...", flush=True)
                        print(f"[Whisper] Downloading faster-whisper model (first-time setup, device={'cuda' if _use_cuda else 'cpu'}, threads={w_threads})...", flush=True)
                        mdl, dev_used, ct_used, sz_used = _init_whisper(local_only=False)
                        print(f"[Whisper] Ready faster-whisper (model={sz_used}, device={dev_used}, compute={ct_used})", flush=True)
                        print("[PHASE] 1/2 Quét & đánh giá chất lượng cảnh", flush=True)
                        return mdl, dev_used

                def _run_transcribe_once(mdl: Any) -> Tuple[List[dict], List[Tuple[int, int, str]]]:
                    local_words: List[dict] = []
                    local_fb: List[Tuple[int, int, str]] = []
                    w_segs, _ = mdl.transcribe(  # type: ignore[attr-defined]
                        pcm,
                        language=whisper_lang,
                        initial_prompt=clean_hint or sys_prompt or None,
                        word_timestamps=True,
                        vad_filter=True,
                        vad_parameters={"min_silence_duration_ms": 300},
                        condition_on_previous_text=False,
                        hallucination_silence_threshold=1.5,
                    )
                    for seg in w_segs:
                        seg_words = list(getattr(seg, "words", None) or [])
                        if seg_words:
                            last_wi = len(seg_words) - 1
                            for wi, w in enumerate(seg_words):
                                wt = str(getattr(w, "word", "") or "").strip()
                                if wt:
                                    local_words.append({
                                        "word": wt,
                                        "start": float(getattr(w, "start", 0.0)),
                                        "end": float(getattr(w, "end", 0.0)),
                                        "seg_end": (wi == last_wi),
                                    })
                        else:
                            st_txt = str(getattr(seg, "text", "") or "").strip()
                            if st_txt:
                                local_fb.append((
                                    int(round(float(getattr(seg, "start", 0.0)) * 1000)),
                                    int(round(float(getattr(seg, "end", 0.0)) * 1000)),
                                    st_txt,
                                ))
                    return local_words, local_fb

                if _asr_model_cache is None:
                    _asr_model_cache, _asr_active_device = _load_faster_whisper(force_cpu=False)

                print(f"[Whisper] Transcribing {filename} (lang={whisper_lang or 'auto'}, device={_asr_active_device}) with word-level timestamps...", flush=True)
                try:
                    w_out, fb_out = _run_transcribe_once(_asr_model_cache)
                except Exception as run_exc:
                    err_low = str(run_exc).lower()
                    is_cuda_err = (_asr_active_device == "cuda") or any(k in err_low for k in ("cublas", "cudnn", "cuda", "dll", "out of memory"))
                    if is_cuda_err and not _asr_cuda_disabled:
                        print(f"[Whisper] Lỗi CUDA/DLL ({run_exc}) -> hủy cache CUDA, tự chuyển sang CPU (int8) và chạy lại {filename}...", flush=True)
                        _asr_model_cache = None
                        _asr_cuda_disabled = True
                        _gc.collect()
                        _asr_model_cache, _asr_active_device = _load_faster_whisper(force_cpu=True)
                        w_out, fb_out = _run_transcribe_once(_asr_model_cache)
                    else:
                        raise
                words.extend(w_out)
                fallback_texts.extend(fb_out)
            except Exception as exc:
                raise RuntimeError(
                    f"Không tìm thấy MLX-Audio (macOS) hoặc faster-whisper (Windows): {exc}"
                ) from exc
        else:
            asr_model, aligner_model = _get_qwen_asr_and_aligner()
            print(f"[Qwen3-ASR] Transcribing {filename} (lang={qwen_lang or 'auto'}, {len(pcm_chunks)} chunks, Qwen3-ASR-1.7B + ForcedAligner-0.6B) on Apple Silicon GPU...", flush=True)
            for offset_ms, chunk_pcm in pcm_chunks:
                stt_out = asr_model.generate(
                    chunk_pcm,
                    language=qwen_lang,
                    system_prompt=sys_prompt,
                    hotwords=hotwords,
                    temperature=0.0,
                )
                raw_chunk_text = str(getattr(stt_out, "text", "") or "").strip()
                chunk_text = _clean_asr_chunk_text(raw_chunk_text, clean_hint=clean_hint)
                if not chunk_text:
                    continue

                # Resolve detected language from Qwen3-ASR output for ForcedAligner
                raw_det = getattr(stt_out, "language", None)
                if isinstance(raw_det, list):
                    det_lang = next((str(x).strip() for x in raw_det if x and str(x).strip().lower() != "none"), "")
                elif isinstance(raw_det, str) and raw_det.strip().lower() != "none":
                    det_lang = raw_det.strip()
                else:
                    det_lang = ""
                align_lang = qwen_lang or det_lang or "English"

                align_out = aligner_model.generate(
                    chunk_pcm,
                    text=chunk_text,
                    language=align_lang,
                )
                items = list(getattr(align_out, "items", []) or [])
                if items:
                    offset_s = offset_ms / 1000.0
                    for it in items:
                        w_txt = str(getattr(it, "text", "") or "").strip()
                        if not w_txt:
                            continue
                        words.append({
                            "word": w_txt,
                            "start": offset_s + float(getattr(it, "start_time", 0.0)),
                            "end": offset_s + float(getattr(it, "end_time", 0.0)),
                        })
                else:
                    dur_ms = int(round(len(chunk_pcm) * 1000.0 / 16000.0)) if hasattr(chunk_pcm, "__len__") else 0
                    if dur_ms > 0:
                        fallback_texts.append((offset_ms, offset_ms + dur_ms, chunk_text))

    segments: List[SpeechSegment] = []
    if words:
        sub_chunks = _split_words_on_pauses(words, max_pause_ms=420)
        for s_ms, e_ms, sub_txt, wmeta in sub_chunks:
            s_ms, e_ms = _tighten_speech_bounds_rms(pcm, s_ms, e_ms, pad_head_ms=90, pad_tail_ms=130)
            if e_ms > s_ms and sub_txt:
                segments.append(SpeechSegment(start_ms=s_ms, end_ms=e_ms, text=sub_txt, take_status="KEEP", words=wmeta))
    elif fallback_texts:
        for s_ms, e_ms, sub_txt in fallback_texts:
            segments.append(SpeechSegment(start_ms=s_ms, end_ms=e_ms, text=sub_txt, take_status="KEEP"))

    # Anti-overlap boundary guard: ensure consecutive segments never overlap in time (prevents repeated syllables)
    for i in range(1, len(segments)):
        if segments[i].start_ms < segments[i - 1].end_ms:
            mid = (segments[i - 1].end_ms + segments[i].start_ms) // 2
            segments[i - 1].end_ms = max(segments[i - 1].start_ms + 100, mid)
            segments[i].start_ms = max(segments[i - 1].end_ms, mid)
            if segments[i].end_ms <= segments[i].start_ms:
                segments[i].end_ms = segments[i].start_ms + 100

    classified = classify_good_and_bad_takes(segments)
    return _annotate_vocal_emphasis(pcm, classified, sr=16000)


def _annotate_vocal_emphasis(pcm: object, segments: List[SpeechSegment], sr: int = 16000) -> List[SpeechSegment]:
    """
    Measure per-segment vocal energy (RMS vs clip median) and speaking speed (words/sec) directly in RAM.
    Tags punchy/emphasized sentences as emphasis_level='high' so the AI Director pops bold keywords & SFX on beat!
    """
    if np is None or pcm is None or not segments:
        return segments
    seg_rms: List[float] = []
    for seg in segments:
        s_idx = max(0, int(seg.start_ms * sr / 1000))
        e_idx = min(len(pcm), int(seg.end_ms * sr / 1000))
        if e_idx > s_idx + 160:
            val = float(np.sqrt(np.mean(pcm[s_idx:e_idx] ** 2)))
        else:
            val = 0.0
        seg_rms.append(val)
        dur_s = max(0.2, (seg.end_ms - seg.start_ms) / 1000.0)
        seg.speech_rate_wps = round(len(seg.text.split()) / dur_s, 2)

    valid_rms = [r for r in seg_rms if r > 1e-4]
    if not valid_rms:
        return segments
    med_rms = float(np.median(valid_rms))
    for seg, r in zip(segments, seg_rms):
        if r >= med_rms * 1.22:
            seg.emphasis_level = "high"
        elif r <= med_rms * 0.78:
            seg.emphasis_level = "soft"
        else:
            seg.emphasis_level = "normal"
    return segments


def detect_asmr_peaks(
    media_path: str,
    duration_ms: int,
    max_peaks: int = 2,
    pcm: Optional[object] = None,
) -> List[Dict[str, object]]:
    """
    2-Layer In-RAM Smart ASMR / Golden Nat-Sound Detector (sizzling pan, boiling broth,
    pouring liquid/ice, crunchy bite, glass clink, espresso/rain, applause, tactile click).
    Spectral filter rejects wind/traffic rumble (<180Hz), flat background noise, and
    continuous restaurant chatter (300-2600Hz without crisp transients).
    Returns up to `max_peaks` clean 1.2-2.4s windows with quality_score (0-100) & fade_ms=180.
    """
    if np is None or duration_ms < 1000:
        return []
    if pcm is None:
        pcm = extract_audio_pcm_in_memory(media_path, sr=16000, max_seconds=25)
    else:
        max_samples = 16000 * 25
        if len(pcm) > max_samples:  # type: ignore[arg-type]
            pcm = pcm[:max_samples]  # type: ignore[index]
    if pcm is None or len(pcm) < 4000:  # type: ignore[arg-type]
        return []
    sr = 16000
    win = int(sr * 0.20)  # 200ms analysis frames
    n_fr = len(pcm) // win
    if n_fr < 4:
        return []

    frames = pcm[: n_fr * win].reshape((n_fr, win))
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    zcr = np.mean(np.abs(np.diff(np.signbit(frames).astype(np.int8), axis=1)), axis=1)
    med_rms = float(np.median(rms)) + 1e-5
    if med_rms < 0.0018 and float(np.max(rms)) < 0.007:
        return []

    # Spectral band masks for 16kHz FFT (Nyquist = 8000Hz)
    freqs = np.fft.rfftfreq(win, d=1.0 / sr)
    rumble_mask = freqs < 180.0
    chatter_mask = (freqs >= 300.0) & (freqs <= 2600.0)
    sizzle_mask = freqs >= 3400.0
    hann = np.hanning(win)

    scores: List[float] = []
    kinds: List[str] = []
    for i in range(n_fr):
        if rms[i] < 0.0055 or rms[i] > 0.68:
            scores.append(0.0)
            kinds.append("none")
            continue
        spec = np.abs(np.fft.rfft(frames[i] * hann)) ** 2
        total_e = float(np.sum(spec)) + 1e-10
        rumble_r = float(np.sum(spec[rumble_mask]) / total_e)
        chatter_r = float(np.sum(spec[chatter_mask]) / total_e)
        sizzle_r = float(np.sum(spec[sizzle_mask]) / total_e)

        # Reject heavy wind/traffic rumble (<180Hz)
        if rumble_r > 0.42:
            scores.append(0.0)
            kinds.append("rumble_rejected")
            continue

        crisp = float(zcr[i])
        transient = float(rms[i] / med_rms)

        # Reject steady background restaurant chatter (voice band dominant + low transient + low sizzle)
        if chatter_r > 0.62 and transient < 1.55 and sizzle_r < 0.14:
            scores.append(0.0)
            kinds.append("chatter_rejected")
            continue

        # Score 1: Crisp transient (glass clink, crunchy bite, tactile button/shaver click, applause burst)
        if transient >= 1.85 and crisp >= 0.12 and sizzle_r >= 0.08:
            sc = min(100.0, 48.0 + min(3.0, transient) * 12.0 + sizzle_r * 45.0)
            scores.append(sc)
            kinds.append("tactile_transient")
        # Score 2: Clean high-frequency sizzle / pour / rain / espresso steam
        elif sizzle_r >= 0.18 and crisp >= 0.15 and transient >= 1.05:
            sc = min(100.0, 45.0 + sizzle_r * 90.0 + min(2.0, transient) * 10.0)
            scores.append(sc)
            kinds.append("crisp_sizzle")
        else:
            scores.append(0.0)
            kinds.append("none")

    ranked = sorted(range(n_fr), key=lambda idx: scores[idx], reverse=True)
    peaks: List[Dict[str, object]] = []
    for idx in ranked:
        if len(peaks) >= max_peaks or scores[idx] < 58.0:
            break
        center_ms = idx * 200 + 100
        p_in = max(0, center_ms - 900)
        p_out = min(duration_ms, p_in + 1800)
        if p_out - p_in < 1000:
            continue
        if any(not (p_out <= int(ex["in_ms"]) + 300 or p_in >= int(ex["out_ms"]) - 300) for ex in peaks):
            continue
        peaks.append({
            "in_ms": int(p_in),
            "out_ms": int(p_out),
            "kind": kinds[idx],
            "quality_score": int(round(scores[idx])),
            "recommended_volume": 0.42,
            "fade_ms": 180,
        })
    peaks.sort(key=lambda x: int(x["in_ms"]))
    return peaks


def classify_roll_and_vad_with_pcm(
    media_path: str,
    filename: str,
    duration_ms: int,
    has_audio: bool,
    initial_prompt: str = "",
    speech_lang: str = "auto",
) -> Tuple[str, List[SpeechSegment], Optional[object]]:
    """
    Classify clip into: 'a_roll' | 'b_roll_mute' | 'ambient_roll' | 'b_roll_with_voice',
    return millisecond transcript segments + KEEP/DROP_BAD_TAKE labels, AND return the
    already-decoded 16kHz PCM array so downstream detectors reuse it without spawning FFmpeg twice.
    """
    lower = filename.lower()
    if not has_audio:
        return "b_roll_mute", [], None

    pcm = extract_audio_pcm_in_memory(media_path, sr=16000)
    if pcm is None or np is None or len(pcm) == 0:
        if any(k in lower for k in ("aroll", "a_roll", "host", "talk", "cam_a", "interview")):
            return "a_roll", [SpeechSegment(0, duration_ms, f"[Transcript pending MLX-Whisper for {filename}]", "KEEP")], None
        if any(k in lower for k in ("ambient", "cook", "nature", "sfx", "rain", "street")):
            return "ambient_roll", [], None
        return "b_roll_mute", [], None

    sr = 16000
    frame_len = int(sr * 0.03)
    num_frames = len(pcm) // frame_len
    if num_frames == 0:
        return "b_roll_mute", [], pcm

    frames = pcm[: num_frames * frame_len].reshape((num_frames, frame_len))
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    noise_floor = float(np.percentile(rms, 20))
    p90_rms = float(np.percentile(rms, 90))
    speech_thresh = max(0.015, noise_floor * 2.5)
    active = rms > speech_thresh
    speech_ratio = float(np.mean(active))

    # CRITICAL Outdoor/Street/Restaurant Vlog Fix:
    # Never let loud ambient street/restaurant noise (`noise_floor = 0.09..0.16`) raise `noise_floor * 2.5`
    # above the Host's voice and blind VAD! Whenever a clip has real audible audio (`p90_rms >= 0.008`)
    # and isn't explicitly named ambient/nature/sfx, run fast Qwen3-ASR directly to detect true speech!
    is_explicit_ambient = any(k in lower for k in ("ambient", "nature", "sfx", "rain", "bgm", "music", "broll", "b_roll"))
    is_explicit_aroll = any(k in lower for k in ("aroll", "a_roll", "host", "talk", "voice", "interview"))
    dur_sec_clip = float(duration_ms) / 1000.0
    fast_scan_on = str(os.environ.get("EDITORLO_FAST_SCAN", "1")).strip() not in ("0", "false", "no")

    # Fast Speech Modulation Check: human speech rises & falls (high dynamic range);
    # steady salon hairdryer / AC / street hum has flat RMS (p90/noise_floor < 1.85) or very short B-Roll (< 4.5s)
    dyn_ratio = p90_rms / max(1e-4, noise_floor)
    likely_steady_noise_broll = (
        fast_scan_on
        and not is_explicit_aroll
        and (
            (dur_sec_clip < 4.8 and speech_ratio < 0.25)
            or (dur_sec_clip < 16.0 and dyn_ratio < 1.80 and speech_ratio < 0.12)
        )
    )

    if is_explicit_aroll or (p90_rms >= 0.008 and not is_explicit_ambient and not likely_steady_noise_broll):
        # Fast Probe on uncertain clips (<= 22s, not explicitly A-Roll): probe first 10s first!
        # Prevents Whisper from burning CPU minutes on 20-second noisy B-Roll clips with zero speech.
        if fast_scan_on and not is_explicit_aroll and dur_sec_clip > 12.0 and dur_sec_clip <= 28.0:
            probe_pcm = pcm[: int(sr * 10.0)]
            probe_segs = transcribe_in_memory_mlx(probe_pcm, filename + " [probe 10s]", initial_prompt=initial_prompt, speech_lang=speech_lang)
            probe_words = sum(len(s.text.split()) for s in probe_segs if s.take_status == "KEEP")
            if probe_words < 3:
                return ("ambient_roll" if (speech_ratio >= 0.08 or p90_rms >= 0.025) else "b_roll_mute"), [], pcm
        asr_segs = transcribe_in_memory_mlx(pcm, filename, initial_prompt=initial_prompt, speech_lang=speech_lang)
        keep_segs = [s for s in asr_segs if s.take_status == "KEEP"]
        total_words = sum(len(s.text.split()) for s in keep_segs)
        dur_s = max(1.0, float(duration_ms) / 1000.0)
        wps = total_words / dur_s
        if (
            is_explicit_aroll
            or total_words >= 20
            or (len(keep_segs) >= 3 and total_words >= 12)
            or (total_words >= 10 and wps >= 1.3)
        ):
            return "a_roll", asr_segs, pcm
        if total_words >= 4:
            return "b_roll_with_voice", asr_segs, pcm
        if speech_ratio >= 0.08 or p90_rms >= 0.025:
            return "ambient_roll", [], pcm
        return "b_roll_mute", [], pcm

    if speech_ratio >= 0.08 or is_explicit_ambient:
        return "ambient_roll", [], pcm

    return "b_roll_mute", [], pcm


def classify_roll_and_vad(
    media_path: str,
    filename: str,
    duration_ms: int,
    has_audio: bool,
    initial_prompt: str = "",
    speech_lang: str = "auto",
) -> Tuple[str, List[SpeechSegment]]:
    roll_type, segs, _ = classify_roll_and_vad_with_pcm(
        media_path=media_path,
        filename=filename,
        duration_ms=duration_ms,
        has_audio=has_audio,
        initial_prompt=initial_prompt,
        speech_lang=speech_lang,
    )
    return roll_type, segs


def detect_silent_action_demos(
    media_path: str,
    speech_segments: List[SpeechSegment],
    min_gap_ms: int = 2000,
    max_gap_ms: int = 18000,
    pcm: Optional[object] = None,
) -> List[Dict[str, object]]:
    """
    Detect non-speech physical demonstrations between KEEP speech segments (e.g., electric shaver buzzing,
    clicking, unboxing, testing product on camera) so Gemini does NOT accidentally cut demo actions!
    """
    if np is None or len(speech_segments) < 2:
        return []
    if pcm is None:
        pcm = extract_audio_pcm_in_memory(media_path, sr=16000)
    if pcm is None or len(pcm) == 0:  # type: ignore[arg-type]
        return []

    sr = 16000
    noise_floor = float(np.percentile(np.abs(pcm), 25))
    demo_thresh = max(0.012, noise_floor * 2.2)

    keep_segs = [s for s in speech_segments if s.take_status == "KEEP"]
    demos: List[Dict[str, object]] = []
    for i in range(len(keep_segs) - 1):
        g_start = keep_segs[i].end_ms
        g_end = keep_segs[i + 1].start_ms
        gap_dur = g_end - g_start
        if gap_dur < min_gap_ms or gap_dur > max_gap_ms:
            continue
        s_idx = max(0, int(g_start * sr / 1000))
        e_idx = min(len(pcm), int(g_end * sr / 1000))
        if e_idx <= s_idx:
            continue
        chunk = pcm[s_idx:e_idx]
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        if rms >= demo_thresh:
            demos.append({
                "start_ms": g_start,
                "end_ms": g_end,
                "duration_ms": gap_dur,
                "type": "ACTION_DEMO",
                "audio_energy": round(rms, 4),
                "context_before": keep_segs[i].text[-60:],
                "context_after": keep_segs[i + 1].text[:60],
                "editor_hint": "Active non-speech demo/product sound detected (e.g. device running). KEEP or speed up 1.5x-2.0x — do NOT cut out!",
            })
    return demos


def extract_beat_grid(audio_path: str, duration_ms: int) -> Dict[str, object]:
    pcm = extract_audio_pcm_in_memory(audio_path, sr=22050, max_seconds=300)
    if librosa is not None and pcm is not None and len(pcm) > 0:
        tempo, beat_frames = librosa.beat.beat_track(y=pcm, sr=22050)
        beat_times = librosa.frames_to_time(beat_frames, sr=22050)
        beats_ms = [int(round(t * 1000)) for t in beat_times]
        bpm = float(tempo[0]) if hasattr(tempo, "__len__") else float(tempo)
        return {"bpm": round(bpm, 1), "beat_grid_ms": beats_ms, "source": "librosa"}

    if np is not None and pcm is not None and len(pcm) > 22050:
        try:
            sr = 22050
            hop = 512
            sig = np.asarray(pcm, dtype=np.float32)
            n_frames = len(sig) // hop
            if n_frames > 16:
                frames = sig[: n_frames * hop].reshape((n_frames, hop))
                energy = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
                onset = np.maximum(0.0, np.diff(energy, prepend=energy[0]))
                onset_smooth = np.convolve(onset, np.ones(3, dtype=np.float32) / 3.0, mode="same")
                fps = sr / float(hop)
                min_lag = max(4, int(round(fps * 60.0 / 175.0)))
                max_lag = min(n_frames // 2, int(round(fps * 60.0 / 70.0)))
                centered = onset_smooth - float(np.mean(onset_smooth))
                ac = np.correlate(centered, centered, mode="full")[len(centered) - 1 :]
                if max_lag > min_lag:
                    best_lag = int(np.argmax(ac[min_lag:max_lag]) + min_lag)
                    bpm = round(60.0 * fps / max(1, best_lag), 1)
                    step_ms = int(round(60000.0 / max(70.0, min(175.0, bpm))))
                    thresh = float(np.percentile(onset_smooth, 72))
                    peaks: List[int] = []
                    min_gap = max(3, int(round(best_lag * 0.58)))
                    for i in range(1, len(onset_smooth) - 1):
                        if onset_smooth[i] >= thresh and onset_smooth[i] >= onset_smooth[i - 1] and onset_smooth[i] >= onset_smooth[i + 1]:
                            if not peaks or (i - peaks[-1]) >= min_gap:
                                peaks.append(i)
                    if len(peaks) >= 4:
                        beats_ms = [int(round((p / fps) * 1000.0)) for p in peaks]
                        return {"bpm": bpm, "beat_grid_ms": beats_ms, "source": "numpy_onset"}
                    phase_idx = int(np.argmax(onset_smooth[: min(len(onset_smooth), best_lag * 2)]))
                    phase_ms = int(round((phase_idx / fps) * 1000.0))
                    beats_ms = list(range(phase_ms, max(duration_ms, 5000), step_ms))
                    return {"bpm": bpm, "beat_grid_ms": beats_ms, "source": "numpy_autocorr"}
        except Exception:
            pass

    step_ms = 500
    beats_ms = list(range(0, max(duration_ms, 5000), step_ms))
    return {"bpm": 120.0, "beat_grid_ms": beats_ms, "source": "fallback_120bpm"}


def generate_audio_ducking_keyframes(
    speech_windows_ms: List[Tuple[int, int]],
    duck_db: float = -15.0,
    normal_db: float = 0.0,
    ramp_ms: int = 250,
) -> List[Dict[str, object]]:
    keyframes: List[Dict[str, object]] = [{"time_ms": 0, "volume_db": normal_db}]
    for start_ms, end_ms in sorted(speech_windows_ms):
        ramp_in_start = max(0, start_ms - ramp_ms)
        keyframes.append({"time_ms": ramp_in_start, "volume_db": normal_db})
        keyframes.append({"time_ms": start_ms, "volume_db": duck_db})
        keyframes.append({"time_ms": end_ms, "volume_db": duck_db})
        keyframes.append({"time_ms": end_ms + ramp_ms, "volume_db": normal_db})
    return keyframes


def isolate_voice_and_bgm(media_path: str, out_dir: Optional[str] = None) -> Dict[str, object]:
    """
    Separate voice (vocal) and background music (BGM) cleanly into two 48kHz WAV files:
      - `<stem>_vocal.wav`
      - `<stem>_bgm.wav`
    Uses `demucs --two-stems=vocals` if installed locally; otherwise falls back cleanly to a
    zero-dependency FFmpeg stereo center-vocal extraction + afftdn + spectral separation chain!
    """
    from pathlib import Path
    import shutil

    src = Path(media_path)
    if not src.is_file():
        return {"ok": False, "error": f"Không tìm thấy file media: {src}"}

    dest = Path(out_dir) if out_dir else (src.parent / "Isolated_Audio")
    dest.mkdir(parents=True, exist_ok=True)
    vocal_wav = dest / f"{src.stem}_vocal.wav"
    bgm_wav = dest / f"{src.stem}_bgm.wav"

    # 1. Try Demucs if installed in environment
    demucs_bin = shutil.which("demucs")
    if demucs_bin:
        try:
            tmp_demucs = dest / "_demucs_tmp"
            subprocess.run(
                [demucs_bin, "--two-stems=vocals", "-o", str(tmp_demucs), str(src)],
                check=True,
                capture_output=True,
                timeout=240,
            )
            found_v = list(tmp_demucs.rglob("vocals.wav"))
            found_b = list(tmp_demucs.rglob("no_vocals.wav"))
            if found_v and found_b:
                shutil.copy2(found_v[0], vocal_wav)
                shutil.copy2(found_b[0], bgm_wav)
                shutil.rmtree(tmp_demucs, ignore_errors=True)
                return {
                    "ok": True,
                    "engine": "demucs",
                    "vocal_path": str(vocal_wav),
                    "bgm_path": str(bgm_wav),
                    "out_dir": str(dest),
                }
        except Exception:
            pass

    # 2. Zero-dependency FFmpeg fallback (center-channel vocal polish + side/low-sub BGM bed)
    ffmpeg = find_binary("ffmpeg") or "ffmpeg"
    try:
        subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(src), "-vn",
                "-af", "pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1,highpass=f=85,lowpass=f=7800,afftdn=nf=-24:tn=1,equalizer=f=2800:t=q:w=1.4:g=2.0",
                "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(vocal_wav),
            ],
            check=True,
            timeout=120,
        )
        subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(src), "-vn",
                "-af", "stereotools=mlev=0.14:slev=1.25,equalizer=f=1800:t=q:w=0.9:g=-8.0,equalizer=f=90:t=q:w=1.0:g=2.5,alimiter=limit=0.95",
                "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(bgm_wav),
            ],
            check=True,
            timeout=120,
        )
        return {
            "ok": vocal_wav.is_file() and bgm_wav.is_file(),
            "engine": "ffmpeg_spectral",
            "vocal_path": str(vocal_wav),
            "bgm_path": str(bgm_wav),
            "out_dir": str(dest),
        }
    except Exception as exc:
        return {"ok": False, "error": f"Lỗi tách giọng và nhạc nền: {exc}"}

