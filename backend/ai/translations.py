"""Arabic words for names and values the built-in lexicon does not know. The model gives them once, then they are kept."""
import json
import os
import re
from typing import Any, Callable, Dict, List

from backend.app_paths import get_default_profile_path
from backend.lexicon import is_arabic, meanings, word_list

MOST = 40  # texts translated for one source


class Translations:
    def __init__(self):
        self._path = os.path.join(os.path.dirname(get_default_profile_path()), "translations.json")
        self.words: Dict[str, List[str]] = {}
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                self.words = json.load(f)
        except (OSError, ValueError):
            pass

    def missing(self, texts: List[str]) -> List[str]:
        """English texts with at least one word nobody here understands yet."""
        out = []
        for text in dict.fromkeys(t.strip().lower() for t in texts):
            words = word_list(text)
            unknown = [w for w in words if len(w) > 2 and not w.isdigit() and not is_arabic(w) and not meanings(w)]
            if unknown and len(words) <= 4 and not any(map(is_arabic, words)) and text not in self.words:
                out.append(text)
        return out[:MOST]

    def learn(self, texts: List[str], chat: Callable[[List[Dict[str, str]], int], Any]) -> bool:
        wanted = self.missing(texts)
        if not wanted:
            return False
        prompt = ("Translate each database name to Arabic, the word people use in Jordan. One or two words each, nothing else.\n"
                  'JSON object: {"item": "arabic"}.\nItems: ' + json.dumps(wanted))
        try:
            res = chat([{"role": "system", "content": "You translate short database words from English to Arabic. Output only JSON."},
                        {"role": "user", "content": prompt}], 30 * len(wanted) + 50)
            text = res["choices"][0]["message"]["content"]
            pairs = re.findall(r'"([^"\n]+)"\s*:\s*"([^"\n]+)"', text)  # a cut answer still gives its first lines
        except Exception as e:
            print(f"[StoreAI] translation note: {type(e).__name__}: {e}")
            return False
        found = {k.strip().lower(): v for k, v in pairs}
        learned = {t: [found[t]] if re.fullmatch(r"[\u0600-\u06ff\s/()-]+", found.get(t, "")) else [] for t in wanted}
        self.words = {**self.words, **learned}  # a new object, so the tables are described again
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(self.words, f, ensure_ascii=False, indent=1)
        except OSError as e:
            print(f"[StoreAI] translation note: {e}")
        return True
