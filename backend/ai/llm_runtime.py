import os
import re
import subprocess
import threading
import time
import requests
from typing import Any, Dict, List, Optional, Tuple

from backend.app_paths import get_app_root

_SHARED_LLAMA_CACHE: Dict[Tuple[str, int, int], Any] = {}
_SHARED_LLAMA_LOCK = threading.Lock()


def _safe_log(msg: str) -> None:
    try:
        print(msg)
    except Exception:
        try:
            print(msg.encode("ascii", errors="replace").decode("ascii"))
        except Exception:
            pass


class LLMRuntime:
    """Thread-safe lifecycle manager for local GGUF (llama-cpp-python) and Ollama fallback."""

    _NVIDIA_GPU_CACHE: Optional[Dict[str, Any]] = None

    def __init__(
        self,
        ollama_url: str = "http://localhost:11434",
        model_name: str = "qwen2.5:3b",
    ):
        self.ollama_url = ollama_url
        self.model_name = model_name
        self.models_dir = os.path.join(get_app_root(), "models")
        self.llama_engine = None
        self._llama_lock = threading.Lock()
        self.model_path = self.find_gguf_model()
        self._last_ollama_check_time = 0.0
        self._ollama_cached_status = False

    def reload_config(self):
        self.model_path = self.find_gguf_model()

    def find_gguf_model(self) -> Optional[str]:
        """Locate embedded GGUF model under bundle/app models directories."""
        app_root = get_app_root()
        candidate_dirs = [
            self.models_dir,
            os.path.join(app_root, "_internal", "models"),
        ]
        env_models = os.environ.get("STORE_AI_MODELS_DIR", "").strip()
        if env_models:
            candidate_dirs.insert(0, env_models)

        seen_dirs: List[str] = []
        for d in candidate_dirs:
            norm_d = os.path.abspath(d)
            if norm_d not in seen_dirs:
                seen_dirs.append(norm_d)

        priority_names = [
            "qwen3-4b.gguf",
            "Qwen3-4B-Q4_K_M.gguf",
            "qwen2.5-3b.gguf",
            "qwen2.5-3b-instruct-q4_k_m.gguf",
            "qwen2.5-3b-instruct.gguf",
            "Qwen2.5-3B-Instruct-Q4_K_M.gguf",
            "qwen3.5-4b.gguf",
            "qwen3.5-4b-q4_k_m.gguf",
        ]

        for m_dir in seen_dirs:
            if not os.path.exists(m_dir):
                continue
            for name in priority_names:
                p = os.path.join(m_dir, name)
                if os.path.exists(p) and os.path.getsize(p) > 1_000_000:
                    return p
            try:
                for f in os.listdir(m_dir):
                    if f.endswith(".gguf"):
                        p = os.path.join(m_dir, f)
                        if os.path.getsize(p) > 1_000_000:
                            return p
            except Exception:
                pass
        return None

    @classmethod
    def detect_nvidia_gpu(cls) -> Dict[str, Any]:
        """Probe NVIDIA GPU availability and VRAM via nvidia-smi (cached per process)."""
        if cls._NVIDIA_GPU_CACHE is not None:
            return cls._NVIDIA_GPU_CACHE
        info: Dict[str, Any] = {"available": False, "name": "", "vram_total_mb": 0, "vram_free_mb": 0}
        try:
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=name,memory.total,memory.free",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=2,
                creationflags=creation_flags,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                first_line = proc.stdout.strip().splitlines()[0]
                parts = [p.strip() for p in first_line.split(",")]
                if parts and parts[0]:
                    total_mb = int(float(parts[1])) if len(parts) > 1 and parts[1].replace(".", "", 1).isdigit() else 0
                    free_mb = int(float(parts[2])) if len(parts) > 2 and parts[2].replace(".", "", 1).isdigit() else total_mb
                    info = {
                        "available": True,
                        "name": parts[0],
                        "vram_total_mb": total_mb,
                        "vram_free_mb": free_mb,
                    }
        except Exception:
            pass
        cls._NVIDIA_GPU_CACHE = info
        return info

    @classmethod
    def resolve_gpu_layers(cls) -> int:
        """Select GPU offload layers when NVIDIA GPU and llama.cpp GPU backend are both available, else CPU."""
        env_val = os.environ.get("STORE_AI_GPU_LAYERS", "").strip()
        if env_val:
            try:
                return int(env_val)
            except ValueError:
                pass
        try:
            import llama_cpp

            fn = getattr(llama_cpp, "llama_supports_gpu_offload", None)
            if not (callable(fn) and fn()):
                return 0
            gpu_info = cls.detect_nvidia_gpu()
            if not gpu_info.get("available"):
                return 0
            vram_mb = gpu_info.get("vram_free_mb") or gpu_info.get("vram_total_mb") or 0
            if vram_mb >= 1200:
                # Measured on an RTX 3050 4GB: half the layers answer 2.5x faster than all of them
                return 18
        except Exception:
            pass
        return 0

    def get_llama(self):
        """Lazily load and share GGUF Llama engine across instances."""
        with self._llama_lock:
            if self.llama_engine is None:
                self.model_path = self.find_gguf_model()
                if self.model_path and os.path.exists(self.model_path):
                    n_ctx = int(os.environ.get("STORE_AI_N_CTX", "4096") or "4096")
                    n_gpu = self.resolve_gpu_layers()
                    cache_key = (os.path.abspath(self.model_path), n_ctx, n_gpu)
                    with _SHARED_LLAMA_LOCK:
                        cached = _SHARED_LLAMA_CACHE.get(cache_key)
                        if cached is not None:
                            self.llama_engine = cached
                            return self.llama_engine
                        try:
                            from llama_cpp import Llama

                            _safe_log(f"[StoreAI] جاري تحميل نموذج الذكاء الاصطناعي المدمج: {self.model_path}")
                            try:
                                engine = Llama(
                                    model_path=self.model_path,
                                    n_ctx=n_ctx,
                                    n_threads=min(os.cpu_count() or 4, 6),
                                    n_gpu_layers=n_gpu,
                                    verbose=False,
                                )
                            except Exception:
                                if n_gpu != 0:
                                    engine = Llama(
                                        model_path=self.model_path,
                                        n_ctx=n_ctx,
                                        n_threads=min(os.cpu_count() or 4, 6),
                                        n_gpu_layers=0,
                                        verbose=False,
                                    )
                                    cache_key = (os.path.abspath(self.model_path), n_ctx, 0)
                                else:
                                    raise
                            _SHARED_LLAMA_CACHE[cache_key] = engine
                            self.llama_engine = engine
                            _safe_log("[StoreAI] تم تحميل النموذج المدمج بنجاح!")
                        except Exception as e:
                            _safe_log(f"[StoreAI] خطأ أثناء تحميل محرك llama_cpp: {e}")
                            self.llama_engine = None
            return self.llama_engine

    def safe_chat_completion(self, llama, **kwargs):
        """Execute chat completion guarded by shared C++ inference lock."""
        if not llama:
            return None
        thinks = "qwen3" in os.path.basename(self.model_path or "").lower()
        if thinks and kwargs.get("messages"):
            # Qwen 3 reasons at length by default, which would use up max_tokens before the answer
            messages = [dict(m) for m in kwargs["messages"]]
            messages[-1]["content"] = f"{messages[-1]['content']} /no_think"
            kwargs["messages"] = messages
        with _SHARED_LLAMA_LOCK:
            res = llama.create_chat_completion(**kwargs)
        if thinks:
            for choice in res.get("choices", []):
                message = choice.get("message", {})
                message["content"] = re.sub(r"<think>.*?(?:</think>|$)", "", message.get("content") or "", flags=re.DOTALL).strip()
        return res

    def ask(self, messages, size: int, schema: Optional[Dict[str, Any]] = None) -> Optional[str]:
        """The text the model answers with, in the shape of a JSON schema when one is given. None without a model."""
        llama = self.get_llama()
        if not llama:
            return None
        extra = {"response_format": {"type": "json_object", "schema": schema}} if schema else {}
        try:
            result = self.safe_chat_completion(llama, messages=messages, max_tokens=size, temperature=0, **extra)
            return result["choices"][0]["message"]["content"]
        except Exception as e:
            _safe_log(f"[StoreAI] model note: {type(e).__name__}: {e}")
            return None

    def is_ollama_available(self) -> bool:
        """Check whether local Ollama API is reachable (15s cache)."""
        now = time.time()
        if now - self._last_ollama_check_time < 15:
            return self._ollama_cached_status
        self._last_ollama_check_time = now
        try:
            res = requests.get(f"{self.ollama_url}/api/tags", timeout=0.8)
            self._ollama_cached_status = res.status_code == 200
        except Exception:
            self._ollama_cached_status = False
        return self._ollama_cached_status

    def get_ai_status(self) -> Tuple[str, str]:
        """Return display badge text and status color including active GPU/CPU compute mode."""
        self.model_path = self.find_gguf_model()
        if self.model_path:
            model_base = os.path.basename(self.model_path).lower()
            n_gpu = self.resolve_gpu_layers()
            gpu_info = self.detect_nvidia_gpu() if n_gpu != 0 else {}
            compute_tag = f"[GPU: {gpu_info.get('name', 'NVIDIA')}]" if n_gpu != 0 and gpu_info.get("name") else "[CPU]"
            if "2.5" in model_base:
                return f"🟢 محلي مدمج: Qwen 2.5 (3B) نشط عبر Llama-CPP {compute_tag}", "#48BB78"
            if "qwen3-" in model_base:
                return f"🟢 محلي مدمج: Qwen 3 (4B) نشط عبر Llama-CPP {compute_tag}", "#48BB78"
            if "3.5" in model_base:
                return f"🟢 محلي مدمج: Qwen 3.5 (4B) نشط عبر Llama-CPP {compute_tag}", "#48BB78"
            return f"🟢 محلي مدمج: Qwen GGUF نشط عبر Llama-CPP {compute_tag}", "#48BB78"
        if self.is_ollama_available():
            return "🟢 محلي: Qwen 2.5 (3B) نشط عبر Ollama", "#68D391"
        return "⚡ المحرك الذاتي المدمج (جاهز لربط Qwen 3 4B في مجلد models)", "#ECC94B"

    @staticmethod
    def clean_ai_output(raw_text: str) -> Tuple[str, List[str]]:
        """Strip markdown noise/foreign artifacts and extract [سؤال] follow-ups."""
        if not raw_text:
            return "", []

        lines = raw_text.strip().split("\n")
        report_lines: List[str] = []
        extracted_questions: List[str] = []

        for line in lines:
            clean_line = line.strip()
            if not clean_line:
                report_lines.append("")
                continue

            stripped_prefix = re.sub(r"^(?:(?:\d+|[\u0660-\u0669]+)?[\.\)\-:]\s*|[-•*]\s*)+", "", clean_line).strip()
            q_marker_match = re.match(r"^(?:\[\s*سؤال(?:\s*\d+)?\s*\]|سؤال(?:\s*\d+)?)\s*:?\s*", stripped_prefix)
            if q_marker_match or clean_line.startswith(("[سؤال]", "سؤال:", "- سؤال:", "• سؤال:")):
                q_text = re.sub(r"^(?:\[\s*سؤال(?:\s*\d+)?\s*\]|[-•]?\s*سؤال(?:\s*\d+)?)\s*:?\s*", "", stripped_prefix).strip()
                q_text = q_text.replace("**", "").replace("__", "").replace("*", "")
                if len(q_text) > 8:
                    extracted_questions.append(q_text)
            elif (
                clean_line.endswith(":")
                and len(clean_line) < 90
                and any(k in clean_line for k in ["أسئلة استراتيجية", "أسئلة مقترحة", "الأسئلة المقترحة", "أسئلة ذكية"])
            ):
                continue
            elif (
                ("?" in clean_line or "؟" in clean_line)
                and len(clean_line) < 120
                and any(k in clean_line for k in ["هل تريد", "ما هي", "ما هو", "كم يبلغ", "كيف يمكن", "عرض", "مقارنة", "فحص", "كشف"])
            ):
                q_text = re.sub(r"^[-•\d\.\)]\s*", "", clean_line)
                q_text = re.sub(r"^\[\s*سؤال(?:\s*\d+)?\s*\]\s*:?\s*", "", q_text).replace("**", "").replace("__", "").strip()
                if len(q_text) > 8:
                    extracted_questions.append(q_text)
            else:
                report_lines.append(clean_line)

        report_text = "\n".join(report_lines)
        report_text = report_text.replace("**", "").replace("__", "").replace("*", "")
        report_text = re.sub(r"^#{1,6}\s*", "", report_text, flags=re.MULTILINE)
        report_text = re.sub(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]", "", report_text)
        report_text = report_text.replace("```json", "").replace("```sql", "").replace("```", "")
        report_text = re.sub(r"[ \t]+", " ", report_text)
        report_text = re.sub(r"\n{3,}", "\n\n", report_text).strip()

        eng_count = len(re.findall(r"[a-zA-Z]", report_text))
        arb_count = len(re.findall(r"[\u0600-\u06FF]", report_text))
        if eng_count > arb_count and eng_count > 25:
            report_text = ""

        return report_text, extracted_questions
