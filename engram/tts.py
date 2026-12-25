"""Narration audio. Providers, best first:

- elevenlabs  paid, best voices; needs ELEVENLABS_API_KEY
- voicestudio free, local; the separate VoiceStudio app (github.com/debpalash/VoiceStudio), reached
              over its OpenAI-compatible API (/v1/audio/speech). Word timings come from
              transcribing the clip with its speech recognizer (/v1/audio/transcriptions,
              word timestamps; WhisperX by default on a GPU).
- phonon      free and open source (Apache-2.0), runs locally on Apple Silicon through MLX;
              scripts/get-phonon.sh installs it. Gradium's 31M-parameter Phonon: ~10x faster than
              real time in under a gigabyte, with a pace control the narration direction uses.
- qwen        free and open source (Apache-2.0), runs locally: on Apple Silicon through MLX
              (mlx-audio), on Windows and Linux through Qwen's qwen-tts package on an NVIDIA GPU;
              scripts/get-qwen.sh (or get-qwen.ps1) installs it. Alibaba's Qwen3-TTS: preset
              speakers, plus voices cloned from a short reference clip. Fast enough to speak live.
- kokoro     free and open source (Apache-2.0), runs locally; scripts/get-kokoro.sh installs it
- say         free, built into macOS, no setup
- browser     free, the browser's own speechSynthesis; handled entirely in the frontend

Each provider has a female and a male voice (Settings.voices). Audio is cached by a hash of
(provider, voice, text), so each sentence is synthesized once per voice. The local voices (phonon,
qwen, kokoro) follow the beat's delivery (delivery.py), which is part of their hash.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import platform
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import delivery as directing
from .config import settings

CACHE = settings.data / "audio"
VOICES_DIR = settings.data / "voices"  # <name>.wav (+ <name>.txt, what it says) to clone with Qwen3-TTS
_kokoro = None
_kokoro_lock = threading.Lock()


class TTSError(RuntimeError):
    pass


def _kokoro_files() -> tuple[Path, Path]:
    return settings.kokoro_dir / "kokoro-v1.0.onnx", settings.kokoro_dir / "voices-v1.0.bin"


_vs_probe: tuple[float, bool] = (0.0, False)


def _voicestudio_up() -> bool:
    """Whether the VoiceStudio app is answering; re-checked at most every 30 s."""
    global _vs_probe
    import time

    checked, up = _vs_probe
    if time.monotonic() - checked < 30:
        return up
    # its capabilities document: instant, where the voice list takes ~2 s
    req = urllib.request.Request(f"{settings.voicestudio_url}/.well-known/voicestudio-speech", headers=_voicestudio_headers())
    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            up = resp.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        up = False
    if up and not _vs_probe[1]:
        _vs_broken.clear()  # VoiceStudio (re)started: give every engine another try
    _vs_probe = (time.monotonic(), up)
    return up


# Narrators designed from a description by VoiceStudio's OmniVoice engine (its "personalities").
# Each is spoken with a fixed seed: the same description with a new seed is a different speaker.
VOICESTUDIO_NARRATORS = [
    ("librarian", "The Librarian", "female, middle-aged, low pitch, british accent"),
    ("documentarian", "The Documentarian", "male, middle-aged, low pitch, american accent"),
    ("calm-guide", "The Calm Guide", "female, middle-aged, low pitch, whisper"),
    ("storyteller", "The Storyteller", "male, elderly, low pitch, british accent"),
]
_vs_list: tuple[float, list] = (0.0, [])
_vs_broken: set[str] = set()  # engines whose model failed to load; their preset voices are hidden


def _vs_engine(voice_id: str) -> str:
    """The engine a voice choice is spoken through ("" for the active one)."""
    prefix = voice_id.split(":", 1)[0] if ":" in voice_id else ""
    return "omnivoice" if prefix == "design" else prefix


def voicestudio_voices() -> list[dict]:
    """The voices VoiceStudio can narrate with here, as {"id", "name", "group"}: the designed
    narrators (VOICESTUDIO_NARRATORS, id "design:<id>") while OmniVoice is ready, the active engine's
    own voice, your voice profiles, and each ready engine's preset voices (id "engine:preset", spoken
    through that engine). The OpenAI names it also accepts all play the default voice, so they're
    left out. Re-read at most every 30 s."""
    global _vs_list
    import time

    checked, voices = _vs_list
    if time.monotonic() - checked < 30:
        return [v for v in voices if _vs_engine(v["id"]) not in _vs_broken]
    req = urllib.request.Request(f"{settings.voicestudio_url}/v1/audio/voices", headers=_voicestudio_headers())
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())
    except (urllib.error.URLError, OSError, ValueError):
        data = {}
    voices = []
    if any(e.get("id") == "omnivoice" and e.get("available") for e in data.get("engines") or []):
        voices += [{"id": f"design:{k}", "name": name, "group": "Narrators"} for k, name, _ in VOICESTUDIO_NARRATORS]
    voices.append({"id": "default", "name": "Default voice", "group": "VoiceStudio"})
    voices += [{"id": v["voice_id"], "name": v.get("name") or v["voice_id"], "group": "Your voices"}
               for v in data.get("voices") or [] if v.get("type") == "profile" and v.get("voice_id")]
    for e in data.get("engines") or []:
        if e.get("available") and e.get("id"):
            group = str(e.get("display_name") or e["id"]).split(" (")[0]
            voices += [{"id": f"{e['id']}:{p}", "name": p, "group": group} for p in e.get("preset_voices") or []]
    _vs_list = (time.monotonic(), voices)
    return [v for v in voices if _vs_engine(v["id"]) not in _vs_broken]


def _voicestudio_headers() -> dict:
    # no key needed on this computer; a remote VoiceStudio wants its API key as a bearer token
    return {"Authorization": f"Bearer {settings.voicestudio_key}"} if settings.voicestudio_key else {}


# Qwen3-TTS: the 0.6B CustomVoice model speaks the preset voices and the 0.6B Base model clones.
# On a Mac through MLX, 8-bit, about a gigabyte each; measured on an M2, a line takes ~0.6x its own
# length to make. Elsewhere through Qwen's qwen-tts package on an NVIDIA GPU (CUDA), in bfloat16.
_MAC = platform.system() == "Darwin"
QWEN_MODEL = os.environ.get("QWEN_MODEL", "mlx-community/Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit" if _MAC
                            else "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
QWEN_CLONE_MODEL = os.environ.get("QWEN_CLONE_MODEL", "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit" if _MAC
                                  else "Qwen/Qwen3-TTS-12Hz-0.6B-Base")
# Its default sampling temperature (0.9) skipped words: a cloned voice dropped "steps that turn inputs
# into outputs" in 3 of 4 takes of one line. At 0.5 all 4 takes were word for word.
QWEN_TEMPERATURE = float(os.environ.get("QWEN_TEMPERATURE", "0.5"))
QWEN_PRESETS = [  # (id, name, group): its two native English speakers first
    ("ryan", "Ryan", "English"), ("aiden", "Aiden", "English"),
    ("serena", "Serena", "Other accents"), ("vivian", "Vivian", "Other accents"), ("uncle_fu", "Uncle Fu", "Other accents"),
    ("eric", "Eric", "Other accents"), ("dylan", "Dylan", "Other accents"), ("ono_anna", "Ono Anna", "Other accents"),
    ("sohee", "Sohee", "Other accents"),
]
_qwen: dict = {"repo": None, "model": None}
_qwen_lock = threading.Lock()


class Superseded(TTSError):
    """A look-ahead line the player no longer needs (it skipped away before the line's turn)."""


class _Turns:
    """Qwen speaks live slower than ElevenLabs: on an M-series Mac a line takes ~0.8x its own length to
    make, barely ahead of playback. Requests had raced for one lock in no order, so the line the player
    was waiting on sat behind the 4 it had asked for ahead (and after a skip, behind stale ones), and
    playback stalled. Here lines take turns: the player's latest run first (a skip starts a new one, so
    the new position's lines pass the old one's leftovers), then by place in the video (a relative
    "lines from now" let later look-aheads pass earlier ones still waiting), then oldest request; a line
    asked for twice is made once."""

    def __init__(self):
        self.cv = threading.Condition()
        self.waiting: dict = {}  # out path -> {"run", "at", "now", "seq", "n" (callers waiting)}
        self.running: set = set()
        self.busy = False
        self.seq = 0
        self.latest = 0  # the newest player run seen

    @contextlib.contextmanager
    def turn(self, out: Path, at: float, now: bool = True, run: int = 0):
        with self.cv:
            self.seq += 1
            if run > self.latest:  # a skip: the old position's look-aheads give up (below)
                self.latest = run
                self.cv.notify_all()
            entry = self.waiting.get(out)
            if entry:  # already queued: it takes the most urgent of its callers' places
                if (-run, at) < (-entry["run"], entry["at"]):
                    entry.update(run=run, at=at)
                entry["now"] = entry["now"] or now
                entry["n"] += 1
            else:
                entry = self.waiting[out] = {"run": run, "at": at, "now": now, "seq": self.seq, "n": 1}

            def leave():
                entry["n"] -= 1
                if entry["n"] == 0 and self.waiting.get(out) is entry:
                    self.waiting.pop(out)

            # wait until nothing else is being made and this line comes first (a second caller for a
            # line being made waits for it to finish, then finds it cached). A look-ahead from before a
            # skip gives up: each holds a server thread while it waits, and a few skips' worth of them
            # would use them all up
            while True:
                if entry["run"] < self.latest and not entry["now"]:
                    leave()
                    raise Superseded("The player moved on before this line's turn")
                if out not in self.running and not self.busy and \
                        min(self.waiting.items(), key=lambda kv: (-kv[1]["run"], kv[1]["at"], kv[1]["seq"]))[0] == out:
                    break
                self.cv.wait(timeout=30)
            leave()
            self.busy = True
            self.running.add(out)
        try:
            yield
        finally:
            with self.cv:
                self.busy = False
                self.running.discard(out)
                self.cv.notify_all()


_QWEN_TURNS = _Turns()


_backend: list = []


def _qwen_backend() -> str:
    """How Qwen3-TTS runs here: "mlx" (Apple Silicon), "cuda" (qwen-tts on an NVIDIA GPU) or "" (it can't).
    Checked once: finding the GPU means importing torch, which takes a few seconds."""
    if not _backend:
        import importlib.util

        found = ""
        if _MAC:
            if platform.machine() == "arm64" and importlib.util.find_spec("mlx_audio") is not None:
                found = "mlx"
        elif importlib.util.find_spec("qwen_tts") is not None and importlib.util.find_spec("torch") is not None:
            try:
                import torch

                found = "cuda" if torch.cuda.is_available() else ""
            except Exception:  # a broken torch install leaves the other voices working
                found = ""
        _backend.append(found)
    return _backend[0]


def _qwen_ok() -> bool:
    return bool(_qwen_backend())


def _qwen_seed(seed: int) -> None:
    if _qwen_backend() == "mlx":
        import mlx.core as mx

        mx.random.seed(seed)
    else:
        import torch

        torch.manual_seed(seed)  # seeds every CUDA device too


def _sample(logits, do_sample: bool, top_k: int, top_p: float, temperature: float):
    """The next token from each row of logits: argmax, or temperature/top-k/top-p sampling as
    transformers' generate() does it."""
    import torch

    if not do_sample:
        return logits.argmax(-1)
    logits = logits.float() / max(temperature, 1e-5)
    if top_k and top_k < logits.shape[-1]:
        kth = torch.topk(logits, top_k).values[..., -1:]
        logits = logits.masked_fill(logits < kth, float("-inf"))
    if top_p is not None and top_p < 1.0:
        order = logits.sort(descending=True)
        cut = order.values.softmax(-1).cumsum(-1) > top_p
        cut[..., 1:] = cut[..., :-1].clone()
        cut[..., 0] = False
        logits = logits.masked_fill(cut.scatter(-1, order.indices, cut), float("-inf"))
    return torch.multinomial(logits.softmax(-1), 1).squeeze(-1)


def _lean_code_predictor(cp) -> None:
    """Swap the code predictor's generate() for a plain loop. For every 1/12 s frame of speech the model
    calls transformers' full generate() just to predict the frame's 15 remaining codes, and that call's
    setup (config checks, logits processors, stopping criteria) was most of the time on a GPU: a line
    took 2.3x its own length to make. The loop runs the same steps (prefill on the two embeddings,
    then each code through its own embedding and head) with the same sampling."""
    from types import SimpleNamespace

    import torch
    from transformers.cache_utils import DynamicCache

    def generate(inputs_embeds=None, max_new_tokens=15, do_sample=True, top_p=1.0, top_k=50,
                 temperature=0.9, **_):
        with torch.inference_mode():
            cache = DynamicCache()
            out = cp(inputs_embeds=inputs_embeds, past_key_values=cache, use_cache=True)
            token = _sample(out.logits[:, -1], do_sample, top_k, top_p, temperature)
            tokens = [token]
            for step in range(1, max_new_tokens):
                out = cp(input_ids=token[:, None], past_key_values=cache, use_cache=True, generation_steps=step)
                token = _sample(out.logits[:, -1], do_sample, top_k, top_p, temperature)
                tokens.append(token)
        return SimpleNamespace(sequences=torch.stack(tokens, dim=1))

    cp._hf_generate = cp.generate
    cp.generate = generate


def _graphed_code_predictor(cp) -> None:
    """Replay the code predictor's 15 steps as one CUDA graph. Even the plain loop spent ~115 ms a frame
    launching the small model's kernels one by one (5 layers x 15 steps), while the GPU itself sat
    mostly idle; a graph records the whole frame once per batch shape and replays it in one launch.
    Every frame starts from a fresh cache, so the shapes never change and the graph is exact. If a
    shape can't be captured, that shape falls back to the plain loop."""
    from types import SimpleNamespace

    import torch
    from transformers.cache_utils import StaticCache

    lean = cp.generate
    graphs: dict = {}

    def run(emb, cache, n, args, positions, masks):
        out = cp(inputs_embeds=emb, past_key_values=cache, use_cache=True, cache_position=positions[0],
                 attention_mask=masks[0])
        token = _sample(out.logits[:, -1], *args)
        tokens = [token]
        for step in range(1, n):
            out = cp(input_ids=token[:, None], past_key_values=cache, use_cache=True,
                     cache_position=positions[step], attention_mask=masks[step], generation_steps=step)
            token = _sample(out.logits[:, -1], *args)
            tokens.append(token)
        return torch.stack(tokens, dim=1)

    def build(like, n, args):
        dev, first = like.device, like.shape[1]
        emb = torch.zeros_like(like)
        length = first + n
        cache = StaticCache(config=cp.config, max_cache_len=length)
        # the prefill embeddings sit at positions 0..first-1, then code k (k >= 1) goes in at first + k - 1.
        # Each step's causal mask over the whole static cache is made here, once, so nothing in the graph
        # builds a tensor from host memory (transformers' mask builder does, and a replay then reads garbage).
        positions = [torch.arange(first, device=dev)] + [torch.tensor([first + s - 1], device=dev) for s in range(1, n)]
        keys = torch.arange(length, device=dev)
        masks = [{"full_attention": (keys[None, :] <= p[:, None])[None, None]} for p in positions]
        side = torch.cuda.Stream()
        side.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(side), torch.inference_mode():
            for _ in range(2):  # warm-up on a side stream: allocates the cache and picks the kernels
                run(emb, cache, n, args, positions, masks)
        torch.cuda.current_stream().wait_stream(side)
        graph = torch.cuda.CUDAGraph()
        with torch.inference_mode(), torch.cuda.graph(graph):
            out = run(emb, cache, n, args, positions, masks)
        # the graph only holds raw pointers: the cache, positions and masks must outlive it, or their
        # memory is reused and a replay reads garbage (a CUDA index assert)
        return graph, emb, out, (cache, positions, masks)

    def generate(inputs_embeds=None, max_new_tokens=15, do_sample=True, top_p=1.0, top_k=50,
                 temperature=0.9, **kw):
        args = (bool(do_sample), int(top_k or 0), 1.0 if top_p is None else float(top_p), float(temperature))
        key = (tuple(inputs_embeds.shape), inputs_embeds.dtype, max_new_tokens, args)
        if key not in graphs:
            try:
                graphs[key] = build(inputs_embeds, max_new_tokens, args)
            except Exception as e:  # noqa: BLE001 - any capture failure: keep the plain loop for this shape
                print(f"engram: Qwen3-TTS CUDA graph unavailable for {key[0]}, using the plain loop ({e})")
                graphs[key] = None
        if graphs[key] is None:
            return lean(inputs_embeds=inputs_embeds, max_new_tokens=max_new_tokens, do_sample=do_sample,
                        top_p=top_p, top_k=top_k, temperature=temperature)
        graph, emb, out, _ = graphs[key]
        emb.copy_(inputs_embeds)
        graph.replay()
        return SimpleNamespace(sequences=out.clone())

    cp.generate = generate


class _CudaQwen:
    """Qwen's own qwen-tts package on an NVIDIA GPU, behind the calls the rest of this file makes on
    an mlx-audio model: .sample_rate, and .generate(text=, voice= or ref_audio= + ref_text=,
    lang_code=, temperature=) giving parts that each have .audio."""

    def __init__(self, repo: str):
        import torch
        from qwen_tts import Qwen3TTSModel

        # sdpa is PyTorch's built-in attention: no flash-attn build needed (it rarely builds on Windows)
        self.tts = Qwen3TTSModel.from_pretrained(repo, device_map="cuda:0", dtype=torch.bfloat16,
                                                 attn_implementation="sdpa")
        self.sample_rate = int(self.tts.model.speech_tokenizer.get_output_sample_rate())
        self._prompts: dict = {}
        if os.environ.get("QWEN_FAST", "1") != "0":  # QWEN_FAST=0 runs qwen-tts exactly as shipped
            _lean_code_predictor(self.tts.model.talker.code_predictor)
            if os.environ.get("QWEN_CUDA_GRAPHS", "1") != "0":
                _graphed_code_predictor(self.tts.model.talker.code_predictor)

    def _clone_prompt(self, ref_audio: str, ref_text: str | None):
        """The reference clip's features, worked out once per clip (and again if the clip changes)."""
        key = (ref_audio, Path(ref_audio).stat().st_mtime, ref_text)
        if key not in self._prompts:
            self._prompts[key] = self.tts.create_voice_clone_prompt(
                ref_audio=ref_audio, ref_text=ref_text, x_vector_only_mode=not ref_text)
        return self._prompts[key]

    def generate(self, text: str, lang_code: str = "english", temperature: float | None = None,
                 voice: str | None = None, ref_audio: str | None = None, ref_text: str | None = None):
        from types import SimpleNamespace

        import numpy as np

        kw = {"language": lang_code.title(), "max_new_tokens": _qwen_cap(text)}  # see _qwen_cap
        if temperature is not None:
            kw["temperature"] = temperature
        if voice:
            wavs, _ = self.tts.generate_custom_voice(text=text, speaker=voice, **kw)
        else:
            wavs, _ = self.tts.generate_voice_clone(text=text, voice_clone_prompt=self._clone_prompt(ref_audio, ref_text), **kw)
        return [SimpleNamespace(audio=np.asarray(w, dtype=np.float32)) for w in wavs]

    def generate_batch(self, texts: list[str], ref_audio: str, ref_text: str | None,
                       lang_code: str = "english", temperature: float | None = None,
                       max_new_tokens: int | None = None) -> list:
        """Several lines cloned from one clip in one pass, one audio array per line."""
        import numpy as np

        kw = {"temperature": temperature} if temperature is not None else {}
        if max_new_tokens:
            kw["max_new_tokens"] = max_new_tokens
        prompt = self._clone_prompt(ref_audio, ref_text)
        wavs, _ = self.tts.generate_voice_clone(text=texts, language=[lang_code.title()] * len(texts),
                                                voice_clone_prompt=prompt * len(texts), **kw)
        return [np.asarray(w, dtype=np.float32) for w in wavs]


def qwen_voices() -> list[dict]:
    """Qwen3-TTS voices, as {"id", "name", "group"}: the preset speakers, and a cloned voice for each
    data/voices/<name>.wav (its .txt beside it says what the clip says; cloning is better with it)."""
    out = [{"id": k, "name": n, "group": g} for k, n, g in QWEN_PRESETS]
    if VOICES_DIR.is_dir():
        out += [{"id": f"clone:{w.stem}", "name": w.stem.replace("-", " ").replace("_", " ").title(), "group": "Cloned voices"}
                for w in sorted(VOICES_DIR.glob("*.wav"))]
    return out


# Phonon: the model and the voices engram offers from its catalog (both repos are Apache-2.0)
PHONON_MODEL = "gradium/phonon-31m-en"
PHONON_VOICES_REPO = "gradium/phonon-voices"
PHONON_VOICES = {  # id -> (name, group, its file in the voices repo)
    "sterling": ("Sterling", "American", "6MFfc37kq0sBjBjy"), "russell": ("Russell", "American", "_6Aslh2DxfmnRLmP"),
    "easton": ("Easton", "American", "LMDIYE0Oa377Qh6Z"), "miles": ("Miles", "American", "d9XCyhjo4JhkHF1d"),
    "marlowe": ("Marlowe", "American", "Bla6SbVMczYnOhfK"), "delia": ("Delia", "American", "nGzMHMPAWGaJFHOo"),
    "maeve": ("Maeve", "British", "6PWnV0Nq4wu7RVBT"), "imogen": ("Imogen", "British", "gDT1nz7Ie36ZhL-C"),
    "hugh": ("Hugh", "British", "YyKcxPG7iIgS3jsK"), "spencer": ("Spencer", "British", "JOW0vchyswkQUMDS"),
}
_phonon: dict = {"model": None}
_phonon_lock = threading.Lock()


def _phonon_file(repo: str, name: str) -> Path | None:
    """A Phonon file already on this computer (scripts/get-phonon.sh downloads them); never fetches."""
    try:
        from huggingface_hub import try_to_load_from_cache
    except ImportError:
        return None
    found = try_to_load_from_cache(repo, name)
    return Path(found) if isinstance(found, str) and Path(found).exists() else None


def _phonon_ok() -> bool:
    return _qwen_backend() == "mlx" and _phonon_file(PHONON_MODEL, "model.safetensors") is not None


def phonon_voices() -> list[dict]:
    return [{"id": k, "name": name, "group": group} for k, (name, group, _) in PHONON_VOICES.items()]


def voice_options(provider: str) -> list[dict]:
    """The voices to pick from, for a provider with more than a female and a male one."""
    options = {"voicestudio": voicestudio_voices, "qwen": qwen_voices, "phonon": phonon_voices}.get(provider)
    return options() if options else []


def available() -> list[str]:
    out = []
    if settings.elevenlabs_key:
        out.append("elevenlabs")
    if _voicestudio_up():
        out.append("voicestudio")
    if _phonon_ok():
        out.append("phonon")
    if _qwen_ok():
        out.append("qwen")
    model, voices = _kokoro_files()
    if model.exists() and voices.exists():
        try:
            import kokoro_onnx  # noqa: F401

            out.append("kokoro")
        except ImportError:
            pass
    if platform.system() == "Darwin" and shutil.which("say"):
        out.append("say")
    out.append("browser")
    return out


def default_provider() -> str:
    avail = available()
    return settings.tts if settings.tts in avail else avail[0]


def voices() -> dict:
    return {p: settings.voices[p] for p in available() if p in settings.voices}


def warm() -> None:
    """Load the local voice in use in the background, so the first line doesn't wait for it. (Only that
    one: Kokoro alone holds 450 MB, and it was loaded at every start whatever the voice was.)"""
    if default_provider() == "kokoro":
        threading.Thread(target=lambda: _load_kokoro(), daemon=True).start()
    if settings.tts == "qwen":
        warm_qwen()
    if default_provider() == "phonon":
        def load():
            with _phonon_lock:
                _load_phonon()
        threading.Thread(target=load, daemon=True).start()


# What warm_qwen is doing, for the player's loading bar: each step's time is kept so the next load
# can say how long it will take. A first guess stands in until a step has been timed once.
QWEN_LOAD_TIMES = settings.data / "qwen-load-times.json"
QWEN_LOAD_GUESS = {"preset_model": 20.0, "anchor": 30.0, "clone_model": 20.0}
QWEN_LOAD_STEPS = {"preset_model": "Loading the voice model", "anchor": "Making this voice's reference clip",
                   "clone_model": "Loading the narration model"}
_warm: dict = {"voice": "", "state": "idle", "step": "", "steps": [], "done": [], "started": 0.0,
               "step_started": 0.0, "error": "", "seq": 0}


def _load_times() -> dict:
    try:
        return {**QWEN_LOAD_GUESS, **json.loads(QWEN_LOAD_TIMES.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return dict(QWEN_LOAD_GUESS)


def _keep_load_time(step: str, seconds: float) -> None:
    times = _load_times()
    times[step] = round(seconds, 1)
    try:
        QWEN_LOAD_TIMES.write_text(json.dumps(times), encoding="utf-8")
    except OSError:
        pass


def qwen_warm_status() -> dict:
    """Where the current voice load is: state idle | waiting (the GPU is busy speaking) | loading |
    ready | error, the step it's on, seconds so far and the expected total."""
    w, times = _warm, _load_times()
    now = time.time()
    total = sum(times[s] for s in w["steps"])
    done = sum(times[s] for s in w["done"])
    step_so_far = min(now - w["step_started"], times.get(w["step"], 0) * 0.95) if w["state"] == "loading" and w["step"] else 0
    return {"voice": w["voice"], "state": w["state"], "step": QWEN_LOAD_STEPS.get(w["step"], ""),
            "elapsed": round(now - w["started"], 1) if w["started"] else 0, "expected": round(total, 1),
            "progress": round((done + step_so_far) / total, 3) if total else (1.0 if w["state"] == "ready" else 0.0),
            "error": w["error"]}


def warm_qwen(voice: str = "") -> None:
    """Load the Qwen3-TTS model a voice needs, in the background (the player asks when it's picked)."""
    if "qwen" not in available():
        return
    _warm["seq"] += 1
    seq = _warm["seq"]
    _warm.update(voice=voice, state="waiting", step="", steps=[], done=[], started=time.time(),
                 step_started=time.time(), error="")

    def load(voice=voice):
        voice = voice or _entry("x", "qwen", "female", "")[0]  # the default speaker, as a line resolves it
        with _qwen_lock:
            if seq != _warm["seq"]:  # a newer voice was picked while this one waited for the GPU
                return

            def say(**now):  # a load a newer pick has overtaken no longer speaks for the bar
                if seq == _warm["seq"]:
                    _warm.update(**now)

            preset = voice and not voice.startswith("clone:")
            anchor = ANCHORS / f"{voice}.wav"
            steps = []
            if preset and not anchor.exists():
                steps += ([] if _qwen["repo"] == QWEN_MODEL else ["preset_model"]) + ["anchor"]
            if _qwen["repo"] != QWEN_CLONE_MODEL or steps:
                steps.append("clone_model")
            say(state="loading", steps=steps, started=time.time())
            try:
                for n, step in enumerate(steps):
                    say(step=step, step_started=time.time())
                    t = time.time()
                    if step == "preset_model":
                        _load_qwen(QWEN_MODEL)
                    elif step == "anchor":
                        _qwen_anchor(voice)
                    else:
                        model = _load_qwen(QWEN_CLONE_MODEL)
                        # one short throwaway line: the first generation after a load sets up the GPU's kernels,
                        # which made the lesson's first line ~4 s slower than the rest
                        if preset and anchor.exists():
                            try:
                                said = anchor.with_suffix(".txt")
                                _qwen_generate(model, "Ready.", ref_audio=str(anchor),
                                               ref_text=said.read_text(encoding="utf-8").strip() if said.exists() else None)
                            except Exception:  # noqa: BLE001 - a failed warm-up only means a slower first line
                                pass
                    _keep_load_time(step, time.time() - t)
                    say(done=steps[: n + 1])
                say(state="ready", step="")
            except Exception as e:  # noqa: BLE001 - shown in the player; the next line tries again
                say(state="error", step="", error=str(e)[:200])

    threading.Thread(target=load, daemon=True).start()


def _load_kokoro():
    global _kokoro
    with _kokoro_lock:
        if _kokoro is None:
            from kokoro_onnx import Kokoro

            model, voices_bin = _kokoro_files()
            _kokoro = Kokoro(str(model), str(voices_bin))
    return _kokoro


# Kokoro reads text through espeak, which says "Ay" (our spoken spelling of the letter A, used so a
# variable A isn't read as the article "uh") as "eye". "Eigh" comes out as "ay" in every position
# (checked with the tokenizer: "Eigh reflects", "Eigh's", "Eigh-transpose", "the matrix Eigh.").
# One word for one word, so word timings still line up with the caption.
KOKORO_SPELLING = [(re.compile(r"\bAy\b"), "Eigh"), (re.compile(r"\bay\b"), "eigh"),
                   # differentials espeak reads as words: "dr" was "doctor", "dy" "die", "du" "do"
                   (re.compile(r"\bdr\b"), "dee-ar"), (re.compile(r"\bdy\b"), "dee-why"), (re.compile(r"\bdu\b"), "dee-you"),
                   # stressed on the first syllable ("PARE-uh-metrize", "PARE-uh-boloid"); said puh-RAM, puh-RAB
                   (re.compile(r"\b([Pp])arametriz(e|es|ed|ing)\b"), r"\1uh-ramma-triz\2"),
                   (re.compile(r"\b([Pp])araboloid"), r"\1uh-rabba-loid"),
                   (re.compile(r"\bClairaut\b"), "Clair-oh")]

# Letter names as espeak says them, for a matrix glued to a vector in a caption the pronunciation
# pass left alone: "Ax" alone is "axe", "Av" is one syllable.
LETTER_NAMES = dict(zip("abcdefghijklmnopqrstuvwxyz", "eigh bee see dee ee ef gee aitch eye jay kay el em en oh pee cue ar ess tee you vee double-you ex why zee".split()))
GLUED = re.compile(r"\b([A-Z])([bcpquvwxyz])\b")
GLUED_WORDS = {"By", "My", "Ex", "Ox", "Oy", "Aw", "Ow", "Up", "Uh"}  # real words, not a product
# A hyphen between letter names ("Eigh-ex", "ex-one", "Bee-vee") is no word break to espeak: the
# names fuse into one syllable ("Ay-ex" came out "axe"). They're spoken as separate words.
LETTER_JOIN = re.compile(r"(?i)\b(eigh|bee|see|dee|ef|gee|aitch|eye|jay|kay|el|em|en|pee|cue|ar|ess|tee|you|vee|ex|why|zee)-(?=\w)")


def _unglue(m: re.Match) -> str:
    if m.group(0) in GLUED_WORDS:
        return m.group(0)
    return f"{LETTER_NAMES[m.group(1).lower()].capitalize()}-{LETTER_NAMES[m.group(2)]}"


# Words espeak says with the noun or adjective sound when a lesson means the verb: "eigenvectors
# live on two lines" came out "laiv". Respelled (one word for one word) only where they're verbs.
VERB_SPELLING = {"project": "pruh-ject", "use": "yooz", "record": "ree-cord", "separate": "sepper-ate",
                 "estimate": "estim-ate", "present": "pree-zent", "close": "cloze"}
# before one of these, the word is a noun or adjective ("a live demo", "a separate case", "the project")
DETERMINERS = {"a", "an", "the", "this", "that", "these", "those", "its", "their", "our", "your", "my", "his", "her",
               "each", "every", "no", "some", "any", "one", "first", "rough", "good", "best", "is", "are", "was", "were", "be", "go"}
# after one of these, the word is a verb acting on it ("use the formula", "project y onto u")
OBJECTS = {"the", "a", "an", "it", "them", "this", "that", "these", "those", "each", "every", "both", "all", "its",
           "your", "our", "their", "out", "off", "up", "onto", "into"}


def _respell_verbs(text: str) -> str:
    words = text.split(" ")
    for i, w in enumerate(words):
        m = re.fullmatch(r"([(\"'“]*)([A-Za-z]+)([^A-Za-z]*)", w)
        if not m:
            continue
        lead, core, tail = m.groups()
        low = core.lower()
        prev = re.sub(r"[^a-z]", "", words[i - 1].lower()) if i else ""
        nxt = re.sub(r"[^a-z]", "", words[i + 1].lower()) if i + 1 < len(words) else ""
        if prev in DETERMINERS or tail.strip(" ,.;:!?)\"'”") != "":
            continue
        if low in ("live", "lives"):  # a verb wherever no determiner comes first: "they live", "the field lives on"
            new = "liv" + low[4:]
        elif low == "close" and nxt == "in" and not tail.strip():
            new = "cloze"  # "the paths close in on p"
        elif low in VERB_SPELLING and (nxt in OBJECTS or (len(nxt) == 1 and nxt.isalpha())) and not tail.strip():
            new = VERB_SPELLING[low]
        else:
            continue
        words[i] = lead + (new.capitalize() if core[0].isupper() else new) + tail
    return " ".join(words)


# ElevenLabs reads the say pass's "Ay" (a variable A) as "eye": "Ay reflects", "so ay times x" came
# out "i reflects", "i times x". "Eigh" it says as the letter, at the start of a sentence and inside
# one (tested against a transcription of its audio; "Ey" and "Ae" still came out "i" or "it").
ELEVENLABS_A = re.compile(r"\b(A|a)y\b")
# letter names that are words in another language: Multilingual v2 now and then read the variable
# "en" as French or Dutch ("een", a held "nnnn"), and "el" is Spanish. A capital letter is no word
# in any language, so it's said as the letter.
ELEVENLABS_LETTERS = re.compile(r"\b([Ee]n|[Ee]l)\b(?=$|[^-\w]|-(?:zero|one|two|three|four|five|six|seven|eight|nine|ten)\b)")


def speakable(text: str, provider: str) -> str:
    """The text as this provider's engine needs it spelled to pronounce it right."""
    if provider == "elevenlabs":
        text = ELEVENLABS_A.sub(lambda m: "Eigh" if m.group(1) == "A" else "eigh", text)
        return ELEVENLABS_LETTERS.sub(lambda m: m.group(1)[1].upper(), text)
    if provider == "qwen":  # it read "Ay" as "eye" too ("In symbols, i times x"); Phonon says it right
        return ELEVENLABS_A.sub(lambda m: "Eigh" if m.group(1) == "A" else "eigh", text)
    if provider == "kokoro":
        for rx, sub in KOKORO_SPELLING:
            text = rx.sub(sub, text)
        text = GLUED.sub(_unglue, text)
        text = _respell_verbs(text)
    return text


class NotRendered(TTSError):
    """A VoiceStudio line that hasn't been rendered yet (see narration.py); playback never waits for one."""


DIRECTED = ("phonon", "qwen", "kokoro")  # the voices whose clips follow a beat's delivery


def _entry(text: str, provider: str, gender: str, voice: str, delivery: str | None = None) -> tuple[str, str, Path, Path]:
    """(voice, spoken text, audio path, timing sidecar) of a line's cache entry. `delivery` only counts
    for a voice that follows it, so naming one never makes an existing ElevenLabs recording stale."""
    if not (voice and any(v["id"] == voice for v in voice_options(provider))):
        voice = settings.voices[provider].get(gender) or settings.voices[provider]["female"]
    text = speakable(text, provider)
    ext = {"elevenlabs": "mp3", "voicestudio": "mp3", "phonon": "wav", "qwen": "wav", "kokoro": "wav", "say": "m4a"}[provider]
    # keyed on what's actually spoken: Kokoro's clips from before letter names were split are stale,
    # and so are its word timings from before they were matched on the phonemes ("k2")
    said = LETTER_JOIN.sub(r"\1 ", text) if provider == "kokoro" else text
    # a version tag where how a provider's clips are made changed, so older clips aren't served:
    # k3, q3: directed pauses and pace, and mastered
    tag = {"phonon": ["p1"], "kokoro": ["k3"], "qwen": ["q3"]}.get(provider, [])
    if provider in DIRECTED:
        tag = tag + [directing.resolve(text, delivery)]
    if provider == "elevenlabs":  # its model and how it reads are part of the take
        tag = [elevenlabs_model(), elevenlabs_voice_settings(delivery)]
    key = hashlib.sha256(json.dumps([provider, voice, said] + tag).encode()).hexdigest()[:32]
    return voice, text, CACHE / f"{key}.{ext}", CACHE / f"{key}.json"


REPORTS = settings.data / "voice-reports.jsonl"


def redo(text: str, provider: str, gender: str = "female", voice: str = "", *, caption: str = "",
         words: list[str] | None = None, lesson: str = "", delivery: str | None = None,
         around: tuple[str, str] = ("", "")) -> tuple[Path, dict | None]:
    """A line someone heard misread: its take is dropped and recorded again (ElevenLabs gives a fresh
    take each time, through the listen-back), and the report is kept in data/voice-reports.jsonl, so
    a word that keeps coming out wrong can get a lasting spelling (see speakable)."""
    import time

    voice_id, said, out, side = _entry(text, provider, gender, voice, delivery)
    with REPORTS.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "provider": provider, "voice": voice_id,
                            "spoken": said, "caption": caption or text, "words": words or [], "lesson": lesson}) + "\n")
    out.unlink(missing_ok=True)
    side.unlink(missing_ok=True)
    return synthesize(text, provider, gender, voice, delivery=delivery, **({"around": around} if any(around) else {}))


