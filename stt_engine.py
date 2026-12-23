"""
VARNA - Offline Speech-to-Text Engine
Provides fully offline STT using either Whisper or Vosk.

Supported engines:
  - faster-whisper: Higher accuracy, requires more resources (~1-2s latency)
  - vosk: Lower latency (<500ms), lightweight, works well on CPU

Performance modes:
  - ultra_fast: Whisper tiny model, lowest latency
  - balanced: Whisper base model, good balance (default)
  - accuracy: Whisper small model, best accuracy

Dynamic switching:
  - Auto-switches to tiny model when CPU > 70%

Hybrid Confidence Switching (v2.2):
  - Captures Whisper confidence (avg token probability)
  - If confidence < threshold, re-runs with alternate model
  - 80% commands ultra fast, 20% complex auto-corrected

Usage:
    from stt_engine import create_stt_engine
    engine = create_stt_engine("whisper")  # or "vosk"
    text = engine.transcribe(audio_data)
"""

import json
import os
import sys
import io
import wave
import tempfile
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from enum import Enum
from utils.config import load_config as _load_config
from utils.logger import get_logger
from utils.paths import is_frozen, resource_path, user_data_path

log = get_logger(__name__)

_REPO_PREFIX = "models--Systran--faster-whisper-"


class PerformanceMode(Enum):
    """STT performance modes."""
    ULTRA_FAST = "ultra_fast"   # Whisper tiny
    BALANCED = "balanced"       # Whisper base (default)
    ACCURACY = "accuracy"       # Whisper small


# Performance mode to Whisper model mapping
_MODE_MODEL_MAP = {
    PerformanceMode.ULTRA_FAST: "tiny",
    PerformanceMode.BALANCED: "base",
    PerformanceMode.ACCURACY: "small",
}


@dataclass
class TranscriptionResult:
    """Result of transcription with confidence."""
    text: str
    confidence: float  # 0.0-1.0
    model_used: str
    was_fallback: bool = False


def _model_roots() -> list[Path]:
    """Folders that may hold Whisper models, in order of preference."""
    roots = [resource_path("models", "whisper"), user_data_path("models", "whisper")]
    if is_frozen():
        # VARNA 2.3 downloaded models next to the executable.
        roots.append(Path(sys.executable).parent / "models" / "whisper")
    return list(dict.fromkeys(roots))


def find_local_model(name: str) -> Path | None:
    """Return the folder of an already downloaded model, or None."""
    for root in _model_roots():
        plain = root / name
        snapshots = root / f"{_REPO_PREFIX}{name}" / "snapshots"
        candidates = [plain] + (sorted(snapshots.iterdir()) if snapshots.is_dir() else [])
        for folder in candidates:
            if (folder / "model.bin").is_file() and (folder / "config.json").is_file():
                return folder
    return None


def _get_cpu_usage() -> float:
    """Get current CPU usage percentage."""
    try:
        import psutil
        return psutil.cpu_percent(interval=0.1)
    except ImportError:
        return 0.0
    except Exception:
        return 0.0


