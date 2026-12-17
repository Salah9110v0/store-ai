"""Thin backward-compatible facade over the modular `backend.ai` package."""
import os
import re
import sys
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.data_connector import UniversalDataConnector
from backend.arabic_text import with_iso_dates
from backend.ai.llm_runtime import LLMRuntime
from backend.ai.intent_analyzer import IntentAnalyzer, normalize_arabic
from backend.ai.advisor import GREETING_REPLY, build_advice, build_item_report, is_advice_question, is_greeting
from backend.ai.metric_query import MetricQueryEngine, asks_for_one_number
from backend.ai.table_query import TableQueryEngine
from backend.ai.english import is_english, question_to_arabic, report_to_english
from backend.ai.analyst import Analyst, asks_opinion, asks_why, is_open
from backend.ai.translations import Translations
from backend.lexicon import word_list
from backend.ai.schema_profiler import SchemaProfiler
from backend.ai.system_name import system_name
from backend.ai.sql_builder import SQLBuilder, no_number, shape_problem, unnamed
from backend.ai.chart_advisor import ChartAdvisor
from backend.ai.report_formatter import ReportFormatter

MODEL_SQL_SECONDS = 20

class StoreAIEngine:
    """
    Facade preserving the complete public and test API of StoreAIEngine while
    delegating cleanly to single-responsibility modules under `backend/ai/`.
    """

    def __init__(
        self,
        db: Optional[UniversalDataConnector] = None,
        ollama_url: str = "http://localhost:11434",
        model_name: str = "qwen2.5:3b",
    ):
        self.db = db or UniversalDataConnector()
        self.conversation_history: List[Dict[str, Any]] = []
        self.last_metric_spec: Optional[Dict[str, Any]] = None
        self._session_id: Optional[str] = None
        self._session_contexts: Dict[str, Dict[str, Any]] = {}

        self.runtime = LLMRuntime(ollama_url=ollama_url, model_name=model_name)
        self.intent_analyzer = IntentAnalyzer()
        self.metrics = MetricQueryEngine(self.db)
        self.translations = Translations()
        self.any_table = TableQueryEngine(self.db, skip_fn=lambda: self.metrics.own_tables(), dictionary_fn=lambda: self.translations.words)
        self.sql_builder = SQLBuilder(
            db=self.db,
            intent_analyzer=self.intent_analyzer,
            get_llama_fn=lambda: self._get_llama(),
            chat_fn=lambda llama, **kw: self._safe_chat_completion(llama, **kw),
            history_fn=lambda: self.conversation_history,
            latest_date_fn=lambda: self.metrics.latest_date(),
            hints_fn=lambda prompt: self.metrics.hints(prompt),
        )
        self.profiler = SchemaProfiler(
            db=self.db, get_llama_fn=lambda: self._get_llama(),
            chat_fn=lambda llama, **kw: self._safe_chat_completion(llama, **kw),
            sanitize_fn=lambda sql, d=None: self._sanitize_sql_for_execution(sql, dialect=d),
            overview_fn=lambda currency: self.metrics.overview(currency) or self.any_table.overview(currency),
            examples_fn=self.example_questions, name_fn=lambda: system_name(self.metrics, self.any_table),
        )
        self.chart_advisor = ChartAdvisor(
            db=self.db,
            get_llama_fn=lambda: self._get_llama(),
            chat_fn=lambda llama, **kw: self._safe_chat_completion(llama, **kw),
            sanitize_fn=lambda sql, d=None: self._sanitize_sql_for_execution(sql, dialect=d),
            retry_sql_fn=lambda p, sql, err: self.retry_sql_with_llm(p, sql, err),
            metrics=self.metrics, any_table=self.any_table,
        )
        self.formatter = ReportFormatter(self.detect_currency_symbol, self.example_questions, lambda: not self.any_table.covers_everything(), self.metrics.missing_data_note)
        self.analyst = Analyst(self.runtime.ask, self.metrics, self.any_table)

    def example_questions(self) -> List[str]:
        return self.metrics.example_questions() or self.any_table.example_questions()

    @property
    def last_entity(self) -> Dict[str, Optional[str]]:
        return self.intent_analyzer.last_entity

    @property
    def model_path(self) -> Optional[str]:
        return self.runtime.model_path

    @model_path.setter
    def model_path(self, val: Optional[str]):
        self.runtime.model_path = val

    @property
    def models_dir(self) -> str:
        return self.runtime.models_dir

    def reload_config(self):
        self.runtime.reload_config()

    def _find_gguf_model(self) -> Optional[str]:
        return self.runtime.find_gguf_model()

    def _get_llama(self):
        return self.runtime.get_llama()

    def _safe_chat_completion(self, llama, **kwargs):
        return self.runtime.safe_chat_completion(llama, **kwargs)

    def is_ollama_available(self) -> bool:
        return self.runtime.is_ollama_available()

    def get_ai_status(self) -> Tuple[str, str]:
        return self.runtime.get_ai_status()

    def _clean_ai_output(self, raw_text: str) -> Tuple[str, List[str]]:
        return LLMRuntime.clean_ai_output(raw_text)

    def is_standard_schema(self) -> bool:
        return self.sql_builder.is_standard_schema()

    def _sanitize_sql_for_execution(self, sql: str, dialect: Optional[str] = None) -> str:
        return self.sql_builder.sanitize_sql_for_execution(sql, dialect=dialect)

    def generate_sql_with_llm(self, prompt: str) -> Optional[str]:
        return self.sql_builder.generate_sql_with_llm(prompt)

    def retry_sql_with_llm(self, prompt: str, failed_sql: str, error_msg: str) -> Optional[str]:
        return self.sql_builder.retry_sql_with_llm(prompt, failed_sql, error_msg)

    def detect_currency_symbol(self, tables: Optional[List[Dict[str, Any]]] = None) -> str:
        return self.profiler.detect_currency_symbol(tables=tables)

    def profile_database(self, force_refresh: bool = False) -> Dict[str, Any]:
        profile = self.profiler.profile_database(force_refresh=force_refresh)
        try:
            unknown = self.translations.missing(self.any_table.foreign_texts())
            llama = self._get_llama() if unknown else None
            if llama:
                self.translations.learn(unknown, lambda messages, size: self._safe_chat_completion(llama, messages=messages, max_tokens=size, temperature=0))
        except Exception as e:
            print(f"[StoreAI] translation note: {type(e).__name__}: {e}")
        return profile

    def extract_and_update_entities(self, prompt: str):
        self.intent_analyzer.extract_and_update_entities(prompt)

    def resolve_context_prompt(self, user_prompt: str) -> str:
        return self.intent_analyzer.resolve_context_prompt(user_prompt)

    def analyze_arabic_intent(self, prompt: str) -> Dict[str, Any]:
        return self.intent_analyzer.analyze_arabic_intent(prompt)

    def generate_smart_sql(self, prompt: str) -> Tuple[str, str]:
        return self.sql_builder.generate_smart_sql(prompt)

    def rule_based_query_router(self, user_prompt: str) -> Tuple[str, str]:
        return self.sql_builder.rule_based_query_router(user_prompt)

    def generate_ai_deep_analysis(
        self,
        prompt: str,
        scenario: str,
        summary_stats: Dict[str, Any],
        sample_items: List[Dict[str, Any]],
        currency_symbol: Optional[str] = None,
    ) -> Tuple[str, List[str]]:
        return self.formatter.generate_ai_deep_analysis(
            prompt, scenario, summary_stats, sample_items, currency_symbol=currency_symbol
        )

    def set_session(self, session_id: Optional[str]):
        """Keep the follow-up context of each chat separate, so one chat never answers from another."""
        if session_id == self._session_id:
            return
        if self._session_id is not None:
            self._session_contexts[self._session_id] = {
                "history": self.conversation_history,
                "entity": self.intent_analyzer.last_entity,
                "metric": self.last_metric_spec,
            }
        saved = self._session_contexts.pop(session_id, None) if session_id else None
        self.conversation_history = saved["history"] if saved else []
        self.intent_analyzer.last_entity = saved["entity"] if saved else {"product": None, "branch": None, "category": None}
        self.last_metric_spec = saved["metric"] if saved else None
        self._session_id = session_id

    def _run_rules(self, prompt: str) -> Tuple[str, str, List[str], List[Dict[str, Any]]]:
        """Answer with the fixed report queries. Empty rows when the question matches none of them."""
        router = self.rule_based_query_router if self.is_standard_schema() else self.generate_smart_sql
        sql, scenario = router(prompt)
        if not sql:
            return "", "no_match", [], []
        columns, rows, error = self.db.execute_query(sql)
        return (sql, scenario, columns, rows) if not error else ("", "no_match", [], [])

    def _run_llm(self, prompt: str) -> Tuple[str, List[str], List[Dict[str, Any]], bool]:
        """Let the local model write SQL, retry once on an error or an empty result. Last value: the model ran."""
        sql = self.generate_sql_with_llm(prompt)
        if not sql:
            return "", [], [], False
        columns, rows, error = self.db.execute_query(sql, seconds=MODEL_SQL_SECONDS)
        one_number = asks_for_one_number(prompt)
        asked = " ".join([h["user"] for h in self.conversation_history[-2:]] + [prompt])

        def not_one_number(r) -> bool:
            return one_number and (len(r) > 1 or not any(
                isinstance(v, (int, float, Decimal)) for row in r for v in row.values()))

        words = " ".join(word_list(prompt))

        def problem_of(q) -> str:
            return shape_problem(q, words) or self.metrics.model_sql_problem(q, prompt, asked) or self.any_table.model_sql_problem(q, prompt)

        def unusable(r, q) -> bool:
            return unnamed(r, prompt) or no_number(r, words) or SQLBuilder.is_empty_or_zero_where_result(r, q) or not_one_number(r) or bool(problem_of(q))

        if error or unusable(rows, sql):
            problem = problem_of(sql)
            if error:
                feedback = error
            elif problem:
                feedback = problem
            elif unnamed(rows, prompt):
                feedback = "Select the name of each group next to its number. A percentage must be between 0 and 100."
            elif rows and not_one_number(rows):
                feedback = "The question asks for ONE number. Return exactly one row with one aggregate (COUNT, SUM or AVG) and no GROUP BY."
            else:
                feedback = (
                    "Query executed with 0 rows / COUNT=0 because the WHERE filter literal did not match "
                    "the exact stored string. Use EXACT Distinct Values from schema or LIKE '%keyword%'."
                )
            retry_sql = self.retry_sql_with_llm(prompt, sql, feedback)
            if retry_sql:
                r_cols, r_rows, r_err = self.db.execute_query(retry_sql, seconds=MODEL_SQL_SECONDS)
                if not r_err and (error or not unusable(r_rows, retry_sql)):
                    sql, columns, rows, error = retry_sql, r_cols, r_rows, r_err
        if error or not_one_number(rows) or unnamed(rows, prompt) or no_number(rows, words) or problem_of(sql) or not any(v is not None for row in rows for v in row.values()):
            return sql, [], [], True
        return sql, columns, rows, True

    def process_manager_request(self, user_prompt: str) -> Dict[str, Any]:
        """Computed metrics first, then fixed reports, the model, and an honest "I don't know"."""
        why = asks_why(user_prompt) or asks_opinion(user_prompt)
        user_prompt = self.analyst.subject(with_iso_dates(user_prompt, self.metrics.latest_date()), self.conversation_history)
        self.extract_and_update_entities(user_prompt)
        resolved_prompt = self.resolve_context_prompt(user_prompt)
        currency, report = self.detect_currency_symbol(), None
        advice = build_item_report(self.db, self.metrics, user_prompt, currency) or (self.owner(user_prompt, currency) if getattr(self, "owner", None) else None)
        if advice is None and is_advice_question(user_prompt):
            advice = build_advice(self.db, self.metrics, currency)
        if advice:
            cards, sql = self.analyst.explain(user_prompt, advice.get("answers") or [], currency)
            advice = {**advice, "actions": cards + advice["actions"], "sql": ";\n\n".join([advice["sql"], *sql])}
            report = self.formatter.format_advice_report(user_prompt, advice)
        if report is None:
            last_shop = None if (self.last_metric_spec or {}).get("table") else self.last_metric_spec
            shop = not self.any_table.covers_everything()  # otherwise a price list of teeth would pass for goods
            english = is_english(user_prompt, self.ui_language)
            answer = self.metrics.answer(user_prompt, last_shop, currency) if shop and not english else None
            if shop and english:
                tries = dict.fromkeys(question_to_arabic(user_prompt, goods) for goods in (False, True))
                answer = next(filter(None, (self.metrics.answer(q, last_shop, currency) for q in tries)), None)
            if shop and not english and answer is None and resolved_prompt != user_prompt:
                answer = self.metrics.answer(resolved_prompt, last_shop, currency)
            if answer is None and not (shop and self.metrics.no_such_number(user_prompt)):
                answer = self.any_table.answer(user_prompt, self.last_metric_spec, currency)
            if answer:
                self.last_metric_spec = answer["spec"]
                report = self.formatter.format_metric_report(user_prompt, answer, currency)
                cards, sql = self.analyst.explain(user_prompt, [answer], currency) if why else ([], [])
                report = self.formatter.add_reasons(report, cards, sql) if cards else report
        if report is None:
            report = self._answer_unknown(user_prompt, resolved_prompt)

        if is_english(user_prompt, self.ui_language):
            report = self.in_english(report)
        self.conversation_history.append({
            "user": user_prompt,
            "title": report["title"],
            "scenario": report["scenario"],
            "sql": report["sql"],
        })
        return report

    ui_language = "ar"  # of the interface, for questions without words

    def in_english(self, report: Dict[str, Any]) -> Dict[str, Any]:
        spec = self.last_metric_spec or {}
        stored = [str(v) for group in ("filters", "exclude") for values in (spec.get(group) or {}).values() for v in (values if isinstance(values, list) else [values])]
        tables = bool(spec.get("table")) or self.any_table.covers_everything()
        return report_to_english(report, self.any_table.original_names() if tables else {}, stored)

    def _ask_analyst(self, user_prompt: str, exact: bool = True) -> Optional[Dict[str, Any]]:
        """The model decides what to calculate for a free question; the engines calculate it."""
        found = self.analyst.answer(user_prompt, (self.conversation_history or [{"user": ""}])[-1]["user"], self.detect_currency_symbol(), exact)
        self.last_metric_spec = found["spec"] if found else self.last_metric_spec
        return self.formatter.format_analyst_report(user_prompt, found["facts"], found["sql"], exact, found["cards"]) if found else None

    def _answer_unknown(self, user_prompt: str, resolved_prompt: str) -> Dict[str, Any]:
        """Questions outside the metric vocabulary."""
        if is_english(user_prompt, self.ui_language) and not self.any_table.covers_everything() and "كشف النواقص" in question_to_arabic(user_prompt):
            resolved_prompt = "كشف النواقص"
        intent = self.analyze_arabic_intent(resolved_prompt)
        note = GREETING_REPLY if is_greeting(user_prompt) else self.metrics.missing_data_note(question_to_arabic(user_prompt) if is_english(user_prompt, self.ui_language) else user_prompt)
        open_question = is_open(user_prompt)
        if note and not (open_question and self.any_table.covers_everything() and "المستقبل" not in note):  # "الموظفين" may be the agents of a call center
            return self.formatter.format_no_answer(user_prompt, note=note)
        sql, scenario, columns, rows, source = "", "custom_dynamic", [], [], "rules"
        fixed_report = not self.any_table.covers_everything() and (any(intent[k] for k in ("is_low_stock", "is_category_price", "is_full_inv")) or (
            SQLBuilder.wants_inventory(resolved_prompt) and not asks_for_one_number(resolved_prompt)))
        if open_question and (not fixed_report or asks_opinion(user_prompt)) and (report := self._ask_analyst(user_prompt)):
            return report
        if not fixed_report and self.metrics.is_off_topic(resolved_prompt):
            return self.formatter.format_no_answer(user_prompt, note="ما فهمت شو المطلوب من بيانات المحل، فما رح أخمّن.")
        if fixed_report:
            sql, scenario, columns, rows = self._run_rules(resolved_prompt)
        model_ran = False
        if not rows:
            sql, columns, rows, model_ran = self._run_llm(resolved_prompt)
            scenario, source = "custom_dynamic", "model"
        if not rows and not model_ran and not self.any_table.covers_everything():
            # No model on this machine: the nearest fixed report is still useful
            sql, scenario, columns, rows = self._run_rules(resolved_prompt)
            source = "rules"
        if not rows and model_ran and not open_question and (report := self._ask_analyst(user_prompt, exact=False)):
            return report
        if not rows:
            if note:
                return self.formatter.format_no_answer(user_prompt, note=note)
            unknown = self.metrics.unknown_words(user_prompt)
            if unknown and model_ran:
                return self.formatter.format_no_answer(user_prompt, note=f"ما قدرت أربط \"{' '.join(unknown[:3])}\" بأي معلومة في بياناتك، فما رح أخمّن.")
            return self.formatter.format_no_answer(user_prompt, sql, searched=model_ran and bool(sql))
        return self.formatter.format_report(
            user_prompt=user_prompt,
            scenario=scenario,
            sql_query=sql,
            columns=columns,
            rows=rows,
            last_entity=self.last_entity,
            answered_by=source,
        )

    def generate_custom_chart(self, prompt: str) -> Dict[str, Any]:
        return self.chart_advisor.generate_custom_chart(prompt)

    def get_dynamic_chart_suggestions(self) -> List[str]:
        return self.chart_advisor.get_dynamic_chart_suggestions()