def cached(text: str, provider: str, gender: str = "female", voice: str = "", delivery: str | None = None) -> bool:
    """Whether this line's audio is already made."""
    _, _, out, side = _entry(text, provider, gender, voice, delivery)
    return out.exists() and out.stat().st_size > 0 and (side.exists() or provider == "say")


def synthesize(text: str, provider: str, gender: str = "female", voice: str = "",
               cached_only: bool = False, at: float = 0, now: bool = True, run: int = 0,
               delivery: str | None = None, around: tuple[str, str] = ("", "")) -> tuple[Path, dict | None]:
    """Audio for one line, plus word timings when the provider reports them:
    {"starts": [seconds per word of text.split()], "duration": seconds}. `voice` picks one of
    VoiceStudio's voices by id (see voicestudio_voices); one it no longer has falls back to `gender`.
    `cached_only` raises NotRendered instead of making a line that isn't cached yet. Qwen makes live
    lines in the player's order: `at` is the line's place in the video, `now` that the player is
    waiting on it (a look-ahead is not), `run` the player's position run (see _Turns). `delivery` is the
    beat's (delivery.DIRECTIONS); the local voices follow it, and without one a question reads as
    curious and anything else as calm. `around` is the lines before and after it, for ElevenLabs."""
    if provider not in available() or provider == "browser":
        raise TTSError(f"TTS provider '{provider}' isn't available")
    how = directing.resolve(text, delivery) if provider in DIRECTED else delivery
    asked = text
    voice, text, out, side = _entry(text, provider, gender, voice, delivery)
    CACHE.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_size > 0 and (side.exists() or provider == "say"):
        timing = json.loads(side.read_text(encoding="utf-8")) if side.exists() else None
        if timing and timing.get("untimed") and provider == "voicestudio" and not cached_only:
            timing = _time_cached(text, out, side)  # rendered ahead, its words not timed yet
        return out, timing
    if cached_only:
        raise NotRendered("This line hasn't been rendered in that voice yet.")
    if provider in ("qwen", "phonon"):  # one line at a time, in the order the player needs them
        with _QWEN_TURNS.turn(out, at, now, run), _below_playback():
            if out.exists() and out.stat().st_size > 0 and side.exists():  # made while this waited
                return out, json.loads(side.read_text(encoding="utf-8"))
            return _make(provider, text, voice, out, side, how)
    if provider == "kokoro":
        with _below_playback():
            return _make(provider, text, voice, out, side, how)
    if provider == "elevenlabs":
        try:
            return _make(provider, text, voice, out, side, how, around)
        except ModelRefused:  # kept under the model that reads it, so it's looked up again
            return synthesize(asked, provider, gender, voice, delivery=delivery, around=around)
    return _make(provider, text, voice, out, side, how)