class STTEngine(ABC):
    """Abstract base class for speech-to-text engines."""

    @abstractmethod
    def transcribe(self, audio_data) -> str | None:
        """
        Transcribe audio data to text.

        Args:
            audio_data: Raw audio bytes or speech_recognition AudioData object.

        Returns:
            Transcribed text (lowercase, stripped) or None on failure.
        """
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Check if the engine is properly initialized."""
        pass


class WhisperEngine(STTEngine):
    """
    Offline STT using faster-whisper (CTranslate2 optimized Whisper).

    Models (sorted by size/accuracy):
      - tiny: ~75MB, fastest, lower accuracy
      - base: ~150MB, good balance (recommended)
      - small: ~500MB, better accuracy
      - medium: ~1.5GB, high accuracy
      - large-v2: ~3GB, best accuracy

    Performance Modes:
      - ultra_fast: Uses tiny model
      - balanced: Uses base model (default)
      - accuracy: Uses small model

    Auto-Switch:
      - When auto_switch=True, dynamically switches to tiny model when CPU > 70%
    """

    def __init__(
        self,
        model_name: str = "base",
        compute_type: str = "int8",
        performance_mode: PerformanceMode | str | None = None,
        auto_switch: bool = False,
        min_confidence: float = 0.45,
        language: str = "en",
    ):
        """
        Initialize the Whisper engine.

        Args:
            model_name: Whisper model size (tiny/base/small/medium/large-v2).
            compute_type: Quantization type (int8/float16/float32).
            performance_mode: Performance mode (overrides model_name if set).
            auto_switch: If True, auto-switch to tiny when CPU > 70%.
        """
        # Handle performance mode
        if performance_mode is not None:
            if isinstance(performance_mode, str):
                performance_mode = PerformanceMode(performance_mode)
            self.performance_mode = performance_mode
            self.model_name = _MODE_MODEL_MAP[performance_mode]
        else:
            self.performance_mode = None
            self.model_name = model_name

        self.compute_type = compute_type
        self.auto_switch = auto_switch
        self.min_confidence = min_confidence
        self.language = language
        self.model = None
        self._models_cache: dict[str, object] = {}  # Cache loaded models
        self._initialized = False
        self._lock = threading.Lock()
        self._current_model_name = self.model_name

        self._load_model()

    def _load_model(self, model_name: str | None = None) -> None:
        """Load the Whisper model."""
        target_model = model_name or self.model_name
        
        # Check cache first
        if target_model in self._models_cache:
            self.model = self._models_cache[target_model]
            self._current_model_name = target_model
            log.debug("Using cached Whisper model '%s'", target_model)
            return

        try:

            from faster_whisper import WhisperModel

            # Prefer a local copy: loading by name contacts the internet each time.
            local = find_local_model(target_model)
            if local is None:
                log.info("Downloading Whisper model '%s' (needed once)...", target_model)
                download_root = user_data_path("models", "whisper")
                download_root.mkdir(parents=True, exist_ok=True)
                source, extra = target_model, {"download_root": str(download_root)}
            else:
                log.info("Loading Whisper model '%s' from %s", target_model, local)
                source, extra = str(local), {}

            model = WhisperModel(
                source,
                device="cpu",
                compute_type=self.compute_type,
                **extra,
            )

            # Cache the model
            self._models_cache[target_model] = model
            self.model = model
            self._current_model_name = target_model
            self._initialized = True
            log.info("Whisper model loaded successfully")

        except ImportError:
            log.error("faster-whisper not installed. Run: pip install faster-whisper")
            self._initialized = False
        except Exception as e:
            log.error("Failed to load Whisper model: %s", e)
            # A failed switch must not disable the model that already works.
            self._initialized = self.model is not None

    def _check_auto_switch(self) -> None:
        """Check CPU usage and switch models if needed."""
        # Never start a download in the middle of a command.
        if not self.auto_switch:
            return
        
        cpu_usage = _get_cpu_usage()
        
        with self._lock:
            if (cpu_usage > 70.0 and self._current_model_name != "tiny"
                    and find_local_model("tiny") is not None):
                log.info("CPU usage %.1f%% > 70%%, switching to tiny model", cpu_usage)
                self._load_model("tiny")
            elif cpu_usage < 50.0 and self._current_model_name == "tiny":
                # Switch back to configured model when CPU is low
                if self._current_model_name != self.model_name:
                    log.info("CPU usage %.1f%% < 50%%, switching back to %s", 
                             cpu_usage, self.model_name)
                    self._load_model(self.model_name)

    def transcribe(self, audio_data) -> str | None:
        """Transcribe audio using Whisper."""
        result = self.transcribe_with_confidence(audio_data)
        if result is None:
            return None
        if result.confidence < self.min_confidence:
            log.info("Ignored low-confidence speech (%.2f < %.2f): '%s'",
                     result.confidence, self.min_confidence, result.text)
            return None
        return result.text
    
    def transcribe_with_confidence(
        self, 
        audio_data,
        confidence_threshold: float = 0.6,
        enable_fallback: bool = True
    ) -> TranscriptionResult | None:
        """
        Transcribe audio with confidence score and optional fallback.
        
        Args:
            audio_data: Audio data to transcribe.
            confidence_threshold: If confidence below this, try fallback model.
            enable_fallback: Whether to use fallback on low confidence.
            
        Returns:
            TranscriptionResult with text, confidence, and model info.
        """
        if not self._initialized or self.model is None:
            log.error("Whisper engine not initialized")
            return None

        # Check if we need to auto-switch models based on CPU
        self._check_auto_switch()

        try:
            # Convert AudioData to WAV bytes
            wav_bytes = self._audio_to_wav(audio_data)
            if wav_bytes is None:
                return None

            # The recording only lives in a temp file while it is transcribed.
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp.write(wav_bytes)
                tmp_path = tmp.name

            try:
                # Transcribe with current model
                result = self._transcribe_file(tmp_path)
                
                if result is None:
                    return None
                
                # Check confidence and try fallback if needed
                if (enable_fallback and 
                    result.confidence < confidence_threshold and
                    self._current_model_name == "tiny" and
                    find_local_model("base") is not None):
                    
                    log.info("Low confidence (%.2f < %.2f), trying fallback model",
                            result.confidence, confidence_threshold)
                    
                    # Try with base model
                    self._load_model("base")
                    fallback_result = self._transcribe_file(tmp_path)
                    
                    # Switch back to tiny
                    self._load_model("tiny")
                    
                    if fallback_result and fallback_result.confidence > result.confidence:
                        fallback_result.was_fallback = True
                        log.info("Fallback improved: '%s' (conf=%.2f) → '%s' (conf=%.2f)",
                                result.text, result.confidence,
                                fallback_result.text, fallback_result.confidence)
                        return fallback_result
                
                return result

            finally:
                # Clean up temp file
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

        except Exception as e:
            log.error("Whisper transcription error: %s", e)
            return None
    
    def _transcribe_file(self, file_path: str) -> TranscriptionResult | None:
        """Internal transcription with confidence extraction."""
        try:
            segments, info = self.model.transcribe(
                file_path,
                language=self.language,
                beam_size=5,
                best_of=3,
                temperature=0.0,
                condition_on_previous_text=False,
                vad_filter=True,
                vad_parameters=dict(
                    min_silence_duration_ms=300,
                    speech_pad_ms=200,
                )
            )

            # Collect all segments and calculate confidence
            text_parts = []
            total_logprob = 0.0
            segment_count = 0
            
            for segment in segments:
                # Whisper itself thinks this stretch is not speech.
                if segment.no_speech_prob > 0.6 and segment.avg_logprob < -0.7:
                    continue
                text_parts.append(segment.text.strip())
                # avg_logprob is negative, closer to 0 is better
                total_logprob += segment.avg_logprob
                segment_count += 1

            text = " ".join(text_parts).lower().strip()
            
            if not text:
                return None
            
            # Convert avg log probability to confidence (0-1)
            # avg_logprob typically ranges from -2.0 (low) to 0 (high)
            if segment_count > 0:
                avg_logprob = total_logprob / segment_count
                # Map -2.0 to 0.0 → 0.0 to 1.0
                confidence = max(0.0, min(1.0, (avg_logprob + 2.0) / 2.0))
            else:
                confidence = 0.5
            
            log.info("Whisper recognized: '%s' (confidence=%.2f, model=%s)",
                    text, confidence, self._current_model_name)
            
            return TranscriptionResult(
                text=text,
                confidence=confidence,
                model_used=self._current_model_name,
                was_fallback=False
            )
            
        except Exception as e:
            log.error("Transcription error: %s", e)
            return None

    def _audio_to_wav(self, audio_data) -> bytes | None:
        """Convert speech_recognition AudioData to WAV bytes."""
        try:
            # If it's already bytes, assume it's raw PCM
            if isinstance(audio_data, bytes):
                return audio_data

            # If it's AudioData from speech_recognition
            if hasattr(audio_data, 'get_wav_data'):
                return audio_data.get_wav_data()

            # If it's AudioData with frame_data
            if hasattr(audio_data, 'frame_data'):
                sample_rate = getattr(audio_data, 'sample_rate', 16000)
                sample_width = getattr(audio_data, 'sample_width', 2)

                buffer = io.BytesIO()
                with wave.open(buffer, 'wb') as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(sample_width)
                    wf.setframerate(sample_rate)
                    wf.writeframes(audio_data.frame_data)
                return buffer.getvalue()

            log.error("Unknown audio data type: %s", type(audio_data))
            return None

        except Exception as e:
            log.error("Failed to convert audio to WAV: %s", e)
            return None

    def is_available(self) -> bool:
        """Check if Whisper is ready."""
        return self._initialized and self.model is not None


class VoskEngine(STTEngine):
    """
    Offline STT using Vosk (Kaldi-based).

    Lightweight and fast, good for real-time applications.
    Download models from: https://alphacephei.com/vosk/models
    """

    def __init__(self, model_path: str = None):
        """
        Initialize the Vosk engine.

        Args:
            model_path: Path to Vosk model directory.
                       If None, uses default path from config.
        """
        config = _load_config()
        self.model_path = model_path or config.get("stt", {}).get(
            "vosk_model_path", "models/vosk-model-small-en-us"
        )
        self.model = None
        self._initialized = False

        self._load_model()

    def _load_model(self) -> None:
        """Load the Vosk model."""
        try:
            from vosk import Model, SetLogLevel

            # Suppress Vosk's verbose logging
            SetLogLevel(-1)

            model_path = user_data_path(self.model_path)
            if not model_path.exists():
                model_path = resource_path(self.model_path)

            if not model_path.exists():
                log.error("Vosk model not found at: %s", model_path)
                log.info("Download from: https://alphacephei.com/vosk/models")
                self._initialized = False
                return

            log.info("Loading Vosk model from '%s'...", model_path)
            self.model = Model(str(model_path))
            self._initialized = True
            log.info("Vosk model loaded successfully")

        except ImportError:
            log.error("vosk not installed. Run: pip install vosk")
            self._initialized = False
        except Exception as e:
            log.error("Failed to load Vosk model: %s", e)
            self._initialized = False

    def transcribe(self, audio_data) -> str | None:
        """Transcribe audio using Vosk."""
        if not self._initialized or self.model is None:
            log.error("Vosk engine not initialized")
            return None

        try:
            from vosk import KaldiRecognizer

            # Get raw audio data
            if hasattr(audio_data, 'get_raw_data'):
                raw_data = audio_data.get_raw_data(
                    convert_rate=16000, convert_width=2
                )
                sample_rate = 16000
            else:
                raw_data = audio_data
                sample_rate = 16000

            # Create recognizer
            recognizer = KaldiRecognizer(self.model, sample_rate)
            recognizer.SetWords(True)

            # Process audio
            recognizer.AcceptWaveform(raw_data)
            result = json.loads(recognizer.FinalResult())

            text = result.get("text", "").lower().strip()

            if text:
                log.info("Vosk recognized: '%s'", text)
                return text
            else:
                log.debug("Vosk returned empty transcription")
                return None

        except Exception as e:
            log.error("Vosk transcription error: %s", e)
            return None

    def is_available(self) -> bool:
        """Check if Vosk is ready."""
        return self._initialized and self.model is not None


class GoogleFallbackEngine(STTEngine):
    """
    Fallback to Google Web Speech API when offline engines fail.
    Requires internet connection.
    """

    def __init__(self):
        """Initialize Google fallback engine."""
        import speech_recognition as sr
        self.recognizer = sr.Recognizer()
        self._initialized = True
        log.info("Google fallback engine initialized")

    def transcribe(self, audio_data) -> str | None:
        """Transcribe using Google Web Speech API."""
        import speech_recognition as sr

        try:
            text = self.recognizer.recognize_google(audio_data)
            text = text.lower().strip()
            log.info("Google recognized: '%s'", text)
            return text
        except sr.UnknownValueError:
            log.warning("Google could not understand audio")
            return None
        except sr.RequestError as e:
            log.error("Google API error: %s", e)
            return None

    def is_available(self) -> bool:
        """Google is always available (requires internet)."""
        return self._initialized


class HybridEngine(STTEngine):
    """
    Hybrid engine that tries offline first, falls back to Google.

    Order: Whisper/Vosk → Google (if offline fails)
    """

    def __init__(self, primary: str = "whisper"):
        """
        Initialize hybrid engine.

        Args:
            primary: Primary offline engine ("whisper" or "vosk").
        """
        self.primary_engine = None
        self.fallback_engine = None

        # Initialize primary
        if primary == "whisper":
            self.primary_engine = WhisperEngine()
        elif primary == "vosk":
            self.primary_engine = VoskEngine()

        # Initialize Google fallback
        self.fallback_engine = GoogleFallbackEngine()

        log.info("Hybrid engine initialized (primary=%s)", primary)

    def transcribe(self, audio_data) -> str | None:
        """Try primary engine, fall back to Google."""
        # Try primary offline engine
        if self.primary_engine and self.primary_engine.is_available():
            result = self.primary_engine.transcribe(audio_data)
            if result:
                return result

        # Fall back to Google
        log.warning("Primary STT failed, falling back to Google")
        if self.fallback_engine and self.fallback_engine.is_available():
            return self.fallback_engine.transcribe(audio_data)

        return None

    def is_available(self) -> bool:
        """Available if either engine works."""
        return (
            (self.primary_engine and self.primary_engine.is_available()) or
            (self.fallback_engine and self.fallback_engine.is_available())
        )


def create_stt_engine(engine_type: str = None) -> STTEngine:
    """
    Factory function to create the appropriate STT engine.

    Args:
        engine_type: Engine type ("whisper", "vosk", "google", "hybrid").
                    If None, reads from config.json.

    Returns:
        Initialized STT engine.
    """
    config = _load_config()

    if engine_type is None:
        engine_type = config.get("stt", {}).get("engine", "whisper")

    engine_type = engine_type.lower()

    log.info("Creating STT engine: %s", engine_type)

    if engine_type == "whisper":
        stt_config = config.get("stt", {})
        perf_config = config.get("performance", {})
        
        # Get performance mode from config
        perf_mode_str = perf_config.get("mode", "balanced")
        auto_switch = perf_config.get("auto_switch", False)
        
        try:
            perf_mode = PerformanceMode(perf_mode_str)
        except ValueError:
            log.warning("Invalid performance mode '%s', using balanced", perf_mode_str)
            perf_mode = PerformanceMode.BALANCED
        
        # "balanced" follows whisper_model; the other modes pick their own model.
        if perf_mode is PerformanceMode.BALANCED:
            perf_mode = None

        return WhisperEngine(
            model_name=stt_config.get("whisper_model", "base"),
            compute_type=stt_config.get("compute_type", "int8"),
            performance_mode=perf_mode,
            auto_switch=auto_switch,
            min_confidence=stt_config.get("confidence_threshold", 0.45),
            language=stt_config.get("language", "en"),
        )
    elif engine_type == "vosk":
        stt_config = config.get("stt", {})
        return VoskEngine(
            model_path=stt_config.get("vosk_model_path")
        )
    elif engine_type == "google":
        return GoogleFallbackEngine()
    elif engine_type == "hybrid":
        primary = config.get("stt", {}).get("engine", "whisper")
        if primary == "hybrid":
            primary = "whisper"  # Avoid infinite recursion
        return HybridEngine(primary=primary)
    else:
        log.warning("Unknown engine type '%s', defaulting to Whisper", engine_type)
        return WhisperEngine()


# Singleton instance for reuse
_engine_instance: STTEngine | None = None


def get_stt_engine() -> STTEngine:
    """Get or create the singleton STT engine instance."""
    global _engine_instance
    if _engine_instance is None:
        _engine_instance = create_stt_engine()
    return _engine_instance
