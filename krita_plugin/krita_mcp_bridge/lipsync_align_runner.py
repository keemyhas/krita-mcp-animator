#!/usr/bin/env python3
"""Word-timestamp alignment runner for the aligned lip-sync backend.

Runs OUTSIDE Krita's bundled Python (system python / uvx env) because
whisper stacks are not available there. Tries WhisperX forced alignment
first (when importable), then faster-whisper word timestamps. Emits JSON:
{"backendUsed": "whisperx"|"faster-whisper", "words": [{"word","start","end"}],
 "errors": [...]}

Usage:
  python lipsync_align_runner.py --wav dialogue.wav --out cues.json
      [--backend auto|whisperx|faster] [--model base] [--language en]

Exit code 0 on success (words written), 2 when no backend could run.
"""
import argparse
import json
import os
import sys


def _words_whisperx(wav_path, model_name, language):
    import whisperx  # noqa: F401  (only when installed, e.g. uvx --with whisperx)

    # WhisperX alignment needs NLTK punkt_tab; behind a proxy NLTK refuses
    # the fetch unless explicitly opted in - do that for this one download.
    try:
        import nltk
        try:
            nltk.data.find("tokenizers/punkt_tab")
        except LookupError:
            os.environ.setdefault("NLTK_ALLOW_PROXIED_URLOPEN", "1")
            nltk.download("punkt_tab", quiet=True)
    except Exception:
        pass

    audio = whisperx.load_audio(wav_path)
    model = whisperx.load_model(model_name, "cpu", compute_type="int8")
    result = model.transcribe(audio, batch_size=16, language=language)
    align_model, metadata = whisperx.load_align_model(
        language_code=language, device="cpu")
    aligned = whisperx.align(
        result["segments"], align_model, metadata, audio, "cpu",
        return_char_alignments=False)
    words = []
    for seg in aligned.get("segments") or []:
        for w in seg.get("words") or []:
            if w.get("start") is None or w.get("end") is None:
                continue
            words.append({
                "word": str(w.get("word") or "").strip(),
                "start": float(w["start"]),
                "end": float(w["end"]),
            })
    return [w for w in words if w["word"]]


def _words_faster(wav_path, model_name, language):
    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(
        wav_path, language=language, word_timestamps=True, vad_filter=True)
    words = []
    for seg in segments:
        for w in (seg.words or []):
            text = (w.word or "").strip()
            if text:
                words.append({"word": text, "start": float(w.start), "end": float(w.end)})
    return words


def main(argv=None):
    ap = argparse.ArgumentParser(description="Word-timestamp alignment for lip-sync.")
    ap.add_argument("--wav", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--backend", choices=["auto", "whisperx", "faster"], default="auto")
    ap.add_argument("--model", default=os.environ.get("KRITA_WHISPER_MODEL", "base"))
    ap.add_argument("--language", default="en")
    args = ap.parse_args(argv)

    errors = []
    attempts = []
    if args.backend in ("auto", "whisperx"):
        attempts.append(("whisperx", _words_whisperx))
    if args.backend in ("auto", "faster"):
        attempts.append(("faster-whisper", _words_faster))

    for name, fn in attempts:
        try:
            words = fn(args.wav, args.model, args.language)
        except Exception as exc:  # backend unavailable/fails -> record, try next
            errors.append("%s failed: %s: %s" % (name, type(exc).__name__, str(exc)[:300]))
            continue
        if not words:
            errors.append("%s produced no word timings" % name)
            continue
        payload = {"backendUsed": name, "words": words, "errors": errors}
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        print("aligned via %s: %d words" % (name, len(words)))
        return 0

    payload = {"backendUsed": None, "words": [], "errors": errors}
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    print("no alignment backend succeeded: %s" % "; ".join(errors), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