@contextlib.contextmanager
def _below_playback():
    """Make a live line at a lower priority than the browser playing the video. A local voice working
    ahead ran the laptop flat out, and the browser's audio stuttered ("repeating the same word like
    it's buffering"); the recordings themselves were clean (171 Qwen lines transcribed, no repeats).
    Utility QoS cost Qwen ~12% of its speed (0.80x to 0.90x of real time), still ahead of playback."""
    if not _MAC:
        yield
        return
    import ctypes

    lib = ctypes.CDLL("/usr/lib/libSystem.dylib")
    lib.pthread_set_qos_class_self_np(0x11, 0)  # QOS_CLASS_UTILITY
    try:
        yield
    finally:
        lib.pthread_set_qos_class_self_np(0x15, 0)  # QOS_CLASS_DEFAULT, as the server's threads run


def _make(provider: str, text: str, voice: str, out: Path, side: Path, delivery: str | None = None,
          around: tuple[str, str] = ("", "")) -> tuple[Path, dict | None]:
    tmp = out.with_suffix(f".tmp.{out.suffix[1:]}")
    if provider in DIRECTED:
        timing = {"phonon": _phonon_tts, "qwen": _qwen_tts, "kokoro": _kokoro_tts}[provider](text, voice, tmp, delivery)
    elif provider == "elevenlabs":
        timing = _elevenlabs_checked(text, voice, tmp, delivery, around)
    else:
        timing = {"voicestudio": _voicestudio, "say": _say}[provider](text, voice, tmp)
    tmp.replace(out)
    if timing:
        side.write_text(json.dumps(timing), encoding="utf-8")
    return out, timing


def render_speech(text: str, voice: str) -> bool:
    """Make a VoiceStudio line's audio without timing its words (render_timing does that later), so
    a batch keeps one model loaded. False when it was already made."""
    voice, text, out, side = _entry(text, "voicestudio", "female", voice)
    if out.exists() and out.stat().st_size > 0 and side.exists():
        return False
    CACHE.mkdir(parents=True, exist_ok=True)
    audio = _vs_speak(text, voice)
    tmp = out.with_suffix(".tmp.mp3")
    tmp.write_bytes(audio)
    tmp.replace(out)
    side.write_text(json.dumps({"starts": [], "duration": _mp3_duration(audio), "untimed": True}), encoding="utf-8")
    return True


def render_timing(text: str, voice: str) -> None:
    """Time the words of a VoiceStudio line made by render_speech."""
    voice, text, out, side = _entry(text, "voicestudio", "female", voice)
    if side.exists() and json.loads(side.read_text(encoding="utf-8")).get("untimed"):
        _time_cached(text, out, side)


def _time_cached(text: str, out: Path, side: Path) -> dict:
    timing = _vs_time(text, out.read_bytes(), out.name)
    if timing and timing.get("starts"):  # a failed transcription keeps it untimed, to retry later
        side.write_text(json.dumps(timing), encoding="utf-8")
    return timing or json.loads(side.read_text(encoding="utf-8"))


def _align(text: str, group_starts: list[float]) -> list[float]:
    """Map the engine's word groups onto the text's words (counts can differ around numbers
    and punctuation; then spread proportionally)."""
    n = len(text.split())
    if not group_starts or n == 0:
        return []
    if len(group_starts) == n:
        return [round(x, 3) for x in group_starts]
    m = len(group_starts)
    return [round(group_starts[min(m - 1, round(i * (m - 1) / max(1, n - 1)))], 3) for i in range(n)]


# 192 kbps (Creator plan and up): 128 kbps MP3 smeared the voice's highs. A plan without it gets 128.
_el_formats = ["mp3_44100_192", "mp3_44100_128"]


def _el_format() -> str:
    return _el_formats[0]


def _el_downgrade(err: str) -> bool:
    """After an ElevenLabs refusal: whether it was the audio format, and a lower one is left to try."""
    if len(_el_formats) > 1 and "output_format" in err:
        _el_formats.pop(0)
        return True
    return False


# What ElevenLabs refused since engram started, so it isn't asked again: its newest model (a plan or a voice
# without it reads with Multilingual v2 instead), or the lines around a line.
_el_refused: set[str] = set()
STEADY_MODEL = "eleven_multilingual_v2"


class ModelRefused(TTSError):
    """ElevenLabs won't read with this model here: ask again with the steady one."""


def elevenlabs_model() -> str:
    model = settings.elevenlabs_model
    return STEADY_MODEL if model in _el_refused else model


def _el_context(model: str, around: tuple[str, str]) -> dict:
    """The lines before and after, for the request: they aren't read or billed, but the voice then says a
    line as part of what's being said rather than starting every sentence cold. (v3 can't take them.)"""
    if model == "eleven_v3" or "context" in _el_refused:
        return {}
    before, after = around
    return {k: v for k, v in (("previous_text", before[-300:]), ("next_text", after[:300])) if v.strip()}


def _el_retry(code: int, detail: str, model: str) -> bool:
    """After an ElevenLabs refusal: whether the same request is worth sending again (it's built without what
    was refused). Raises for a model or a voice that can't be used."""
    if _el_downgrade(detail):
        return True
    if ("previous_text" in detail or "next_text" in detail) and "context" not in _el_refused:
        _el_refused.add("context")
        return True
    if "voice_not_found" in detail:
        raise TTSError("That ElevenLabs voice isn't available. Its Default voices (Sarah, George, Matilda, Brian…) retire on "
                       "December 31, 2026: pick another in Settings › ElevenLabs.")
    if code in (400, 403, 404, 422) and "model" in detail.lower() and model != STEADY_MODEL:
        _el_refused.add(model)
        raise ModelRefused(f"ElevenLabs can't use {model} here: {detail[:160]}")
    return False


# ElevenLabs following the beat's delivery (ELEVENLABS_DIRECTED, off by default since every line would be
# recorded again): (stability, style, speed)
ELEVENLABS_DIRECTIONS = {
    "calm": (0.5, 0.25, 0.96), "hook": (0.42, 0.35, 0.95), "curious": (0.4, 0.35, 0.97), "warm": (0.45, 0.3, 0.95),
    "reveal": (0.38, 0.4, 0.92), "wry": (0.4, 0.4, 0.97), "grave": (0.5, 0.3, 0.9),
}


def elevenlabs_directed() -> bool:
    return os.environ.get("ELEVENLABS_DIRECTED", "").strip().lower() in ("1", "true", "yes", "on")


def elevenlabs_voice_settings(delivery: str | None = None) -> dict:
    """How ElevenLabs voices read. Multilingual v2: steady (high stability, no added style). An expressive setting
    (stability 0.35, style 0.25) swung the pitch up on emphasis; in a side-by-side listen the steadiest
    of three reads sounded best. Each can be overridden in Settings."""
    def num(key, default):
        try:
            return float(os.environ.get(key) or default)
        except ValueError:
            return default
    model = elevenlabs_model()
    if model == "eleven_v3":  # it takes only a stability, of 0, 0.5 or 1
        return {"stability": 0.5}
    if model.startswith("eleven_v4"):
        # v4 has two settings, and these are ElevenLabs' own defaults: lower stability wanders, higher goes flat,
        # and more similarity costs naturalness. How a line is said comes from its words and the lines around it.
        return {"stability": num("ELEVENLABS_STABILITY", 0.5), "similarity_boost": num("ELEVENLABS_SIMILARITY", 0.75)}
    # "warmer read" (an experiment, off by default): a little more expression, for a positive, warm
    # narrator (Lawson et al. 2021); a stability or style set in Settings still wins
    warm = warm_voice()
    if elevenlabs_directed():
        stability, style, speed = ELEVENLABS_DIRECTIONS[directing.resolve("", delivery)]
        return {"stability": num("ELEVENLABS_STABILITY", stability), "similarity_boost": num("ELEVENLABS_SIMILARITY", 0.8),
                "style": num("ELEVENLABS_STYLE", style), "speed": speed, "use_speaker_boost": True}
    return {"stability": num("ELEVENLABS_STABILITY", 0.55 if warm else 0.7), "similarity_boost": num("ELEVENLABS_SIMILARITY", 0.8),
            "style": num("ELEVENLABS_STYLE", 0.2 if warm else 0.0), "use_speaker_boost": True}


def warm_voice() -> bool:
    return os.environ.get("ENGRAM_WARM_VOICE", "").strip().lower() in ("1", "true", "yes", "on")


def _with_timestamps(base: str, headers: dict, model: str, name: str, text: str, voice: str, out: Path,
                     timeout: int = 60, delivery: str | None = None, around: tuple[str, str] = ("", "")) -> tuple[dict, dict]:
    """POST an ElevenLabs-style /with-timestamps request; write the audio, return (timing, response headers)."""
    import base64

    body = {"text": text}
    if model:
        body["model_id"] = model
    if "elevenlabs.io" in base:
        body["voice_settings"] = elevenlabs_voice_settings(delivery)
        body |= _el_context(model, around)
    req = urllib.request.Request(
        f"{base}/v1/text-to-speech/{voice}/with-timestamps?output_format={_el_format() if 'elevenlabs.io' in base else 'mp3_44100_128'}",
        data=json.dumps(body).encode(), headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
            resp_headers = dict(resp.headers)
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode(errors="replace")
        if "elevenlabs.io" in base and _el_retry(e.code, detail, model):
            return _with_timestamps(base, headers, model, name, text, voice, out, timeout, delivery, around)
        raise TTSError(f"{name} error {e.code}: {detail}") from e
    except urllib.error.URLError as e:
        raise TTSError(f"Could not reach {name}: {e.reason}") from e
    out.write_bytes(base64.b64decode(data["audio_base64"]))
    al = data.get("alignment") or data.get("normalized_alignment") or {}
    chars, starts = al.get("characters", []), al.get("character_start_times_seconds", [])
    ends = al.get("character_end_times_seconds", [])
    word_starts, prev_space = [], True
    for ch, st in zip(chars, starts):
        if not ch.isspace() and prev_space:
            word_starts.append(st)
        prev_space = ch.isspace()
    return {"starts": _align(text, word_starts), "duration": round(ends[-1], 3) if ends else None}, resp_headers


# how many more takes a line gets when the listen-back hears something other than the text
ELEVENLABS_RETAKES = 2


def _elevenlabs_checked(text: str, voice: str, out: Path, delivery: str | None = None,
                        around: tuple[str, str] = ("", "")) -> dict | None:
    """An ElevenLabs line, listened back to (listen.py): a take that adds, drops or garbles a word
    is recorded again, up to ELEVENLABS_RETAKES more times, keeping the take with the fewest slips.
    Off unless ELEVENLABS_CHECK=true: the recognizer misheard about one correctly read line in five
    (math especially: "three N" written "3n"), and each of those was recorded three times, which used
    up a month of credits in a day. The player's Misread button re-records a line when it's wrong."""
    from . import listen

    if os.environ.get("ELEVENLABS_CHECK", "false").strip().lower() not in ("true", "1", "yes", "on"):
        return _elevenlabs(text, voice, out, delivery, **({"around": around} if any(around) else {}))
    best = None
    for n in range(1 + ELEVENLABS_RETAKES):
        take = out.with_name(f"{out.stem}.take{n}{out.suffix}")
        timing = _elevenlabs(text, voice, take, delivery, **({"around": around} if any(around) else {}))
        slips = listen.check(text, take)
        if not slips:  # right, or nothing here to check with
            take.replace(out)
            if best:
                best[2].unlink(missing_ok=True)
            return timing
        if best is None or len(slips) < best[0]:
            if best:
                best[2].unlink(missing_ok=True)
            best = (len(slips), timing, take)
        else:
            take.unlink(missing_ok=True)
    best[2].replace(out)
    return best[1]


# A passage: a whole scene read in one request, so the voice carries its pace and intonation from
# sentence to sentence instead of starting every sentence cold. ElevenLabs takes up to 10,000
# characters at once; a passage stays well under that (export splits a longer scene).
PASSAGE_CHARS = 4000


def _el_passage(text: str, voice: str, out: Path, previous: str = "") -> dict:
    """One ElevenLabs request with timestamps: writes the audio, returns its character alignment
    ({"chars", "starts", "ends"}, one entry per character of `text`)."""
    import base64

    body = {"text": text, "model_id": elevenlabs_model()}
    if elevenlabs_voice_settings():
        body["voice_settings"] = elevenlabs_voice_settings()
    body |= _el_context(body["model_id"], (previous, ""))  # so the first sentence follows on from the line before
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps?output_format={_el_format()}",
        data=json.dumps(body).encode(), headers={"xi-api-key": settings.elevenlabs_key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode(errors="replace")
        if _el_retry(e.code, detail, body["model_id"]):
            return _el_passage(text, voice, out, previous)
        raise TTSError(f"ElevenLabs error {e.code}: {detail}") from e
    except urllib.error.URLError as e:
        raise TTSError(f"Could not reach ElevenLabs: {e.reason}") from e
    out.write_bytes(base64.b64decode(data["audio_base64"]))
    al = data.get("alignment") or {}
    return {"chars": al.get("characters", []), "starts": al.get("character_start_times_seconds", []),
            "ends": al.get("character_end_times_seconds", [])}


def synthesize_passage(lines: list[str], gender: str = "female", voice: str = "", previous: str = "") -> tuple[Path, dict]:
    try:
        return _passage(lines, gender, voice, previous)
    except ModelRefused:  # kept under the model that reads it, so it's looked up again
        return _passage(lines, gender, voice, previous)


def _passage(lines: list[str], gender: str, voice: str, previous: str) -> tuple[Path, dict]:
    """ElevenLabs audio for several lines read as one passage, plus where each line sits in it:
    {"text", "spans": [[first char, end char] per line], "chars", "starts", "ends"}. The lines are
    spelled as for a single line (speakable) and joined with spaces. Cached like a line; listened back
    to and retaken like one (see _elevenlabs_checked)."""
    from . import listen

    provider = "elevenlabs"
    if provider not in available():
        raise TTSError("ElevenLabs isn't set up")
    voice_id = _entry(lines[0], provider, gender, voice)[0]
    said = [speakable(t, provider) for t in lines]
    spans, at = [], 0
    for t in said:
        spans.append([at, at + len(t)])
        at += len(t) + 1
    text = " ".join(said)
    key = hashlib.sha256(json.dumps(["passage", voice_id, elevenlabs_model(), elevenlabs_voice_settings(), said, previous]).encode()).hexdigest()[:32]
    out, side = CACHE / f"{key}.mp3", CACHE / f"{key}.json"
    if out.exists() and side.exists():
        return out, json.loads(side.read_text(encoding="utf-8"))
    CACHE.mkdir(parents=True, exist_ok=True)
    check = os.environ.get("ELEVENLABS_CHECK", "false").strip().lower() in ("true", "1", "yes", "on")
    best = None
    for n in range(1 + (ELEVENLABS_RETAKES if check else 0)):
        take = out.with_name(f"{out.stem}.take{n}.mp3")
        al = _el_passage(text, voice_id, take, previous)
        slips = listen.check(text, take) if check else []
        if best is None or len(slips or []) < best[0]:
            if best:
                best[2].unlink(missing_ok=True)
            best = (len(slips or []), al, take)
        else:
            take.unlink(missing_ok=True)
        if not slips:
            break
    _, al, take = best
    take.replace(out)
    info = {"text": text, "spans": spans, **al}
    side.write_text(json.dumps(info), encoding="utf-8")
    return out, info


def _elevenlabs(text: str, voice: str, out: Path, delivery: str | None = None, around: tuple[str, str] = ("", "")) -> dict | None:
    headers = {"xi-api-key": settings.elevenlabs_key, "Content-Type": "application/json"}
    timing, _ = _with_timestamps("https://api.elevenlabs.io", headers, elevenlabs_model(), "ElevenLabs",
                                 text, voice, out, delivery=delivery, around=around)
    return timing


def _vs_post(path: str, data: bytes, content_type: str, timeout: int = 300) -> bytes:
    req = urllib.request.Request(f"{settings.voicestudio_url}{path}", data=data,
                                 headers={**_voicestudio_headers(), "Content-Type": content_type})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        raise TTSError(f"VoiceStudio error {e.code} on {path}: {e.read()[:300].decode(errors='replace')}") from e
    except urllib.error.URLError as e:
        raise TTSError(f"Could not reach VoiceStudio: {e.reason}") from e
    except (TimeoutError, OSError) as e:
        raise TTSError(f"VoiceStudio didn't answer {path} within {timeout} s: {e}") from e


def _multipart(fields: list[tuple[str, str]], file: tuple[str, bytes, str]) -> tuple[bytes, str]:
    import uuid

    b = uuid.uuid4().hex
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields]
    name, payload, mime = file
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                 f"Content-Type: {mime}\r\n\r\n".encode() + payload + b"\r\n")
    return b"".join(parts) + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"


# The recognizer writes "x1", "3" and "A" where the narration says "ex-one", "three" and "Ay".
# Letter names that are also common words ("you", "eye", "see", "why") aren't mapped.
_SPOKEN = {**dict(zip("zero one two three four five six seven eight nine ten eleven twelve".split(),
                      map(str, range(13)))),
           **{n: l for n, l in zip("ay eigh bee dee ef gee aitch jay kay el em en pee cue ar ess tee vee ve ex zee".split(),
                                   "a a b d f g h j k l m n p q r s t v v x z".split())}}


def _match_key(word: str) -> str:
    parts = re.sub(r"[^a-z0-9-]", "", word.lower()).replace("double-you", "w").split("-")
    return "".join(_SPOKEN.get(p, p) for p in parts)


def _heard_starts(text: str, heard: list[dict]) -> list[float]:
    """Start time for each word of `text`, from the recognizer's word timestamps. Words the
    recognizer heard differently (math spoken aloud, numbers as digits) get times interpolated
    between their matched neighbours."""
    import difflib

    words = text.split()
    n = len(words)
    if not heard or not n:
        return []
    starts: list[float | None] = [None] * n
    a = [_match_key(w) for w in words]
    b = [_match_key(str(h.get("word", ""))) for h in heard]
    used = set()
    for blk in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            starts[blk.a + k] = float(heard[blk.b + k]["start"])
            used.add(blk.b + k)
    # one heard word for two spoken ones: "x1" for "x one", "R2" for "R two"
    for j, key in enumerate(b):
        if j in used or not key:
            continue
        for i in range(n - 1):
            if starts[i] is None and starts[i + 1] is None and a[i] + a[i + 1] == key:
                starts[i] = float(heard[j]["start"])
                break
    if starts[0] is None:
        starts[0] = float(heard[0]["start"])
    end = float(heard[-1].get("end") or heard[-1]["start"])
    i = 0
    while i < n:  # fill each run of unmatched words evenly up to the next known start
        if starts[i] is None:
            j = i
            while j < n and starts[j] is None:
                j += 1
            lo, hi = starts[i - 1], (starts[j] if j < n else end)
            for k in range(i, j):
                starts[k] = lo + (hi - lo) * (k - i + 1) / (j - i + 1)
            i = j
        i += 1
    for k in range(1, n):  # never step backwards
        starts[k] = max(starts[k], starts[k - 1])
    return [round(s, 3) for s in starts]


_MP3_KBPS = {1: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],  # MPEG-1 layer III
             2: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]}   # MPEG-2 and 2.5
_MP3_RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}


def _mp3_duration(data: bytes) -> float | None:
    """Length of an MP3 in seconds, from its frame headers (no audio library needed). Counts
    every frame, so it's right for VBR too; a Xing/Info header frame holds no audio and is skipped."""
    i = 0
    if data[:3] == b"ID3" and len(data) >= 10:  # skip an ID3v2 tag (its size is syncsafe)
        i = 10 + (data[6] << 21 | data[7] << 14 | data[8] << 7 | data[9]) + (10 if data[5] & 0x10 else 0)
    samples = rate = 0
    while i + 4 <= len(data):
        b1, b2 = data[i + 1], data[i + 2]
        ver, layer, kbps_i, rate_i = b1 >> 3 & 3, b1 >> 1 & 3, b2 >> 4, b2 >> 2 & 3
        if data[i] != 0xFF or b1 & 0xE0 != 0xE0 or ver == 1 or layer != 1 or kbps_i in (0, 15) or rate_i == 3:
            if samples:
                break  # trailing ID3v1 tag or junk after the last frame
            i += 1  # still looking for the first frame
            continue
        rate = _MP3_RATES[ver][rate_i]
        per_frame = 1152 if ver == 3 else 576
        size = per_frame // 8 * _MP3_KBPS[1 if ver == 3 else 2][kbps_i] * 1000 // rate + (b2 >> 1 & 1)
        if not (samples == 0 and (b"Xing" in data[i + 4:i + 48] or b"Info" in data[i + 4:i + 48])):
            samples += per_frame
        i += size
    return round(samples / rate, 3) if samples else None


def _vs_speak(text: str, voice: str) -> bytes:
    model, extra = settings.voicestudio_model, {}
    if voice.startswith("design:"):  # a designed narrator: OmniVoice's own voice shaped by the description
        import zlib

        key = voice.split(":", 1)[1]
        instruct = next((d for k, _, d in VOICESTUDIO_NARRATORS if k == key), "")
        model, voice, extra = "omnivoice", "default", {"instruct": instruct, "seed": zlib.crc32(key.encode()) % 100_000}
    elif ":" in voice:  # an engine's preset voice, spoken through that engine
        model, voice = voice.split(":", 1)
    try:
        return _vs_post("/v1/audio/speech", json.dumps({
            "model": model, "input": text, "voice": voice,
            "response_format": "mp3", "language": "en", **extra}).encode(), "application/json")
    except TTSError as e:
        # an engine listed as available whose weights never downloaded: stop offering its voices
        if model != settings.voicestudio_model and "error 503" in str(e) and "could not load" in str(e):
            _vs_broken.add(model)
        raise


def _vs_time(text: str, audio: bytes, name: str) -> dict | None:
    # time the words by transcribing the take (WhisperX aligns words to ±10-30 ms). It drops some
    # numbers and lone letters ("of Ay, which is three, three" came back "of , which is ."), even
    # with the script as a prompt; those words are interpolated between their timed neighbours.
    body, ctype = _multipart([("model", "whisper-1"), ("language", "en"), ("response_format", "verbose_json"),
                              ("timestamp_granularities[]", "word")], (name, audio, "audio/mpeg"))
    try:
        data = json.loads(_vs_post("/v1/audio/transcriptions", body, ctype))
    except (TTSError, ValueError):
        # the audio is fine. Still return its length, so synthesize writes the sidecar and the cache
        # serves this take next time instead of making a new one; empty starts make the frontend and
        # export spread the words over the clip.
        duration = _mp3_duration(audio)
        return {"starts": [], "duration": duration} if duration else None
    heard = [w for w in data.get("words") or [] if "start" in w]
    duration = data.get("duration") or (heard[-1].get("end") if heard else None)
    return {"starts": _heard_starts(text, heard), "duration": round(float(duration), 3) if duration else None,
            "heard": data.get("text", "")}


def _voicestudio(text: str, voice: str, out: Path) -> dict | None:
    audio = _vs_speak(text, voice)
    out.write_bytes(audio)
    return _vs_time(text, audio, out.name)


def _load_qwen(repo: str):
    """The Qwen3-TTS model for presets or for cloning; only one is kept loaded (8 GB Macs)."""
    if _qwen["repo"] != repo:
        import gc

        _qwen.update(repo=None, model=None)
        gc.collect()
        if _qwen_backend() == "mlx":
            import mlx.core as mx
            from mlx_audio.tts.utils import load_model

            mx.clear_cache()
            model = load_model(repo)
            _qwen_decode_in_parts(model)
            _qwen.update(model=model, repo=repo)
        else:
            import torch

            torch.cuda.empty_cache()
            _qwen.update(model=_CudaQwen(repo), repo=repo)
    return _qwen["model"]


def _qwen_decode_in_parts(model) -> None:
    """Turn a line's codes into sound a few seconds at a time. mlx-audio decodes a cloned line and its
    whole reference clip in one go, which peaked at 6.4 GB for one line; in parts, with the 25 frames of
    context Qwen's own chunked decoder keeps, it's 4.8 GB. Still heavy for an 8 GB Mac: Phonon is lighter."""
    import mlx.core as mx

    tokenizer = getattr(model, "speech_tokenizer", None)
    if tokenizer is None:
        return

    def decode(codes, part: int = 40, context: int = 25):
        codes = mx.transpose(codes, (0, 2, 1))  # to [1, codebooks, frames]
        frames, out = codes.shape[-1], []
        for at in range(0, frames, part):
            before = min(at, context)
            sound = tokenizer.decoder(codes[..., at - before : at + part]).squeeze(1)[0]
            out.append(sound[before * tokenizer.decoder.total_upsample :])
            mx.eval(out[-1])
        audio = mx.concatenate(out)
        return audio[None], mx.array([audio.shape[0]])

    tokenizer.decode = decode


# For a YouTube video the narrator has to sound like one person, so lines aren't independent takes.
# A preset speaker gets one anchor clip, made once (the best of a few takes), and every line is then
# cloned from it with a fixed seed: in a test of five lines, the speaker's pitch varied by 12 Hz this
# way against 76 Hz for separate takes (one line came out a noticeably higher voice). Then each line
# is evened out: pace pulled part of the way toward ~160 words a minute, with the delivery's pauses
# and one loudness (delivery.finish).
QWEN_SEED = 7
QWEN_ANCHOR_TEXT = ("Here is a steady, clear explanation, one idea at a time, "
                    "so every step makes sense before we move on to the next.")
QWEN_PACE = 160  # words a minute
# how much of a line's own pace difference survives: at 0.4 every line landed within 5 words a minute of
# the last (ElevenLabs varies by 20), which is what made it sound read out
QWEN_PACE_KEEP = 0.7
ANCHORS = VOICES_DIR / ".anchors"


def _qwen_generate(model, text: str, seed: int = QWEN_SEED, **kw):
    import numpy as np

    _qwen_seed(seed)
    parts = [np.array(r.audio, dtype=np.float32).reshape(-1)
             for r in model.generate(text=" ".join(text.split()), lang_code="english", temperature=QWEN_TEMPERATURE, **kw)]
    return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)


def _pitch(audio, rate: int) -> float:
    """The median pitch of the voiced parts, in Hz (autocorrelation; 0 when none is found)."""
    import numpy as np

    n, found = 1024, []
    for at in range(0, len(audio) - n, 512):
        f = audio[at:at + n]
        if np.sqrt(np.mean(f ** 2)) < 0.02:
            continue
        f = f - f.mean()
        ac = np.correlate(f, f, "full")[n - 1:]
        lo, hi = rate // 300, rate // 60
        k = lo + int(np.argmax(ac[lo:hi]))
        if ac[k] > 0.4 * ac[0]:
            found.append(rate / k)
    return float(np.median(found)) if found else 0.0


def _speech_span(audio, rate: int) -> tuple[int, int]:
    """First and last sample above a speech level (its leading and trailing silence excluded)."""
    import numpy as np

    env = np.convolve(np.abs(audio), np.ones(rate // 50) / (rate // 50), mode="same")
    on = np.where(env > 0.01)[0]
    return (int(on[0]), int(on[-1])) if len(on) else (0, len(audio))


def _words_a_minute(text: str, audio, rate: int) -> float:
    lo, hi = _speech_span(audio, rate)
    return 60 * len(re.findall(r"[\w'’-]+", text)) / max(0.2, (hi - lo) / rate)


def _qwen_anchor(speaker: str) -> Path:
    """The preset speaker's reference clip, made once: of three takes, the one closest to the pace."""
    path = ANCHORS / f"{speaker}.wav"
    if path.exists():
        return path
    import numpy as np

    model = _load_qwen(QWEN_MODEL)
    takes = []
    for seed in (QWEN_SEED, QWEN_SEED + 1, QWEN_SEED + 2):
        _qwen_seed(seed)
        audio = np.concatenate([np.array(r.audio, dtype=np.float32).reshape(-1) for r in model.generate(
            text=QWEN_ANCHOR_TEXT, voice=speaker, lang_code="english", temperature=QWEN_TEMPERATURE)])
        takes.append((abs(_words_a_minute(QWEN_ANCHOR_TEXT, audio, model.sample_rate) - QWEN_PACE), audio))
    ANCHORS.mkdir(parents=True, exist_ok=True)
    _write_wav(path, min(takes, key=lambda t: t[0])[1], model.sample_rate)
    path.with_suffix(".txt").write_text(QWEN_ANCHOR_TEXT, encoding="utf-8")
    return path


def _write_wav(path: Path, audio, rate: int) -> None:
    import wave

    import numpy as np

    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm.tobytes())


def _even_out(text: str, audio, rate: int, delivery: str = "calm"):
    """The pace pulled toward QWEN_PACE, faster or slower by the delivery (pitch kept)."""
    import numpy as np

    pace = _words_a_minute(text, audio, rate)
    want = QWEN_PACE + (pace - QWEN_PACE) * QWEN_PACE_KEEP
    want *= directing.DIRECTIONS[delivery].speed / directing.DIRECTIONS["calm"].speed
    tempo = min(1.3, max(0.8, want / pace))
    exe = os.environ.get("ENGRAM_FFMPEG") or shutil.which("ffmpeg")
    if exe and abs(tempo - 1) > 0.03:  # atempo changes speed and keeps the pitch
        raw = subprocess.run([exe, "-v", "error", "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "-",
                              "-af", f"atempo={tempo:.4f}", "-f", "f32le", "-"],
                             input=audio.astype("<f4").tobytes(), capture_output=True)
        if raw.returncode == 0 and raw.stdout:
            audio = np.frombuffer(raw.stdout, dtype="<f4")
    return audio


def _write_directed(text: str, audio, rate: int, out: Path, delivery: str, starts: list[float] | None = None) -> dict:
    """The finished clip (delivery.finish) on disk, and its timing sidecar."""
    audio, starts = directing.finish(text, audio, rate, delivery, starts)
    _write_wav(out, audio, rate)
    return {"starts": starts, "duration": round(len(audio) / rate, 3)}


_ref_pitch: dict = {}


def _voice_pitch(ref: Path, rate: int) -> float:
    """The reference clip's pitch, measured once per clip."""
    import wave

    import numpy as np

    key = (str(ref), ref.stat().st_mtime)
    if key not in _ref_pitch:
        with wave.open(str(ref)) as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
        _ref_pitch[key] = _pitch(pcm, rate) if w.getframerate() == rate else 0.0
    return _ref_pitch[key]


# Rendering ahead on a GPU, lines are made several at a time: the model's speed is bound by launching
# small steps, not by the GPU's arithmetic, so a batch of 8 costs about what one line does. Measured on
# an RTX 5070 Ti (16 GB): 8 lines at once made speech ~5x faster than one at a time, in 6.6 GB.
QWEN_BATCH = max(1, int(os.environ.get("QWEN_BATCH", "8")))
QWEN_FRAMES = 12  # the 12Hz models make 12 frames a second of speech


def _qwen_cap(text: str) -> int:
    """The most frames a line may take: three times its length at a slow 120 words a minute, plus
    4 seconds. A take that never says it's done otherwise runs to the model's 2048-frame limit (170 s
    of noise), and in a batch it holds up every other line and can run the GPU out of memory."""
    return int(QWEN_FRAMES * (4 + 3 * len(text.split()) / 2))


def _qwen_ran_on(text: str, audio, rate: int) -> bool:
    """Whether a take is far longer than its words could be (it hit the cap rather than finishing)."""
    return len(audio) / rate > 0.9 * _qwen_cap(text) / QWEN_FRAMES


def _qwen_reference(voice: str) -> tuple[Path, str | None]:
    """The clip a voice is cloned from (a preset speaker's anchor, made once) and what it says."""
    if voice.startswith("clone:"):
        ref = VOICES_DIR / f"{voice.split(':', 1)[1]}.wav"
        if not ref.exists():
            raise TTSError(f"No reference clip for the cloned voice {voice} ({ref})")
    else:
        ref = _qwen_anchor(voice)
    said = ref.with_suffix(".txt")
    return ref, said.read_text(encoding="utf-8").strip() if said.exists() else None


def _qwen_batch(texts: list[str], voice: str) -> tuple[list, int]:
    """Several lines in one voice, made together where the backend can (CUDA), with the same pitch
    check per line as _qwen_tts: lines whose pitch drifted are redone together with the next seed."""
    with _qwen_lock:
        ref, said = _qwen_reference(voice)
        model = _load_qwen(QWEN_CLONE_MODEL)
        rate = model.sample_rate

        def make(lines: list[str], seed: int) -> list:
            if not hasattr(model, "generate_batch"):  # MLX: one line at a time
                return [_qwen_generate(model, t, seed=seed, ref_audio=str(ref), ref_text=said) for t in lines]
            _qwen_seed(seed)
            return model.generate_batch([" ".join(t.split()) for t in lines], str(ref), said, lang_code="english",
                                        temperature=QWEN_TEMPERATURE, max_new_tokens=max(map(_qwen_cap, lines)))

        audios = make(texts, QWEN_SEED)
        target = _voice_pitch(ref, rate)
        # how far a take is from right: running on is the worst, then the pitch drifting from the voice's own
        off = lambda t, a: (99 if not len(a) or _qwen_ran_on(t, a, rate)
                            else abs(_pitch(a, rate) - target) / target if target else 0)
        for seed in (QWEN_SEED + 1, QWEN_SEED + 2):
            redo = [i for i, a in enumerate(audios) if off(texts[i], a) > 0.15]
            if not redo:
                break
            for i, again in zip(redo, make([texts[i] for i in redo], seed)):
                if off(texts[i], again) < off(texts[i], audios[i]):
                    audios[i] = again
    # a line that still ran on is left out (empty): it isn't cached, and playback makes it live instead
    return [a if len(a) and not _qwen_ran_on(t, a, rate) else a[:0]
            for t, a in zip(texts, audios)], rate


def render_qwen(lines: list, voice: str = "", gender: str = "female", log=None) -> dict:
    """Make every line's Qwen3-TTS audio that isn't cached yet, QWEN_BATCH lines at a time, into the
    same cache entries synthesize() reads, so playback and exports find them. A line is its text, or
    (text, delivery) (see narration.directed_lines). Returns the counts."""
    if "qwen" not in available():
        raise TTSError("Qwen3-TTS isn't available (scripts/get-qwen.sh or get-qwen.ps1 installs it)")
    todo, seen, cached_n = [], set(), 0
    for line in lines:
        line, delivery = (line, None) if isinstance(line, str) else line
        if not line.strip():
            continue
        how = directing.resolve(line, delivery)
        resolved, text, out, side = _entry(line, "qwen", gender, voice, delivery)
        if out in seen:
            continue
        seen.add(out)
        if out.exists() and out.stat().st_size > 0 and side.exists():
            cached_n += 1
        else:
            todo.append((resolved, text, out, side, how))
    CACHE.mkdir(parents=True, exist_ok=True)
    counts = {"made": 0, "failed": 0}

    def render(chunk: list) -> None:
        try:
            audios, rate = _qwen_batch([t for _, t, *_ in chunk], chunk[0][0])
        except Exception as e:  # out of GPU memory (another app took some): free it, then halve the batch
            if "out of memory" not in str(e).lower() or len(chunk) == 1:
                raise
            _free_gpu()
            half = len(chunk) // 2
            render(chunk[:half])
            render(chunk[half:])
            return
        for (_, text, out, side, how), audio in zip(chunk, audios):
            if not len(audio):
                counts["failed"] += 1  # left uncached: playback makes it live instead
                continue
            tmp = out.with_suffix(".tmp.wav")
            timing = _write_directed(text, _even_out(text, audio, rate, how), rate, tmp, how)
            tmp.replace(out)
            side.write_text(json.dumps(timing), encoding="utf-8")
            counts["made"] += 1

    for at in range(0, len(todo), QWEN_BATCH):
        render(todo[at:at + QWEN_BATCH])
        # every batch has different lengths, so PyTorch's pool of freed GPU memory kept growing (13 GB
        # held for 2 GB in use after a lesson and a half); on Windows that spills into system RAM
        _free_gpu()
        if log:
            log(f"qwen: {counts['made'] + counts['failed']}/{len(todo)} lines made{_gpu_note()}")
    return {"made": counts["made"], "already": cached_n, "failed": counts["failed"]}


def _free_gpu() -> None:
    if _qwen_backend() == "cuda":
        import gc

        import torch

        gc.collect()
        torch.cuda.empty_cache()


def _gpu_note() -> str:
    """GPU memory in use, for progress lines (a steady climb would show a leak)."""
    if _qwen_backend() != "cuda":
        return ""
    import torch

    return f" (GPU {torch.cuda.memory_allocated() / 2**30:.1f} GB in use, {torch.cuda.memory_reserved() / 2**30:.1f} GB held)"


def _load_phonon():
    if _phonon["model"] is None:
        from mlx_audio.tts.utils import load_model

        _phonon["model"] = load_model(_phonon_file(PHONON_MODEL, "model.safetensors").parent)
    return _phonon["model"]


def _phonon_pace(model, slow: float) -> None:
    """Set how drawn out Phonon speaks. It was trained with a duration input that mlx-audio holds at 0,
    its own ~205 words a minute. 1 gives ~165 and 1.6 ~155, with longer pauses and the same words; below
    -0.3 or at 2.5 it drops some."""
    import mlx.core as mx

    flow = model.flow_lm
    if getattr(flow, "duration_delta", None) is None:
        return
    embedding = flow.duration_delta(mx.array([float(slow)]))
    if flow.num_speakers is not None:
        embedding = embedding + flow.num_speakers(mx.array([1], dtype=mx.int32))
    flow._conditioning_embedding = embedding
    mx.eval(embedding)


def _phonon_tts(text: str, voice: str, out: Path, delivery: str = "calm") -> dict:
    import numpy as np

    file = _phonon_file(PHONON_VOICES_REPO, f"voices/{PHONON_VOICES[voice][2]}.safetensors") if voice in PHONON_VOICES else None
    if file is None:
        raise TTSError(f"The Phonon voice {voice!r} isn't downloaded (scripts/get-phonon.sh)")
    # hyphens join a spoken part to its caption word ("O-of-n"); they aren't part of what's said
    said = " ".join(re.sub(r"(?<=\w)-(?=\w)", " ", text).split())
    best = None
    with _phonon_lock:
        model = _load_phonon()
        rate = model.sample_rate
        _phonon_pace(model, directing.DIRECTIONS[delivery].slow)
        for seed in (7, 8, 9):
            _qwen_seed(seed)
            audio = np.concatenate([np.array(r.audio, dtype=np.float32).reshape(-1) for r in model.generate(text=said, voice=str(file))])
            pace = _words_a_minute(said, audio, rate) if len(audio) else 0
            off = max(0, 70 - pace, pace - 330)  # cut short or run on: another take
            if len(audio) and (best is None or off < best[0]):
                best = (off, audio)
            if len(audio) and not off:
                break
    if best is None:
        raise TTSError("Phonon returned no audio")
    return _write_directed(text, best[1], rate, out, delivery)


def _qwen_tts(text: str, voice: str, out: Path, delivery: str = "calm") -> dict:
    if voice.startswith("clone:"):
        ref = VOICES_DIR / f"{voice.split(':', 1)[1]}.wav"
        if not ref.exists():
            raise TTSError(f"No reference clip for the cloned voice {voice} ({ref})")
    with _qwen_lock:
        if not voice.startswith("clone:"):
            ref = _qwen_anchor(voice)  # a preset speaker: cloned from its anchor, so every line is the same voice
        said = ref.with_suffix(".txt")
        model = _load_qwen(QWEN_CLONE_MODEL)
        rate = model.sample_rate
        kw = {"ref_audio": str(ref), "ref_text": said.read_text(encoding="utf-8").strip() if said.exists() else None}
        audio = _qwen_generate(model, text, **kw)
        # a take whose pitch drifted from the voice's own (a short punchy line came out 25% higher,
        # like a different speaker) gets up to two more tries; the closest one is kept
        target = _voice_pitch(ref, rate)
        # a take that ran on (never said it was done) is redone too, like one whose pitch drifted
        off = lambda a: (99 if not len(a) or _qwen_ran_on(text, a, rate)
                         else abs(_pitch(a, rate) - target) / target if target else 0)
        for seed in (QWEN_SEED + 1, QWEN_SEED + 2):
            if off(audio) <= 0.15:
                break
            again = _qwen_generate(model, text, seed=seed, **kw)
            if off(again) < off(audio):
                audio = again
    if not len(audio):
        raise TTSError("Qwen3-TTS returned no audio")
    if _qwen_ran_on(text, audio, rate):  # not cached: the player reads it with another voice
        raise TTSError("Qwen3-TTS didn't finish the line in three tries")
    return _write_directed(text, _even_out(text, audio, rate, delivery), rate, out, delivery)


def _kokoro_tts(text: str, voice: str, out: Path, delivery: str = "calm") -> dict:
    kokoro = _load_kokoro()
    # letter names joined by hyphens are spoken as separate words; each caption word's timing is
    # its first piece's
    pieces = [LETTER_JOIN.sub(r"\1 ", w).split() or [w] for w in text.split()]
    firsts = [sum(len(p) for p in pieces[:i]) for i in range(len(pieces))]
    spoken = " ".join(" ".join(p) for p in pieces)
    with _kokoro_lock:
        samples, rate, timings = kokoro.create_timed(spoken, voice=voice, speed=directing.DIRECTIONS[delivery].speed, lang="en-us")
    starts = _word_starts(kokoro, spoken.split(), timings) if timings else None
    return _write_directed(text, samples, rate, out, delivery, [starts[k] for k in firsts] if starts else None)


def _word_starts(kokoro, words: list[str], timings) -> list[float]:
    """Each word's start, found on the phoneme timeline. espeak runs short words together ("on
    the" is one group, "ɔnðə"), so counting space-separated groups put every later word a group
    early and the animation drifted off the voice. Each word is phonemized alone and matched into
    the spoken phonemes instead."""
    import difflib

    seq = [t for t in timings if t.phoneme.strip()]
    spoken = "".join(t.phoneme for t in seq)
    marks, flat = [], ""
    for w in words:
        marks.append(len(flat))
        flat += re.sub(r"\s+", "", kokoro.tokenizer.phonemize(w, "en-us"))
    marks.append(len(flat))
    to_spoken = {}
    for a, b, n in difflib.SequenceMatcher(None, flat, spoken, autojunk=False).get_matching_blocks():
        for i in range(n):
            to_spoken[a + i] = b + i
    starts: list[float | None] = []
    for i in range(len(words)):
        hit = next((to_spoken[j] for j in range(marks[i], marks[i + 1]) if j in to_spoken), None)
        starts.append(seq[hit].start if hit is not None else None)
    # a word with no match sits between its neighbors; never before the word ahead of it
    known = [(i, s) for i, s in enumerate(starts) if s is not None]
    if not known:
        groups, word = [], False
        for t in timings:
            if t.phoneme == " ":
                word = False
            elif not word:
                groups.append(t.start)
                word = True
        return _align(" ".join(words), groups)
    out, prev = [], 0.0
    for i, s in enumerate(starts):
        if s is None:
            lo = max((k, v) for k, v in known if k < i) if any(k < i for k, _ in known) else (-1, seq[0].start)
            hi = min((k, v) for k, v in known if k > i) if any(k > i for k, _ in known) else (len(words), seq[-1].start)
            s = lo[1] + (hi[1] - lo[1]) * (i - lo[0]) / (hi[0] - lo[0])
        prev = max(prev, s)
        out.append(round(prev, 3))
    return out


def _say(text: str, voice: str, out: Path) -> None:
    # `say` writes AIFF; afconvert (also built in) turns it into AAC, which every browser plays.
    aiff = out.with_suffix(".aiff")
    try:
        subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True, capture_output=True, timeout=120)
        subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", str(aiff), str(out)], check=True, capture_output=True, timeout=120)
    except subprocess.CalledProcessError as e:
        raise TTSError(f"macOS say failed: {e.stderr.decode(errors='replace')[:300]}") from e
    finally:
        aiff.unlink(missing_ok=True)


# ---------- OpenAI-compatible speech, for other apps on this computer ----------
# POST /v1/audio/speech (the request Kokoro-FastAPI answers), so the secretary plugin and anything
# else that speaks that API can read aloud with engram's Kokoro, with no separate Kokoro server.
# The voice "engram" (or none) is engram's own Kokoro voice; a mix such as "af_bella(2)+af_sky"
# blends voicepacks by weight, as Kokoro-FastAPI does.

SPEECH_FORMATS = {"mp3": "audio/mpeg", "wav": "audio/wav", "opus": "audio/ogg", "flac": "audio/flac", "aac": "audio/aac", "pcm": "audio/pcm"}
_MIX_PART = re.compile(r"^\s*([A-Za-z0-9_]+)\s*(?:\(\s*(\d+(?:\.\d+)?)\s*\))?\s*$")


def _kokoro_voice(kokoro, voice: str):
    name = (voice or "").strip()
    if not name or name.lower() in ("engram", "default"):
        return settings.voices["kokoro"]["female"]
    known = set(kokoro.get_voices())
    parts = [_MIX_PART.match(p) for p in name.split("+")]
    if not all(parts):
        raise TTSError(f"'{voice}' isn't a Kokoro voice or a mix such as af_bella(2)+af_sky")
    for m in parts:
        if m.group(1) not in known:
            raise TTSError(f"Kokoro has no voice '{m.group(1)}'")
    if len(parts) == 1:
        return parts[0].group(1)
    weights = [float(m.group(2) or 1) for m in parts]
    total = sum(weights) or 1.0
    return sum(kokoro.get_voice_style(m.group(1)) * (w / total) for m, w in zip(parts, weights))


def openai_speech(text: str, voice: str = "", speed: float = 1.0, fmt: str = "mp3") -> tuple[bytes, str]:
    """Kokoro audio for `text` in `fmt`, as (bytes, MIME type). Raises TTSError when Kokoro isn't
    installed or the request can't be read."""
    import io

    import numpy as np
    import soundfile as sf

    fmt = (fmt or "mp3").lower()
    if fmt not in SPEECH_FORMATS:
        raise TTSError(f"response_format must be one of {', '.join(SPEECH_FORMATS)}")
    if "kokoro" not in available():
        raise TTSError("Kokoro isn't installed in engram (run scripts/get-kokoro.sh)")
    text = (text or "").strip()
    if not text:
        raise TTSError("input is empty")
    kokoro = _load_kokoro()
    style = _kokoro_voice(kokoro, voice)
    speed = min(2.0, max(0.5, float(speed or 1.0)))
    with _below_playback(), _kokoro_lock:
        samples, rate = kokoro.create(text, voice=style, speed=speed, lang="en-us")
    samples = np.asarray(samples, dtype=np.float32)
    if fmt == "pcm":  # raw 16-bit little-endian mono, as OpenAI sends it
        return (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes(), SPEECH_FORMATS[fmt]
    wav = io.BytesIO()
    sf.write(wav, samples, rate, format="WAV")
    if fmt == "wav":
        return wav.getvalue(), SPEECH_FORMATS[fmt]
    from .export import ExportError, ffmpeg

    try:
        exe = ffmpeg()
    except ExportError as e:
        raise TTSError(f"{fmt} needs ffmpeg (brew install ffmpeg), or ask for wav") from e
    # no ID3 tag or Xing frame: callers join MP3 clips end to end
    codec = {"mp3": ["-f", "mp3", "-b:a", "128k", "-id3v2_version", "0", "-write_xing", "0"], "opus": ["-f", "ogg", "-c:a", "libopus"],
             "flac": ["-f", "flac"], "aac": ["-f", "adts", "-c:a", "aac"]}[fmt]
    run = subprocess.run([exe, "-v", "error", "-f", "wav", "-i", "pipe:0", *codec, "pipe:1"],
                         input=wav.getvalue(), capture_output=True, timeout=120)
    if run.returncode != 0 or not run.stdout:
        raise TTSError(f"ffmpeg couldn't make {fmt}: {run.stderr.decode(errors='replace')[-300:]}")
    return run.stdout, SPEECH_FORMATS[fmt]
